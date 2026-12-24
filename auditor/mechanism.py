"""The check for mechanism docs: where the documentation explains how miners are scored and paid.

A document of its own is judged by its name and title, a section by its heading.
What stands in a code block (a drawing, a command), in a list of packages or in a
log of the work explains nothing. The one shown is the one readers are led to:
a document the README links to, then the README itself, then the others.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path

from auditor.documents import DATED, Document, Line, documentation, led_to, mention, read, readme, record
from auditor.files import Repo, posix
from auditor.model import PASS, WARN, Check, evidence, make_check, miss

_SUBJECT = re.compile(r"(?i)\b(?:incentives?|rewards?|scoring|emissions?|tokenomics)\b")
_NAMED = re.compile(r"(?i)\b(?:incentives?|mechanisms?|rewards?|scoring|emissions?|tokenomics)\b")
# Headings that can be about something else: what they say has to be about scores and miners.
_OPEN = re.compile(r"(?i)\b(?:mechanisms?|evaluation|ranking|payouts?|weights)\b|\bhow\b.*\bworks?\b")
_PAID = re.compile(r"(?i)\b(?:scor(?:es?|ed|ing)|rewards?|rewarded|incentives?|emissions?)\b")
_WHO = re.compile(r"(?i)\b(?:miners?|validators?)\b")
_MENTION = re.compile(
    r"(?i)\b(?:rewards?|rewarded|incentives?|emissions?|scoring)\b"
    r"|\bscore[sd]?\b.*\b(?:miners?|validators?)\b|\b(?:miners?|validators?)\b.*\bscore[sd]?\b"
)
# "Check your rewards" tells where to look, not how they come about.
_LOOKING = re.compile(
    r"(?i)^\W*(?:step\W*)?[\d.]*\W*(?:check|checking|claim|claiming|get|monitor|monitoring|see|track|tracking"
    r"|verify|verifying|view|viewing|withdraw|withdrawing)\b"
)
# "Writing your own incentive mechanism" is for whoever makes the subnet: it says where to put one.
_TO_WRITE = re.compile(
    r"(?i)\b(?:build|building|creat(?:e|ing)|customi[sz](?:e|ing)|defin(?:e|ing)|design|designing|develop|developing"
    r"|implement|implementing|write|writing)\s+your\s+(?:own\s+)?(?:[\w-]+\s+)?"
    r"(?:incentives?|mechanisms?|rewards?|scoring|emissions?|tokenomics)\b"
)
# A log explains nothing; a plan or a decision only when nothing else does.
_LOG = re.compile(
    r"(?i)(?:change[-_]?log|changes|history|news|releases?|todo|state|status|progress|journal|log)"
)
_TAG = re.compile(r"<[^<>]*>")
_ENOUGH = 80  # characters of text


def check_mechanism_docs(repo: Repo) -> Check:
    check = ("mechanism_docs", "Mechanism docs", "docs")
    first, steps = readme(repo), led_to(repo)
    found: list[tuple[int, int, int, bool]] = []
    short: list[tuple[int, int, int, bool]] = []
    places = documentation(repo)
    for index, rel in enumerate(places):
        if _LOG.fullmatch(rel.stem):
            continue
        for line, whole, sure, size in _explanations(read(repo, rel), rel == first):
            rank = _rank(whole, sure, rel == first, rel in steps) if not record(rel) else 7
            (found if size >= _ENOUGH else short).append((rank, index, line, whole))
    if found:
        _rank_, index, line, whole = min(found)
        kind = (
            "Dedicated mechanism or incentive document found."
            if whole
            else ("Mechanism or incentive section explains the scoring design.")
        )
        what = "mechanism document" if whole else "mechanism section"
        return make_check(*check, PASS, kind, [evidence(posix(places[index]), line, what)])
    if short:
        _rank_, index, line, whole = min(short)
        kind = "Mechanism document is too short." if whole else "Mechanism section is present but thin."
        what = "short mechanism document" if whole else "short mechanism section"
        return make_check(*check, WARN, kind, [evidence(posix(places[index]), line, what)])
    if named := mention(repo, _MENTION, code=False):
        return make_check(*check, WARN, "Mechanism is mentioned without a full explanation.", [named])
    return miss(*check, "No incentive or mechanism documentation found.")


def _rank(whole: bool, sure: bool, first: bool, led: bool) -> int:
    if whole:
        return 0 if led else 4
    if sure:
        return 1 if first else 2 if led else 5
    return 3 if led else 6


def _explanations(document: Document, first: bool) -> Iterator[tuple[int, bool, bool, int]]:
    """(line, whether it is the whole document, whether its heading is clear, characters of text)."""
    lines = document.lines
    headings = [index for index, line in enumerate(lines) if line.kind == "heading"]
    title = headings[0] if headings and not any(_text(line) for line in lines[: headings[0]]) else None
    if not first and _whole(document.rel, lines[title].headings[-1] if title is not None else ""):
        yield 1, True, True, sum(len(_text(line)) for line in lines)
        return
    for index in headings:
        heading = lines[index].headings[-1]
        if index == title or _LOOKING.match(heading) or _TO_WRITE.search(heading) or DATED.search(heading):
            continue
        sure = bool(_SUBJECT.search(heading))
        if not sure and not _OPEN.search(heading):
            continue
        body = list(_section(lines, index))
        size = sum(map(len, body))
        if sure or (size >= _ENOUGH and _about_miners(" ".join(body))):
            yield lines[index].number, False, sure, size


def _whole(rel: Path, title: str) -> bool:
    """Whether the document is about the mechanism, by its name or its title."""
    name = re.sub(r"[^A-Za-z]+|(?<=[a-z])(?=[A-Z])", " ", rel.stem).strip()
    if DATED.search(title) or any(_LOOKING.match(text) or _TO_WRITE.search(text) for text in (title, name)):
        return False
    return bool(_NAMED.search(name) or _SUBJECT.search(title))


def _section(lines: tuple[Line, ...], index: int) -> Iterator[str]:
    """The text below a heading, its subsections included."""
    level = len(lines[index].headings)
    for line in lines[index + 1 :]:
        if line.kind == "heading" and len(line.headings) <= level:
            return
        if text := _text(line):
            yield text


def _text(line: Line) -> str:
    return _TAG.sub("", line.text).strip() if line.kind == "prose" else ""


def _about_miners(text: str) -> bool:
    return bool(_PAID.search(text) and _WHO.search(text))
