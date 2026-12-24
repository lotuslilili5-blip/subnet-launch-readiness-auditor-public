"""High-confidence hardcoded key detection.

Findings cite a path and line. Secret values are never returned.
"""

from __future__ import annotations

import ast
import re
import warnings
from collections.abc import Iterator
from dataclasses import dataclass, replace

from auditor.files import Repo, line_at

SECRET_NAMES = (
    "mnemonic",
    "seed_phrase",
    "seedphrase",
    "secret_phrase",
    "secretphrase",
    "private_key",
    "privatekey",
    "secret_key",
    "secretkey",
    "secret_seed",
    "secretseed",
    "hotkey_mnemonic",
    "coldkey_mnemonic",
    "mini_secret",
    "minisecret",
)

_NAME_ALT = "|".join(SECRET_NAMES)

PEM_RE = re.compile(
    r"-----BEGIN (?:[A-Z0-9]+ )?PRIVATE KEY-----[\s\S]{0,8000}?-----END (?:[A-Z0-9]+ )?PRIVATE KEY-----"
)

ASSIGN_RE = re.compile(
    rf"(?is)\b(?P<name>{_NAME_ALT})\b\s*=\s*(?P<q>\"\"\"|\'\'\'|\"|\')(?P<value>.*?)(?P=q)"
)

JSON_RE = re.compile(
    rf"(?is)[\"'](?P<name>{_NAME_ALT}|secretSeed|privateKey|seedPhrase)[\"']\s*:\s*"
    r"(?P<q>\"\"\"|\'\'\'|\"|\')(?P<value>.*?)(?P=q)"
)

HEX_BODY = r"(?:0x)?[0-9a-fA-F]{64}(?:[0-9a-fA-F]{64})?"
WORD = r"[a-z]{3,8}"
PHRASE_RE = re.compile(rf"(?P<value>(?:{WORD} ){{11}}{WORD}(?: (?:{WORD} ){{11}}{WORD})?)")
QUOTED_PHRASE_RE = re.compile(rf"""["']{PHRASE_RE.pattern}""")

# Phrases that every wallet library prints in its documentation: no secret, but no key for a live wallet either.
# Built from parts, so that this file holds none in one piece.
PUBLISHED_PHRASES = {
    " ".join(["abandon"] * 11 + ["about"]),
    " ".join(["abandon"] * 23 + ["art"]),
    " ".join(["zoo"] * 11 + ["wrong"]),
    " ".join(["test"] * 11 + ["junk"]),
    "bottom drive obey lake curtain smoke " + "basket hold race lonely fit walk",
    "legal winner thank year wave sausage " + "worth useful legal winner thank yellow",
    "letter advice cage absurd amount doctor " + "acoustic avoid letter advice cage above",
}

# None of these is in the word list of such phrases (BIP-39): a text with one of them is a sentence.
SENTENCE_WORDS = frozenset(
    "after and are both could did does for from had has how most not our should than the their them these those "
    "was were with would your".split()
)

# Words near a phrase that make it a mnemonic.
PHRASE_CONTEXT_RE = re.compile(r"(?i)mnemonic|seed[\s_-]*phrase|secret[\s_-]*phrase|hotkey|coldkey")

PLACEHOLDER_RE = re.compile(
    r"(?i)(your[-_ ]|example|changeme|change[-_ ]?me|placeholder|todo|fixme|"
    r"replace[-_ ]?me|dummy|fake|sample|redacted|insert[-_ ]|xxx+|<[^>]+>|"
    r"\$\{|getenv|environ|process\.env|^x+$|^0+$|^1+$|password|not[-_ ]?a[-_ ]?key|"
    r"^default$|^test$|^testing$|^none$|^null$|^undefined$|^secret$|^private$)"
)

SS58_RE = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{47,50}$")

DEV_URIS = {
    "//Alice",
    "//Bob",
    "//Charlie",
    "//Dave",
    "//Eve",
    "//Ferdie",
}

# A file without this holds no string that is a dev URI (the second form is `"//" "Alice"`).
DEV_URI_WORDS = re.compile(r"""["']\s*//(?:[A-Za-z]|["'])""")

# Names that make a quoted dev URI on the same line count as key material.
URI_CONTEXT_RE = re.compile(r"(?i)wallet|hotkey|mnemonic|seed|secret|coldkey")


@dataclass(frozen=True)
class SecretFinding:
    path: str
    line: int
    kind: str
    published: bool = False  # a development account or test phrase that everybody knows


