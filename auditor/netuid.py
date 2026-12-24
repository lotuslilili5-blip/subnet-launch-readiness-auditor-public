"""The check for the NetUID: whether the repository says which subnet it is deployed on.

A number behind the name counts, or an environment variable; ``netuid=config.netuid``
says nothing. A subnet often names a second number for the test network, so the
number that most files name is shown, at the place that says it best.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from auditor.documents import SUFFIXES, documentation, mention, record
from auditor.files import Repo, beside, line_at, posix, vendored
from auditor.model import PASS, WARN, Check, evidence, make_check, miss
from auditor.testsuite import is_test_path

_NAME = r"(?<![A-Za-z])(?:(?:main|test|sub)?net_?uid|subnet[_-]?id)(?![A-Za-z])"
_WORD = re.compile(rf"(?i){_NAME}")
_NUMBER = re.compile(rf"""(?ix)
    {_NAME} ["'`)\]*]{{0,4}}
    (?: [ \t]{{0,9}}(?: :[\w.\[\]|\ ]{{1,40}} )? (?: :=|==?|: ) [ \t]{{0,9}}   # NETUID=34, netuid: 34, netuid: int = 34
      | (?P<gap>[ \t]{{1,9}})                                        # --netuid 34, netuid 34
      | \s{{0,9}},\s{{0,40}}                                         # getenv("NETUID", "34")
      | :-                                                          # ${{NETUID:-34}}
      | [^()\n]{{0,80}}?\(?\bdefault[ \t]{{0,9}}[=:]?[ \t]{{0,9}}    # the subnet (default: 34)
      | \s{{0,9}},[^()]{{0,300}}?\bdefault\s{{0,9}}=\s{{0,9}}         # "--netuid", type=int, default=34
    )
    ["'`*(]{{0,4}} 0*(?P<number>[1-9]\d{{0,4}}) (?! \w | \.\d | \s*[*/%]\s*\d )
""")
_VARIABLE = re.compile(
    r"""(?im)(?:environ|getenv|\benv\b|\benvvar|\balias)[^\n]{0,60}?["']\w*net_?uid["']"""
    r"""|\$\{?\w*net_?uid\b|\bprocess\.env\.\w*net_?uid\b|^\s*(?:export\s+|-\s+)?\w*net_?uid[ \t]*=[ \t]*$"""
)
_TEST = re.compile(r"""(?i)\btest[-_ ]?net|network["']?(?:\s*[=:]=?\s*|\s+)["']?test\b""")
_MAIN = re.compile(r"(?i)\bmain[-_ ]?net|\bfinney\b")
# "SN34" and "subnet 34" name the number too, but nothing is run with them.
_CALLED = re.compile(r"\bSN[- ]?\d{1,3}\b|\b[Ss]ubnet\s+(?:#|[Nn]umber\s+)?\d{1,3}\b")

_CONFIGURATION = {".cfg", ".conf", ".ini", ".service", ".toml", ".yaml", ".yml"}
_CONFIGURATION_NAME = re.compile(r"(?i)(?:^|[._-])env(?:$|[._-])|compose|^dockerfile|^ecosystem\.")
_SHELL = {"", ".bash", ".ps1", ".sh", ".zsh"}
_CODE = {".cjs", ".js", ".mjs", ".py", ".ts"}
_DATA = {".json", ".jsonl"}
_NATIVE = {".c", ".cc", ".cpp", ".cs", ".go", ".java", ".kt", ".rs", ".sol", ".swift"}
_CONFIGURED, _COMMAND, _SCRIPT, _IN_CODE, _SENTENCE, _IN_DATA, _ELSEWHERE = range(7)


@dataclass(frozen=True)
class _Sign:
    network: str  # "main" or "test" when the line says so
    aside: bool  # a record of the work, or a file beside the program
    place: int
    rel: Path
    line: int
    number: str | None


def check_deployment_netuid(repo: Repo) -> Check:
    check = ("deployment_netuid", "Deployment NetUID", "structure")
    signs, words = _look(repo)
    if signs:
        sign = _best(repo, signs)
        given = f"NetUID {sign.number}" if sign.number else "NetUID from an environment variable"
        summary = "Deployment configuration names a NetUID value or environment variable."
        return make_check(*check, PASS, summary, [evidence(posix(sign.rel), sign.line, given)])
    if words:
        test, aside, path, line = min(words)
        summary = "NetUID is mentioned without a value or environment variable."
        if test:
            summary = "Only test code names a NetUID."
        return make_check(*check, WARN, summary, [evidence(path, line, "netuid without a value")])
    if called := mention(repo, _CALLED, code=False):
        summary = (
            "The documentation names the subnet by its number, but nothing is set up or run with a NetUID."
        )
        return make_check(*check, WARN, summary, [called])
    return miss(*check, "Deployment docs and code do not mention NetUID.")


def _look(repo: Repo) -> tuple[list[_Sign], list[tuple[bool, bool, str, int]]]:
    """Lines that give the NetUID, and the first mention of each file that only says the word."""
    signs: list[_Sign] = []
    words = []
    for rel in repo.files:
        if vendored(rel) or (kind := _kind(rel)) is None:
            continue
        text = repo.text(rel)
        lower = text.lower() if text else ""
        if not any(name in lower for name in ("netuid", "net_uid", "subnet_id", "subnet-id", "subnetid")):
            continue
        if not (word := _WORD.search(text)):
            continue
        test = is_test_path(rel)
        if not test and (found := list(_signs(rel, kind, text))):
            signs.extend(found)
        else:
            words.append((test, _aside(rel, kind), posix(rel), line_at(text, word.start())))
    return signs, words


def _signs(rel: Path, kind: int, text: str) -> Iterator[_Sign]:
    for pattern in (_NUMBER, _VARIABLE):
        for match in pattern.finditer(text):
            number = match["number"] if pattern is _NUMBER else None
            start = match.start("number") if number else match.end() - 1
            end = text.find("\n", start)
            line = text[text.rfind("\n", 0, start) + 1 : end if end >= 0 else len(text)]
            network = "main" if _MAIN.search(line) else "test" if _TEST.search(f"{posix(rel)} {line}") else ""
            option = text[max(0, match.start() - 2) : match.start()] == "--"
            place = kind
            if kind == _SENTENCE and (option or re.match(r"\w+=", match[0])):
                place = _COMMAND
            elif number and match["gap"] and not option and kind != _ELSEWHERE:
                place = _SENTENCE  # in a comment
            yield _Sign(network, _aside(rel, kind), place, rel, line_at(text, start), number)


def _best(repo: Repo, signs: list[_Sign]) -> _Sign:
    """The sign that says it best, of the number that most files name."""
    called = {name: {sign.number for sign in signs if sign.network == name} for name in ("main", "test")}
    trial = called["test"] - called["main"]
    for wanted in (
        lambda sign: sign.number,
        lambda sign: sign.number not in trial,
        lambda sign: sign.place != _ELSEWHERE,
    ):
        signs = [sign for sign in signs if wanted(sign)] or signs
    main = Counter(number for number, _rel in {(sign.number, sign.rel) for sign in signs if not sign.aside})
    every = Counter(number for number, _rel in {(sign.number, sign.rel) for sign in signs})
    nearness = {rel: index - len(repo.files) for index, rel in enumerate(documentation(repo))}

    def order(sign: _Sign) -> tuple[int, int, bool, int, int, str, int]:
        near = nearness.get(sign.rel, len(sign.rel.parts))
        said = (sign.aside, sign.place, near, posix(sign.rel), sign.line)
        return -main[sign.number], -every[sign.number], *said

    return min(signs, key=order)


def _aside(rel: Path, kind: int) -> bool:
    if kind == _SENTENCE:
        return record(rel)
    return beside(rel.with_name("x") if kind == _CONFIGURED else rel)  # a template may be called "example"


def _kind(rel: Path) -> int | None:
    """What a line of this file is; None for a file that says nothing about the deployment."""
    name, suffix = rel.name.lower(), rel.suffix.lower()
    if ".github" in rel.parts:
        return _IN_DATA
    if suffix in SUFFIXES:
        return _SENTENCE
    if suffix in _CODE and not name.startswith("ecosystem."):
        return _IN_CODE
    if suffix in _CONFIGURATION or _CONFIGURATION_NAME.search(name):
        return _CONFIGURED
    for suffixes, kind in ((_SHELL, _SCRIPT), (_DATA, _IN_DATA), (_NATIVE, _ELSEWHERE)):
        if suffix in suffixes:
            return kind
    return None
