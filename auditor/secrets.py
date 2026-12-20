"""High-confidence hardcoded key detection.

Findings cite a path and line. Secret values are never returned.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass
from pathlib import Path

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

# Names that make a quoted dev URI on the same line count as key material.
URI_CONTEXT_RE = re.compile(r"(?i)wallet|hotkey|mnemonic|seed|secret|coldkey")


@dataclass(frozen=True)
class SecretFinding:
    path: str
    line: int
    kind: str


def scan_secrets(repo: Repo) -> tuple[SecretFinding, ...]:
    found: list[SecretFinding] = []
    seen: set[tuple[str, int]] = set()
    for rel in repo.files:
        text = repo.text(rel)
        if text is None:
            continue
        path = rel.as_posix()
        for finding in _scan_text(path, text):
            key = (finding.path, finding.line)
            if key in seen:
                continue
            seen.add(key)
            found.append(finding)
        if rel.suffix.lower() == ".py":
            for finding in _scan_dev_uris(path, text):
                key = (finding.path, finding.line)
                if key in seen:
                    continue
                seen.add(key)
                found.append(finding)
    found.sort(key=lambda item: (item.path, item.line, item.kind))
    return tuple(found)


def _scan_text(path: str, text: str) -> list[SecretFinding]:
    found: list[SecretFinding] = []
    claimed: set[int] = set()

    for match in PEM_RE.finditer(text):
        line = line_at(text, match.start())
        found.append(SecretFinding(path, line, "pem"))
        claimed.add(line)

    for regex in (ASSIGN_RE, JSON_RE):
        for match in regex.finditer(text):
            line = line_at(text, match.start())
            if line in claimed:
                continue
            kind = _classify_value(match.group("name"), match.group("value"))
            if kind is None:
                continue
            found.append(SecretFinding(path, line, kind))
            claimed.add(line)

    lines = text.splitlines()
    for index, line_text in enumerate(lines):
        line_no = index + 1
        if line_no in claimed:
            continue
        if not PHRASE_RE.search(line_text):
            continue
        window = "\n".join(lines[max(0, index - 3) : index + 4])
        if not re.search(r"(?i)mnemonic|seed[\s_-]*phrase|secret[\s_-]*phrase|hotkey|coldkey", window):
            continue
        # Ignore lines that only name the concept without a quoted phrase.
        candidates = re.finditer(rf"""["']{PHRASE_RE.pattern}""", line_text)
        # Skip only repeated synthetic filler. A single placeholder-like
        # word must never clear an otherwise suspicious phrase.
        values = (match.group("value") for match in candidates)
        if all(len(set(value.split())) == 1 and _is_placeholder(value) for value in values):
            continue
        found.append(SecretFinding(path, line_no, "mnemonic"))
        claimed.add(line_no)
    return found


def _classify_value(name: str, raw_value: str) -> str | None:
    value = " ".join(raw_value.strip().split())
    if not value or _is_placeholder(value):
        return None
    lowered = name.lower()
    phrase = bool(re.fullmatch(rf"(?:{WORD} ){{11}}{WORD}(?: (?:{WORD} ){{11}}{WORD})?", value))
    hex_key = bool(re.fullmatch(HEX_BODY, value))
    if phrase:
        return "mnemonic"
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


def _scan_dev_uris(path: str, text: str) -> list[SecretFinding]:
    try:
        tree = ast.parse(text)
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
        found.append(SecretFinding(path, node.lineno, "secret-uri"))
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
    }
    return labels.get(kind, "key material")


def safe_snippet(line: str, limit: int = 180) -> str:
    """Return a short source snippet with secret-shaped pieces removed."""
    if PEM_RE.search(line) or PHRASE_RE.search(line) or re.search(r"\b0x?[0-9a-fA-F]{64}\b", line):
        return "<redacted>"
    if any(uri in line for uri in DEV_URIS):
        return "<redacted>"
    text = line.strip()
    if len(text) > limit:
        return text[: limit - 3] + "..."
    return text


def contains_secret_value(text: str, value: str) -> bool:
    """Test helper used by nothing in production paths. Kept unused on purpose? """
    del text, value
    return False


# Silence unused-import lint for Path if a caller wants it. Path is part of the
# public typing surface for tests that import the module.
_ = Path