# Binary files that usually hold a private key; what is in them is not read.
KEY_FILES = {".p12", ".pfx", ".pk8", ".p8", ".key", ".jks", ".keystore", ".kdbx"}
ENCRYPTED_WALLET = "$NACL"  # how a coldkey file with a password begins

# Every kind of finding has one of these near it (and a name with an underscore holds the shorter one).
NAME_WORDS = tuple(name for name in SECRET_NAMES if not any(other in name for other in SECRET_NAMES if other != name))
KEY_WORDS = tuple(word.encode() for word in (*NAME_WORDS, "phrase", "hotkey", "coldkey", "-----begin"))


@dataclass(frozen=True)
class Search:
    """What the search for keys found, and which files it could not look into."""

    findings: tuple[SecretFinding, ...]
    scanned: int
    binary: int
    unread: tuple[str, ...]


def scan_secrets(repo: Repo) -> Search:
    found: dict[tuple[str, int], SecretFinding] = {}
    scanned = binary = 0
    unread: list[str] = []
    for rel in repo.files:
        path = rel.as_posix()
        text = repo.text(rel)
        findings: list[SecretFinding] = []
        if text is not None:
            scanned += 1
            findings = _scan_text(path, text)
            if text.startswith(ENCRYPTED_WALLET):
                findings.append(SecretFinding(path, 1, "wallet-file"))
        elif b"\0" in (head := repo.head(rel)):
            binary += 1
            if head.startswith(ENCRYPTED_WALLET.encode()):
                findings.append(SecretFinding(path, 1, "wallet-file"))
            elif rel.suffix.lower() in KEY_FILES:
                findings.append(SecretFinding(path, 0, "key-file"))
        elif (data := repo.large(rel)) is not None:
            scanned += 1
            findings = _scan_large(path, data)
            text = data.decode("utf-8", errors="replace") if rel.suffix.lower() == ".py" else None
        else:
            unread.append(path)
        if text is not None and rel.suffix.lower() == ".py" and DEV_URI_WORDS.search(text):
            findings.extend(_scan_dev_uris(path, text, repo.tree(rel)))
        for finding in findings:
            found.setdefault((finding.path, finding.line), finding)
    ordered = sorted(found.values(), key=lambda item: (item.path, item.line, item.kind))
    return Search(tuple(ordered), scanned, binary, tuple(unread))


def _scan_large(path: str, data: bytes) -> list[SecretFinding]:
    """The same search in a file of many megabytes, only around the words that a finding needs."""
    lowered = data.lower()
    spans: list[list[int]] = []
    for start, end in sorted(span for word in KEY_WORDS for span in _around(lowered, word)):
        if spans and start <= spans[-1][1]:
            spans[-1][1] = max(end, spans[-1][1])
        else:
            spans.append([start, end])
    found = []
    for start, end in spans:
        before = data.count(b"\n", 0, start)
        for item in _scan_text(path, data[start:end].decode("utf-8", errors="replace")):
            found.append(replace(item, line=before + item.line))
    return found


def _around(data: bytes, word: bytes) -> Iterator[tuple[int, int]]:
    """The parts of ``data`` from 4,000 bytes before the word to 10,000 bytes after it."""
    after = len(word) + 10_000
    at = data.find(word)
    while at >= 0:
        start = at
        while (further := data.rfind(word, at + 1, at + after)) > at:
            at = further
        yield max(0, start - 4_000), at + after
        at = data.find(word, at + 1)


def _scan_text(path: str, text: str) -> list[SecretFinding]:
    found: list[SecretFinding] = []
    claimed: set[int] = set()
    lowered = text.lower()

    for match in PEM_RE.finditer(text) if "-----begin" in lowered else ():
        line = line_at(text, match.start())
        found.append(SecretFinding(path, line, "pem"))
        claimed.add(line)

    for regex in (ASSIGN_RE, JSON_RE) if any(name in lowered for name in NAME_WORDS) else ():
        for match in regex.finditer(text):
            line = line_at(text, match.start())
            if line in claimed:
                continue
            kind = _classify_value(match.group("name"), match.group("value"))
            if kind is None:
                continue
            phrase = " ".join(match.group("value").split())
            found.append(SecretFinding(path, line, kind, kind == "secret-uri" or phrase in PUBLISHED_PHRASES))
            claimed.add(line)

    # Whole texts are searched once first: hardly any holds both a phrase and such a word.
    lines = text.splitlines() if QUOTED_PHRASE_RE.search(text) and PHRASE_CONTEXT_RE.search(text) else []
    for index, line_text in enumerate(lines):
        line_no = index + 1
        if line_no in claimed:
            continue
        if not QUOTED_PHRASE_RE.search(line_text):
            continue
        window = "\n".join(lines[max(0, index - 3) : index + 4])
        if not PHRASE_CONTEXT_RE.search(window):
            continue
        # Ignore lines that only name the concept without a quoted phrase.
        candidates = QUOTED_PHRASE_RE.finditer(line_text)
        # Skip only one word repeated: that is filler. A single placeholder-like
        # word must never clear an otherwise suspicious phrase.
        values = [value for match in candidates if _may_be_phrase(value := match.group("value"))]
        if not values:
            continue
        published = all(value in PUBLISHED_PHRASES for value in values)
        found.append(SecretFinding(path, line_no, "mnemonic", published))
        claimed.add(line_no)
    return found


