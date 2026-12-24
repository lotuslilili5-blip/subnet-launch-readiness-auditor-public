"""The check for anti-gaming: code that looks for cheating, or that decides by it.

Read are the names of functions, classes, conditions and errors, not comments
and log texts, where "rate limit", "replay" and "duplicate" are mostly about
something else. The name has to say what is checked: duplicate submissions are
a matter of the subnet, duplicate keys in a JSON file are not.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Iterator
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from auditor.documents import mention
from auditor.files import Repo, beside, line_at, posix, vendored
from auditor.imports import FUNCTIONS, call_name
from auditor.launchers import role_of_path
from auditor.model import PASS, WARN, Check, evidence, make_check, miss
from auditor.signs import mainly_native
from auditor.testsuite import is_test_path
from auditor.weights import stub_function

# The clearest kind first; the patterns are for names in words ("DuplicateUpload" is "duplicate upload").
_COPY, _DUPLICATE, _CHEAT, _BAN, _COMMIT, _ATTEST, _REPLAY = range(7)
_KINDS = {
    _COPY: "a check for copied work",
    _DUPLICATE: "a check for duplicates",
    _CHEAT: "a check for cheating",
    _BAN: "a ban or disqualification",
    _COMMIT: "commit-reveal",
    _ATTEST: "attestation of the hardware or program",
    _REPLAY: "a guard against replayed requests",
}
_WORK = r"(?:agents?|answers?|code|models?|responses?|submissions?|weights?)"
_PATTERNS = {
    kind: re.compile(pattern)
    for kind, pattern in {
        _COPY: rf"\bplagiari\w*|\bcopy ?cats?\b|\banti cop(?:y|ying|iers?)\b|\b{_WORK} cop(?:ying|iers?)\b"
        rf"|\b(?:answer|submission)s? cop(?:ies|ied)\b|\bcopied {_WORK}\b|\b(?:detect|find|flag|penali[sz]e|reject)\w* (?:\w+ )?cop(?:ies|ied|ying|iers?)\b",
        _DUPLICATE: r"\b(?:duplicat(?:e|es|ed|ion)|dedup\w*|dupes?)\b",
        _CHEAT: r"\bsybils?\b|\bcollu(?:sion|sive|de|ding|ders?)\b|\bcheat(?:s|ed|ing|ers?)?\b|\banti gam(?:e|ing)\b"
        r"|\b(?:detect|is) gaming\b|\btamper\w*|\bfraud\w*|\bspoof\w*|\bhoney ?pots?\b"
        r"|\b(?:check|detect|find|flag|is|pick|reject|score)\b.*\b(?:abus\w+|exploit\w*|malicious|spam\w*|suspicious)\b",
        _BAN: r"\bbanned\b(?! (?:builtin|call|function|import|module|name|op|pattern|phrase|term|token|word)s?\b)"
        r"|\bban (?:list|agent|coldkey|hotkey|miner|model|uid)s?\b|\b(?:agent|coldkey|hotkey|miner|uid)s? bans?\b"
        r"|\bdisqualif\w+|\bslash(?:ed|ing)?\b.*\b(?:collateral|deposit|miner|stake)s?\b|\b(?:black|deny) ?list(?:ed)?\b",
        _COMMIT: r"\bcommit(?:s|ted|ments?)? (?:\w+ )?reveal\w*|\breveal\w* (?:\w+ )?commit\w*"
        r"|\b(?:commit|reveal) (?:\w+ )?weights\b|\btime ?lock(?:ed)?\b",
        _ATTEST: r"\battest(?:s|ed|ations?)?\b(?!.*\blicen[cs]e)",
        _REPLAY: r"\bnonces?\b.*\b(?:cache|expired|guard|manager|registry|seen|store|used|window)\b"
        r"|\b(?:cache|check|claim|consume|expired?|known|last|raise|reject|remember|reserve|seen|used|valid|validate"
        r"|verify)\b.*\bnonces?\b|\banti replay\b|\breplay (?:attack|cache|guard|protect\w*|window)s?\b"
        r"|\b(?:check|detect|prevent|reject)\b.*\breplay(?:s|ed)?\b",
    }.items()
}
# A file without any of these holds no such name.
_STEMS = (
    *("plagiari", "copycat", "copy_cat", "copied", "copying", "copier", "copies", "anticopy", "anti_copy"),
    *(
        "duplicat",
        "dedup",
        "dupe",
        "sybil",
        "collus",
        "collud",
        "cheat",
        "gaming",
        "antigame",
        "tamper",
        "fraud",
    ),
    *("spoof", "honeypot", "honey_pot", "abus", "exploit", "malicious", "spam", "suspicious", "banned"),
    *("disqualif", "blacklist", "denylist", "slash", "reveal", "commit_", "timelock", "time_lock", "attest"),
    *("nonce", "replay"),
)
_BANS = re.compile(r"(?:\b|_)bans?(?:\b|_)")
# Whose duplicates, and which ones are only a matter of the program.
_WHOSE = re.compile(
    r"\b(?:agent|answer|code|coldkey|content|dataset|embedding|entry|entries|executor|gpu|hotkey|image|miner|model"
    r"|molecule|percentage|provider|rate|ratio|repo|response|sample|script|sequence|share|solution|source"
    r"|submission|submitted|upload|uploaded|weight)s?\b"
)
_WHO = re.compile(
    r"\b(?:agent|challenger|coldkey|entry|entries|hotkey|miner|model|provider|submission|uid|validator)s?\b"
)
_TECHNICAL = re.compile(
    r"\b(?:batch|batches|column|event|field|file|header|id|import|instance|json|key|line|link|log|message|name"
    r"|notification|path|report|row|session|symbol|trade|url)s?\b"
)
_CHECKING = re.compile(
    r"(?:are|audit|block|check|detect|eliminate|enforce|ensure|exclude|filter|find|flag|has|is|judge|penali[sz]e"
    r"|prevent|raise|reject|require|validate|verify)\b"
)
_HANDING_ON = re.compile(
    r"(?:clear|cmd|create|decode|delete|encode|format|get|import|init|insert|list|load|log|mark|normali[sz]e|notify|pack"
    r"|parse|post|print|put|record|remove|render|reset|save|send|set|start|store|sync|unpack|update|wrap|write)\b"
)
_KEEPING = re.compile(
    r"\b(?:cache|client|error|message|messages|note|notification|payload|pool|queue|refresh|request|response|review"
    r"|rpc|table|test|thread|worker)\b"
)
# A condition or an error is about the control itself when it says how it went or sets a limit.
_VERDICT = re.compile(
    r"\b(?:enabled|error|fail|failed|failure|invalid|mismatch|missing|ok|passed|rejected|required|trusted|valid"
    r"|verified|verify)\b"
)
_READING = re.compile(r"\b(?:decode|encode|format|parse|syntax)\b")
_LIMIT = re.compile(r"\b(?:limit|max|min|percentage|rate|ratio|threshold)\b")
_TRANSPORT = re.compile(
    r"\b(?:api|client|clients|db|messages|models|payloads|queries|requests|schemas?|sql)\b"
)
_SEEN = re.compile(
    r"\b(?:age|cache|cached|expired|known|last|previous|recent|seen|spent|stale|store|used|window)\b"
)
_MENTION = re.compile(
    r"(?i)(?<![a-z])(?:anti[-_ ]?(?:gaming|cheat\w*|sybil|cop(?:y|ying))|sybils?(?![a-z])|collusion|commit[-_ ]?reveal"
    r"|weights?[-_ ]?cop(?:y|ying|iers?)(?![a-z])|copy(?:ing)?\s+weights|plagiar\w+|copy[-_ ]?cats?(?![a-z])"
    r"|cheat(?:ing|ers?)(?![a-z])|duplicate[-_ ]?(?:check|detection|response|submission|upload)|disqualif\w+"
    r"|bann?(?:ed|ing)?\s+(?:coldkeys?|hotkeys?|miners?)(?![a-z]))"
)


@dataclass(frozen=True)
class _Sign:
    kind: int
    points: int
    rel: Path
    line: int
    what: str  # how the name stands there: "function", "class", "condition on", "raises", "calls"
    name: str


def check_anti_gaming(repo: Repo) -> Check:
    check = ("anti_gaming", "Anti-gaming", "security")
    files = [
        rel for rel in repo.py_files() if not (is_test_path(rel) or vendored(rel)) and _names_one(repo, rel)
    ]
    found = [sign for rel in files for sign in _signs(repo, rel)]
    if found:
        sign = min(found, key=_order)
        summary = f"Anti-gaming control found: {_KINDS[sign.kind]}."
        return make_check(
            *check, PASS, summary, [evidence(posix(sign.rel), sign.line, f"{sign.what} {sign.name}")]
        )
    if native := mainly_native(repo):
        summary = (
            f"No anti-gaming control found in the Python code. The repository has {native.count} {native.language} "
            "source files, which are not analysed; verify manually."
        )
        return make_check(*check, WARN, summary, [native.evidence])
    if said := mention(repo, _MENTION):
        return make_check(*check, WARN, "Anti-gaming is mentioned in docs but not in code.", [said])
    if named := [
        (beside(rel), posix(rel), line_at(text, match.start()))
        for rel in files
        if (text := repo.text(rel)) and (match := _MENTION.search(text))
    ]:
        _beside, path, line = min(named)
        summary = (
            "Anti-gaming is only named in a comment or an empty definition; no control was found in the code."
        )
        return make_check(*check, WARN, summary, [evidence(path, line, "anti-gaming mention")])
    return miss(*check, "No sybil, weight-copy, commit-reveal, or similar anti-gaming control found.")


def _names_one(repo: Repo, rel: Path) -> bool:
    lowered = (repo.text(rel) or "").lower()
    return any(stem in lowered for stem in _STEMS) or ("ban" in lowered and bool(_BANS.search(lowered)))


def _order(sign: _Sign) -> tuple[bool, int, int, bool, int, str, int]:
    return (
        beside(sign.rel),
        sign.kind,
        -sign.points,
        sign.what not in {"function", "class"},
        len(sign.rel.parts),
        posix(sign.rel),
        sign.line,
    )


def _signs(repo: Repo, rel: Path) -> Iterator[_Sign]:
    tree = repo.tree(rel)
    if tree is None:
        return
    miner = role_of_path(rel) == "miner"
    for owner, node in _definitions(tree.body):
        what = "class" if isinstance(node, ast.ClassDef) else "function"
        if what == "class" and re.search(r"(?:Error|Exception|Warning)$", node.name):
            continue  # where it is raised is the sign
        args = [] if what == "class" else [arg.arg for arg in _arguments(node)]
        if (kind := _kind(node.name, owner, args, rel, miner)) is not None:
            points = _points(kind, node.name, args, rel) - miner
            yield _Sign(kind, points, rel, node.lineno, what, node.name)
    for node in repo.nodes(rel):
        if isinstance(node, ast.Call):
            name = call_name(node)
            if name and _PATTERNS[_COMMIT].search(_in_words(name)):
                yield _Sign(_COMMIT, _points(_COMMIT, name, [], rel) - miner, rel, node.lineno, "calls", name)
        elif not miner and isinstance(node, _DECIDING):  # what a miner accepts is the miner's own choice
            yield from _decisions(node, rel)


_DECIDING = (ast.Raise, ast.If, ast.IfExp, ast.While, ast.comprehension)


def _decisions(node: ast.AST, rel: Path) -> Iterator[_Sign]:
    """Conditions on such a name, and errors that have it."""
    if isinstance(node, ast.Raise) and node.exc is not None:
        thrown = node.exc.func if isinstance(node.exc, ast.Call) else node.exc
        name = getattr(thrown, "attr", getattr(thrown, "id", ""))
        if name and (kind := _decided(name, [], rel)) is not None:
            yield _Sign(kind, _points(kind, name, [], rel), rel, node.lineno, "raises", name)
        return
    if isinstance(node, (ast.If, ast.IfExp, ast.While)):
        tests = [node.test]
    elif isinstance(node, ast.comprehension):
        tests = node.ifs
    else:
        return
    for test in tests:
        names = list(_names(test))
        for name in names:
            if (kind := _decided(name, names, rel)) is not None:
                points = _points(kind, name, names, rel) + 2 * bool(_LIMIT.search(_in_words(name)))
                yield _Sign(kind, points, rel, test.lineno, "condition on", name)


def _decided(name: str, others: list[str], rel: Path) -> int | None:
    """What a condition or an error with this name decides about."""
    words = _in_words(name)
    if words in {"nonce", "nonces"}:
        return _REPLAY if _SEEN.search(_in_words(" ".join(others))) else None
    kind = _kind(name, "", others, rel, False)
    if _READING.search(words) or (kind == _ATTEST and not _VERDICT.search(words)):
        return None
    return kind


def _names(test: ast.expr) -> Iterator[str]:
    unset = {id(node.left) for node in ast.walk(test) if isinstance(node, ast.Compare) and _is_none(node)}
    for node in ast.walk(test):
        if id(node) in unset:  # whether a value was loaded, not what it says
            continue
        if isinstance(node, ast.Name):
            yield node.id
        elif isinstance(node, ast.Attribute):
            yield node.attr
        elif (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and re.fullmatch(r"\w{3,40}", node.value)
        ):
            yield node.value


def _is_none(node: ast.Compare) -> bool:
    return isinstance(node.ops[0], ast.Is) and isinstance(node.left, (ast.Name, ast.Attribute))


def _definitions(
    body: list[ast.stmt], owner: str = ""
) -> Iterator[tuple[str, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef]]:
    """Functions, methods with their class, and classes that hold code; none that is empty."""
    for node in body:
        if isinstance(node, FUNCTIONS):
            if not stub_function(node):
                yield owner, node
        elif isinstance(node, ast.ClassDef):
            if any(isinstance(item, FUNCTIONS) and not stub_function(item) for item in node.body):
                yield owner, node
            yield from _definitions(node.body, node.name)
        elif isinstance(node, (ast.If, ast.Try)):
            yield from _definitions(node.body, owner)
            yield from _definitions(node.orelse, owner)


def _arguments(node: ast.FunctionDef | ast.AsyncFunctionDef) -> list[ast.arg]:
    return [*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs]


def _kind(name: str, owner: str, others: list[str], rel: Path, miner: bool) -> int | None:
    """What the name says is checked; ``others`` are the names that stand beside it."""
    words = _in_words(name)
    for kind, pattern in _PATTERNS.items():
        match = pattern.search(words)
        if match is None and kind == _COMMIT and "reveal" in words:
            match = pattern.search(f"{_in_words(owner)} {words}")
        if match is None:
            continue
        beside_it = _in_words(" ".join(others))
        if kind == _DUPLICATE and (
            _TECHNICAL.search(words)
            or not (_WHOSE.search(words) or _WHO.search(beside_it) or _about(rel, kind))
        ):
            continue
        if kind == _BAN and re.search(r"\b(?:black|deny) ?list", match[0]):
            # The list of the callers that a server turns away is part of every template.
            if miner or "synapse" in others or not _WHO.search(f"{words} {beside_it}"):
                continue
        return kind
    return None


def _points(kind: int, name: str, others: list[str], rel: Path) -> int:
    """How clearly the name stands for the control itself."""
    words = _in_words(name)
    return (
        2 * _about(rel, kind)
        + bool(_CHECKING.match(words))
        - 2 * bool(_HANDING_ON.match(words))
        - bool(_KEEPING.search(words))
        + bool(_WHO.search(f"{words} {_in_words(' '.join(others))}"))
        + (role_of_path(rel) == "validator")
        - bool(_TRANSPORT.search(_in_words(rel.stem)))
    )


def _about(rel: Path, kind: int) -> bool:
    """Whether the file or its folder is named after the control."""
    return any(_PATTERNS[kind].search(_in_words(part)) for part in rel.with_suffix("").parts)


@lru_cache(maxsize=100_000)
def _in_words(name: str) -> str:
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", name)
    return re.sub(r"[^a-z0-9]+", " ", spaced.lower()).strip()