def _may_be_phrase(value: str) -> bool:
    """Whether 12 or 24 words can be a phrase: not one word again and again, and not a sentence."""
    words = set(value.split())
    return len(words) > 1 and not words & SENTENCE_WORDS


def _classify_value(name: str, raw_value: str) -> str | None:
    value = " ".join(raw_value.strip().split())
    if not value or _is_placeholder(value):
        return None
    lowered = name.lower()
    phrase = bool(re.fullmatch(rf"(?:{WORD} ){{11}}{WORD}(?: (?:{WORD} ){{11}}{WORD})?", value))
    hex_key = bool(re.fullmatch(HEX_BODY, value))
    if phrase:
        return "mnemonic" if _may_be_phrase(value) else None
    if hex_key:
        return "hex-seed"
    compact = " " not in raw_value.strip() and "\n" not in raw_value
    private_names = {
        "private_key",
        "privatekey",
        "secret_key",
        "secretkey",
        "secret_seed",
        "secretseed",
        "mini_secret",
        "minisecret",
        "secretseed",
    }
    if compact and lowered in private_names and len(value) >= 40 and not SS58_RE.fullmatch(value):
        return "private-key"
    if value in DEV_URIS or (value.startswith("//") and re.fullmatch(r"//[A-Za-z][A-Za-z0-9]{1,32}", value)):
        if lowered in set(SECRET_NAMES) or "key" in lowered or "mnemonic" in lowered or "seed" in lowered:
            return "secret-uri"
    return None


def _is_placeholder(value: str) -> bool:
    stripped = value.strip()
    if PLACEHOLDER_RE.search(stripped):
        return True
    if len(set(stripped)) <= 2 and len(stripped) >= 8:
        return True
    return False


def _scan_dev_uris(path: str, text: str, tree: ast.Module | None = None) -> list[SecretFinding]:
    try:
        tree = tree or ast.parse(text)
    except SyntaxError:
        return []
    docstring_lines = _docstring_lines(tree)
    lines = text.splitlines()
    found: list[SecretFinding] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
            continue
        if node.lineno in docstring_lines:
            continue
        value = node.value.strip()
        if value not in DEV_URIS and not re.fullmatch(r"//[A-Za-z][A-Za-z0-9]{1,32}", value):
            continue
        source = lines[node.lineno - 1] if 0 < node.lineno <= len(lines) else ""
        if not URI_CONTEXT_RE.search(source):
            continue
        found.append(SecretFinding(path, node.lineno, "secret-uri", published=True))
    return found


def _docstring_lines(tree: ast.AST) -> set[int]:
    lines: set[int] = set()

    def take(body: list[ast.stmt]) -> None:
        if not body:
            return
        first = body[0]
        if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
            if isinstance(first.value.value, str):
                lines.add(first.lineno)

    if isinstance(tree, ast.Module):
        take(tree.body)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Module)):
            take(node.body)
    return lines


def kind_label(kind: str) -> str:
    labels = {
        "pem": "PEM private key",
        "mnemonic": "mnemonic",
        "hex-seed": "hex seed",
        "private-key": "private key",
        "secret-uri": "dev secret URI",
        "key-file": "private key file",
        "wallet-file": "encrypted wallet key",
    }
    return labels.get(kind, "key material")


# A run of 64 or more hex digits (32+ bytes: a seed or private key), with or without 0x.
HEX_RUN_RE = re.compile(r"(?<![0-9A-Za-z_])(?:0x)?[0-9a-fA-F]{64,}(?![0-9A-Za-z_])")


def safe_snippet(line: str, limit: int = 180) -> str:
    """Return a short source snippet with secret-shaped pieces removed."""
    if PEM_RE.search(line) or PHRASE_RE.search(line) or HEX_RUN_RE.search(line):
        return "<redacted>"
    if any(uri in line for uri in DEV_URIS):
        return "<redacted>"
    text = line.strip()
    if len(text) > limit:
        return text[: limit - 3] + "..."
    return text


# Tokens with a provider's fixed prefix: OpenAI and Anthropic (sk-, with a digit), GitHub, PyPI, Hugging Face,
# AWS access key ids, Slack, GitLab and Google API keys.
TOKEN_RE = re.compile(
    r"(?<![A-Za-z0-9_-])(?:"
    r"sk-(?=[A-Za-z0-9_-]*[0-9])[A-Za-z0-9_-]{20,}"
    r"|gh[oprsu]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{22,}"
    r"|pypi-[A-Za-z0-9_-]{40,}"
    r"|hf_[A-Za-z0-9]{30,}"
    r"|(?:AKIA|ASIA)[0-9A-Z]{16}"
    r"|xox[abprs]-[A-Za-z0-9-]{10,}"
    r"|glpat-[A-Za-z0-9_-]{20,}"
    r"|AIza[0-9A-Za-z_-]{35}"
    r")(?![A-Za-z0-9_])"
)

# A password in a URL: scheme://user:password@host.
URL_PASSWORD_RE = re.compile(r"(?i)\b[a-z][a-z0-9+.-]*://[^\s/:@'\"<>]*:(?P<value>[^\s/@'\"<>]+)@")

# A quoted value of 12+ characters given to a name ending in a secret word, or (as in a .env file) a bare
# token-like value with a digit.
_SECRET_WORDS = r"(?:api_?key|apikey|access_?key|secret_?key|private_?key|client_?secret|secret|password|passwd" \
    r"|auth_?token|access_?token|api_?token|bearer_?token|refresh_?token)"
NAMED_SECRET_RE = re.compile(
    rf"\b(?P<name>[A-Za-z0-9_]*{_SECRET_WORDS})[\"']?\s*[:=]\s*(?P<q>[\"'])(?P<value>[^\"'\s]{{12,}})(?P=q)"
    rf"|^[ \t]*(?:export[ \t]+)?(?P<bare>[A-Za-z0-9_]*{_SECRET_WORDS})[ \t]*=[ \t]*(?P<raw>(?=[^\s]*[0-9])[A-Za-z0-9_+/=-]{{12,}})[ \t]*$",
    re.IGNORECASE | re.MULTILINE,
)


def _credential(text: str) -> bool:
    """A token, a URL password or a value given to a secret-named setting, unless it is a placeholder."""
    if any(not _is_placeholder(match.group(0)) for match in TOKEN_RE.finditer(text)):
        return True
    for match in URL_PASSWORD_RE.finditer(text):
        value = match.group("value")
        if not (value.startswith(("$", "%")) or "{" in value or _is_placeholder(value)):
            return True
    for match in NAMED_SECRET_RE.finditer(text):
        value = match.group("value") or match.group("raw")
        if not (value.startswith(("$", "%")) or "{" in value or _is_placeholder(value)):
            return True
    return False


def has_key_material(text: str) -> bool:
    """True when ``text`` holds anything key-shaped: what ``migrate ai`` never sends.

    A PEM private key, a secret the scanner finds (assigned or JSON key values,
    and quoted 12- or 24-word phrases near a word such as mnemonic or hotkey), a
    run of 64 or more hex digits, a seed URI such as ``//Alice`` on a line about
    a wallet, hotkey, mnemonic, seed, secret or coldkey (the audit's own rules),
    a provider token (``sk-``, ``ghp_``, ``pypi-``, ``hf_``, ``AKIA`` and the
    like), a password in a URL, or a value of 12 or more characters given to a
    name ending in api_key, secret, password, auth_token and the like. Unlike
    ``safe_snippet``, a bare run of short words is not enough: ordinary English
    comments look like that, and a file refused here cannot be migrated by a
    model.
    """
    if PEM_RE.search(text) or HEX_RUN_RE.search(text) or _scan_text("", text) or _credential(text):
        return True
    with warnings.catch_warnings():  # parsing a target file must not print its SyntaxWarnings
        warnings.simplefilter("ignore")
        return bool(_scan_dev_uris("", text))
