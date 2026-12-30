"""subnet-auditor timeline N: one subnet over months, what it held back of the miners' rewards beside what its code did.

The chain tells which part of the miners' rewards no miner got (see rewards.py). Where that moved by a fifth of the
rewards or more and stayed, the block is looked up, what the chain said right before it and at it, and the commits of the
main branch around it. That one follows the other is all that this shows; it does not say why.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import tempfile
import time
from bisect import bisect_left
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import asdict, dataclass, fields, replace
from pathlib import Path
from secrets import token_hex
from statistics import median_high, median_low

from auditor.chain import AT_ONCE, STANDARD, Ask, ChainError, node, plain
from auditor.invocation import quoted, started_as
from auditor.launch import _slug
from auditor.model import AuditError
from auditor.remote import is_url, validate_github_url
from auditor.secrets import has_key_material
from auditor.testsuite import is_test_path
from auditor.update import versions, watch
from auditor.update.facts import about_money, scoring_file
from auditor.update.memory import Memory
from auditor.update.rewards import CALL, NAMES, Shares, left, part, shared, whose, words
from auditor.update.watch import DAY, Change, Past, Turn, between, held, past, split_at, turned

SCHEMA = "slra-timeline/1"
WIDTH = 3  # days on each side of a step
LEAST = 0.2  # of the rewards
DAYS = 90
WEEK = 7 * 86400
READ, UNREAD, NONE = "read", "unread", "none"
_WIDEST = 100  # characters of the picture
_FILES = 5  # of one commit
_SHOWN = 4  # commits of one week
_NEAR = 0.1  # of the rewards: less than that is the same level
_LITTLE = 0.05
_LONGEST = 200  # characters of a message
_BURN = re.compile(
    r"(?i)(?<![a-z])(?:burn|recycl)|held back|hold(?:s|ing)? back"
)  # MINER_BURN, not "unburned"
_DIGEST = re.compile(r"(?i)\b(sha\d{3}:)[0-9a-f]{64,}")  # of an image, public by design, and long like a key


@dataclass(frozen=True)
class Commit:
    id: str
    moment: int  # as it stands in the commit; it can have been pushed later
    said: str
    pay: tuple[str, ...]  # files that it touched whose names speak of scores, weights or pay, a few of them
    speaks: bool  # there are such files, or the message speaks of that


@dataclass(frozen=True)
class Step:
    # the first block after it; None where it was not looked up, as sometimes on the page of all subnets
    block: int | None
    moment: int  # of that block, or of the reading after it
    earliest: int  # the same, or the reading before it
    before: float  # at the block before it, or at the reading before it
    after: float  # at the block, or at the reading after it
    days_before: float  # the middle of the readings of the three days before it
    days_after: float
    others: int  # moves of a fifth or more within these six days, without this one
    lasts: bool  # False: it is less than three days old
    miners: tuple[float, float]  # what they got of all rewards, the middles of the same days
    split: tuple[Shares, Shares] | None = None  # of all rewards, where the owner changed it at this block
    commits: int | None = None  # on the main branch in the week before; None: not known
    aside: int = (
        0  # where there are none: those that carry a date of that week and came in with a merge later
    )
    week: tuple[Commit, ...] = ()  # the newest of them, and others that speak of pay; the newest first
    next: Commit | None = None  # the first one after it
    old: str = ""  # the version of a week before
    new: str = ""  # and the one at the step


@dataclass(frozen=True)
class Timeline:
    netuid: int
    name: str
    repository: str | None
    block: int
    moment: int
    moments: tuple[int, ...]  # when it was read, the oldest first
    shares: tuple[float | None, ...]  # and what was held back; None where the chain has no note of it
    steps: tuple[Step, ...]
    code: str  # READ, UNREAD or NONE
    commits: tuple[Commit, ...]  # of the main branch in this time, the oldest first
    short: bool = False  # the chain began to keep this note later than the time that was asked for
    branch: str | None = None  # of a folder: the one that is checked out. None: the main branch
    origin: str = ""  # see watch.origin()
    split: Shares = shared(STANDARD)  # of all rewards at the last block, as the owner set it
    paid: Shares | None = None  # and what becomes of them there; None: the subnet pays none
    splits: tuple[Change, ...] = ()  # the oldest first
    split_since: int | None = (
        None  # the first reading with such a split, where there are earlier ones without
    )


def steps(shares: list[float | None], day: int = DAY, least: int = WIDTH) -> list[tuple[int, float]]:
    """Where three days and the next three differ by a fifth of the rewards or more.

    ``day``: the samples of one. A step has to be ``least`` days old, and a day younger than the first note of the chain.
    Two in the same direction are three days apart or more, and two in opposite ones two days."""
    width = WIDTH * day
    first = next(
        (at for at, one in enumerate(shares) if one is not None), 0
    )  # the subnet may be younger than that
    sizes: dict[int, float] = {}  # the largest jump near such a place that divides the two levels -> how much
    for at in range(first + day, len(shares) - least * day + 1):
        if None in shares[max(first, at - width) : at + width]:
            continue
        before, after = levels(shares, at, day)
        if abs(after - before) < LEAST:
            continue
        up = 1 if after > before else -1
        near = range(max(first + day, at - width // 2), min(len(shares) - least * day, at + width // 2) + 1)
        jumps = {one: up * ((shares[one] or 0.0) - (shares[one - 1] or 0.0)) for one in near}
        for jump in sorted(jumps, key=lambda one: -jumps[one]):
            before, after = levels(shares, jump, day)
            if jumps[jump] > 0 and up * (after - before) >= LEAST:
                sizes[jump] = after - before
                break
    found: dict[int, float] = {}
    for jump, size in sorted(sizes.items(), key=lambda one: (-abs(one[1]), one[0])):
        if all(abs(jump - one) >= (width if (found[one] > 0) == (size > 0) else 2 * day) for one in found):
            found[jump] = round(size, 2)
    return sorted(found.items())


def levels(shares: list[float | None], at: int, day: int = DAY) -> tuple[float, float]:
    """The middle of the three days before a sample, and of the three that begin with it: two values that were read. Of
    two that are in the middle it is the one that makes the step smaller, and none where they overlap."""
    old = [one for one in shares[max(0, at - WIDTH * day) : at] if one is not None] or [0.0]
    new = [one or 0.0 for one in shares[at : at + WIDTH * day]]
    if median_low(new) >= median_high(old):
        return median_high(old), median_low(new)
    if median_high(new) <= median_low(old):
        return median_low(old), median_high(new)
    return median_low(new), median_low(new)


def _others(shares: list[float | None], at: int) -> int:
    """How often it moved by a fifth or more in the six days around a step, without the step."""
    around = range(max(1, at - WIDTH * DAY + 1), min(len(shares), at + WIDTH * DAY))
    pairs = [(shares[one - 1], shares[one]) for one in around if one != at]
    return sum(None not in pair and abs(pair[1] - pair[0]) >= LEAST for pair in pairs)


@contextmanager
def history(url: str) -> Iterator[Path]:
    """The commits of the main branch and the names of their files, without what is in them."""
    address = validate_github_url(url)
    with tempfile.TemporaryDirectory(prefix="auditor-timeline-") as folder:
        command = [
            "git",
            "clone",
            "-q",
            "--bare",
            "--single-branch",
            "--no-tags",
            "--filter=blob:none",
            address,
            folder,
        ]
        try:
            subprocess.run(command, check=True, capture_output=True, timeout=300, stdin=subprocess.DEVNULL,
                           env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})  # fmt: skip
        except (OSError, subprocess.SubprocessError):
            raise AuditError("the repository cannot be read") from None
        yield Path(folder)


def read(
    ask: Ask, netuid: int, days: int = DAYS, repository: str | None = None, memory: Memory | None = None
) -> Timeline:
    """``repository``: another one than the chain names, an address or a folder."""
    folder = Path(repository) if repository and not is_url(repository) else None
    branch = (
        _checked_out(folder) if folder else None
    )  # what is wrong with it is said before the chain is read
    address = (
        f"https://github.com/{_slug(validate_github_url(repository))}" if repository and not folder else None
    )
    memory = memory or Memory()
    with watch.reading(memory):
        found = moved(ask, past(ask, days, memory), netuid, memory)
        found = replace(found, origin=watch.origin(ask, memory))
    if folder:
        return beside(replace(found, repository=str(folder), branch=branch), folder)
    if address:
        with history(address) as root:
            return beside(replace(found, repository=address), root)
    return with_code(found)


def _checked_out(folder: Path) -> str:
    """The branch of a folder, or HEAD."""
    if versions.git(folder, "rev-parse", "--is-shallow-repository").strip() == b"true":
        raise AuditError(
            f"{folder} holds only the newest part of its history: `git fetch --unshallow` brings the rest"
        )
    return plain(versions.git(folder, "rev-parse", "--abbrev-ref", "HEAD").decode("utf-8", "replace").strip())


def with_code(found: Timeline) -> Timeline:
    """The same with the commits of the repository that the chain names, where there is one that can be read."""
    if found.repository is None:
        return found
    try:
        with history(found.repository) as root:
            return beside(found, root)
    except AuditError:
        return replace(found, code=UNREAD)


def moved(ask: Ask, past: Past, netuid: int, memory: Memory, look_up: bool = True) -> Timeline:
    """What the chain says of one subnet. Without ``look_up`` only blocks that the memory knows are given."""
    if netuid not in past.known:
        raise ChainError(f"there is no subnet {netuid} on this network")
    shares = held(past, netuid)
    splits = [None if one is None else split_at(row, netuid) for one, row in zip(shares, past.rows)]
    got = [None if one is None else left(one, of or STANDARD) for one, of in zip(shares, splits)]

    def step(at: int) -> Step:
        there = memory.turn(between(past, netuid, at))
        if look_up or there:
            turn = turned(ask, past, netuid, at, memory)
        else:
            turn = Turn(None, past.moments[at], shares[at - 1], shares[at])
        earliest = past.moments[at - 1] if turn.block is None else turn.moment
        days, lasts = (*levels(shares, at), _others(shares, at)), at + WIDTH * DAY <= len(shares)
        ends = turn.before, turn.after
        return Step(turn.block, turn.moment, earliest, *ends, *days, lasts, levels(got, at), turn.split)

    with ThreadPoolExecutor(AT_ONCE) as pool:
        found = tuple(pool.map(step, _places(shares)))
    _, name, written = past.known[netuid]
    slug = _slug(written)
    address = f"https://github.com/{slug}" if slug else None
    read_ = past.blocks[-1], past.moments[-1], past.moments, tuple(shares)
    whole = {at: shared(one) for at, one in enumerate(splits) if one}
    changes = tuple(
        Change(past.moments[at - 1], past.moments[at], whole[at - 1], one)
        for at, one in whole.items()
        if at - 1 in whole and whole[at - 1] != one
    )
    since = next(
        (
            past.moments[at]
            for at, row in enumerate(past.rows)
            if at and row[2] is not None and past.rows[at - 1][2] is None
        ),
        None,
    )
    now = whole.get(len(splits) - 1, shared(STANDARD)), past.paid[netuid]
    told = Timeline(netuid, name, address, *read_, found, NONE, (), past.short)
    return replace(told, split=now[0], paid=now[1], splits=changes, split_since=since)


def look_up(ask: Ask, past: Past, memory: Memory, netuids: list[int], most: int) -> int:
    """The blocks of the newest steps that the memory does not know. How many are left."""
    left = [
        (-at, netuid)
        for netuid in netuids
        for at in _places(held(past, netuid))
        if memory.turn(between(past, netuid, at)) is None
    ]
    with ThreadPoolExecutor(AT_ONCE) as pool:
        list(pool.map(lambda one: turned(ask, past, one[1], -one[0], memory), sorted(left)[:most]))
    return max(0, len(left) - most)


def _places(shares: list[float | None]) -> list[int]:
    return [at for at, _ in steps(shares, DAY, 1)]


def beside(found: Timeline, root: Path) -> Timeline:
    """The same with the commits of the main branch."""

    def dates(*args: str) -> list[tuple[str, int]]:
        listed = versions.git(root, "log", "--no-show-signature", *args, "--format=%H %ct", "HEAD")
        return [(one, int(second)) for one, second in map(str.split, listed.decode().splitlines())]

    every = dates("--first-parent")  # the newest first
    place = {one: at for at, (one, _) in enumerate(every)}
    others = [second for one, second in dates() if one not in place]
    start = found.moments[0]
    told = _told(root, [one for one in every if start - WEEK <= one[1] <= found.moment])

    def seen(step: Step) -> Step:
        if step.block is None:
            return step  # which of the commits came before it is not known
        begins = step.moment - WEEK
        there = [one for one in told if begins < one.moment <= step.moment]
        step = replace(step, next=next((one for one in told if one.moment > step.moment), None))
        older = [at for at, (_, second) in enumerate(every) if second <= begins]
        if not there and not older:
            return step  # the history does not reach back
        # by their places in the history and not by the clock: a clock can be wrong
        new = min(place[one.id] for one in there) if there else older[0]
        old = next((at for at in older if at >= new), None)
        return replace(
            step,
            commits=len(there),
            aside=0 if there else sum(begins < second <= step.moment for second in others),
            week=_some(there),
            old="" if old is None else every[old][0],
            new=every[new][0],
        )

    shown = tuple(one for one in told if one.moment >= start)
    return replace(found, steps=tuple(map(seen, found.steps)), code=READ, commits=shown)


def _some(there: list[Commit]) -> tuple[Commit, ...]:
    """Of a busy week the newest one and those that speak of burning or else of pay, or else the newest few."""
    if len(there) <= _SHOWN:
        return tuple(reversed(there))
    newest, *rest = reversed(there)
    speaking = sorted((one for one in rest if one.speaks), key=lambda one: not _BURN.search(one.said))
    some = speaking[: _SHOWN - 1] or rest[: _SHOWN - 1]
    return (newest, *sorted(some, key=lambda one: -one.moment))


def _told(root: Path, some: list[tuple[str, int]]) -> list[Commit]:
    """Those commits, the oldest first."""
    if not some:
        return []
    mark = token_hex(16)  # what an author cannot have written into a message or a name
    log = versions.git(root, "log", "--stdin", "--no-walk=unsorted", "--no-show-signature", "--no-ext-diff",
                       "--no-renames", "--first-parent", "-m", "--name-only", "-z", f"--format={mark}%H{mark}%s{mark}%b{mark}",
                       given="\n".join(one for one, _ in some).encode())  # fmt: skip
    moments, found = dict(some), []
    parts = log.decode("utf-8", "replace").split(mark)[1:]
    for one, subject, body, names in zip(*[iter(parts)] * 4):
        if subject.startswith(
            "Merge "
        ):  # the title of the pull request, and not what git wrote about conflicts
            lines = (line for line in body.splitlines() if line.strip() and not line.lstrip().startswith("#"))
            subject = next(lines, subject)
        said = _quoted(subject)
        files = [name.strip("\n") for name in names.split("\0")]
        pay = [plain(name) for name in files if name and scoring_file(name) and not is_test_path(Path(name))]
        speaks = bool(pay) or about_money(said) or bool(_BURN.search(said))
        found.append(Commit(one, moments[one], said, tuple(pay[:_FILES]), speaks))
    return sorted(found, key=lambda one: one.moment)


def _quoted(message: str) -> str:
    """The words of an author as one line, for between two backticks or as the text of a page: `<` and `>` stay."""
    message = _DIGEST.sub(r"\1...", message)
    if has_key_material(message):
        return "a message with a long code, not repeated here"
    line = " ".join("".join(one if one.isprintable() else " " for one in message).replace("`", "'").split())
    return (line if len(line) <= _LONGEST else line[: _LONGEST - 1] + "…") or "without a message"


# ---- What is shown


def to_json(found: Timeline) -> str:
    return json.dumps({"schema": SCHEMA, **asdict(found)}, indent=2) + "\n"


def to_markdown(found: Timeline, how: Callable[[str, str, str], str] | None = None) -> str:
    """``how``: what to ask for the changes between two versions of a repository; else it is the command."""
    days = len(found.shares) // DAY
    name = f", {found.name.translate({91: 40, 93: 41, 42: None})}" if found.name else ""  # [ ] *
    now, since = state(found)
    lines = [f"# Subnet {found.netuid}{name}: {days} days", ""]
    lines += [f"**{now}**, at block {found.block:,}, {watch.when(found.moment)}. {since}".rstrip(), ""]
    if found.paid is not None:
        lines += [f"Of all its rewards now: {words(found.paid)}.", ""]
    if found.short:
        lines += [
            f"The chain keeps this note only since {watch.when(found.moments[0])[:10]}: these are {days} days.",
            "",
        ]
    lines += [*_picture(found), ""]
    if not found.steps:
        lines += ["No step of a fifth of the rewards or more that lasted.", ""]
    for number, one in enumerate(found.steps, 1):
        lines += [*_step(number, one, found, how or _command), ""]
    lines += _splits(found)
    return "\n".join([*lines, *_notes(found), ""])


def state(found: Timeline) -> tuple[str, str]:
    """What is held back at the last block that was read; and since when, and how many steps there are."""
    shares, moments = found.shares, found.moments
    now, at, days = shares[-1], len(shares) - 1, len(shares) // DAY
    steps_ = ""
    if found.steps:
        count = "was one step" if len(found.steps) == 1 else f"were {len(found.steps)} steps"
        steps_ = f"In {days} days there {count} of a fifth of the rewards or more."
    if found.paid is None:
        return "The subnet pays no rewards now", steps_
    if now is None:
        return "The chain has no note of it yet", ""
    if found.paid.miners == 0:
        if found.paid.validators > found.split.validators + 0.004:
            return "The recorded miner share is 0 %. Validators receive that allocation", steps_
        if now == 0:
            return "The recorded miner share of all rewards is now 0 %", steps_
    while at and (one := shares[at - 1]) is not None and abs(one - now) < _NEAR:
        at -= 1
    step = next(
        (
            number
            for number, one in enumerate(found.steps, 1)
            if at and moments[at - 1] < one.moment <= moments[at]
        ),
        0,
    )
    if at == 0:
        since = f"So it was in all {days} days."
    elif shares[at - 1] is None:
        since = "So it was since the chain has a note of it."
    elif step:
        since = f"So it is since {watch.when(found.steps[step - 1].moment)[:10]}, step {step}."
    elif at >= len(shares) - DAY:
        since = f"That is new: on {watch.when(moments[at - 1])} it was {part(shares[at - 1])}."
    else:
        since = f"So it is since {watch.when(moments[at])[:10]}."
    since = f"{since} {steps_}".rstrip()
    if now == 0:
        return "Now the recorded share held back is 0 %", since
    kinds = [kind for kind in ("burned", "recycled") if getattr(found.paid, kind) > 0]
    how = f" ({' and '.join(kinds)})" if kinds else ""
    return f"Now {part(now)} {whose(found.split)} are held back{how}", since


def ends(one: Step) -> tuple[float, float]:
    """What it is called by: the two values at its block, or those of the days where no single block made the step."""
    small = abs(one.after - one.before) < LEAST
    return (one.days_before, one.days_after) if small else (one.before, one.after)


def direction(one: Step) -> str:
    """Not what is held back decides that: an owner can burn what was his own."""
    old, new = one.miners
    if abs(new - old) < 0.005:
        return "as much of all as before"
    return "less" if new < old else "more"


def around(one: Step) -> list[str]:
    """What the two values of its title do not tell."""
    said = [f"At this block {watch.changed(one.split)}"] if one.split else []
    if not one.lasts:
        said.append("It is less than three days old: it may not last.")
    before, after = part(one.days_before), part(one.days_after)
    if ends(one) != (one.before, one.after):
        here = "between these two" if one.block is None else "at this block"
        said.append(f"It moved in several parts: {here} from {part(one.before)} to {part(one.after)}.")
    elif abs(one.days_before - one.before) >= _LITTLE:
        said.append(f"The middle of the three days before it is {before}, and of the readings since {after}.")
    elif abs(one.days_after - one.after) >= _LITTLE:
        said.append(
            f"The middle of the readings {'of the three days ' if one.lasts else ''}after it is {after}."
        )
    if one.others > 1:
        said.append(
            f"It went to and fro: {one.others} more moves of a fifth or more within three days of it."
        )
    return said


def listed(one: Step, where: str = "the main branch") -> str:
    """What stands above the commits of the week before a step, or in their place."""
    if one.commits is None:
        if one.next is None:
            return "The public history does not reach back to the week before it."
        return f"The public history begins {_long(one.next.moment - one.moment)} after it."
    if not one.commits:
        said = f"No commit on {where} in the week before."
        if one.aside:
            some = "One commit that carries" if one.aside == 1 else f"{one.aside} commits that carry"
            said += f" {some} a date of that week came in with a merge later."
        return said
    count = "One commit" if one.commits == 1 else f"{one.commits} commits"
    begins = "" if one.old else " The public history begins there."
    if one.commits == len(one.week):
        return f"{count} on {where} in the week before.{begins}"
    picked = len(one.week) - 1
    few = f"the newest, and {picked} picked by {'its' if picked == 1 else 'their'} words"
    chosen = few if all(told.speaks for told in one.week[1:]) else f"the newest {len(one.week)}"
    return f"{count} on {where} in the week before; {chosen}:{begins}"


def _picture(found: Timeline) -> list[str]:
    """Held back, the commits and the steps, above each other; one character for one day or more."""
    days = -(-len(found.shares) // DAY)
    wide = -(-days // _WIDEST) * DAY  # samples
    size = -(-len(found.shares) // wide)

    def place(moment: int) -> int:
        return min(size - 1, _sample(found, moment) // wide)

    held = "".join(_bar(found.shares[at : at + wide]) for at in range(0, len(found.shares), wide))
    code = [" "] * size
    for one in found.commits:
        code[place(one.moment)] = "o" if one.speaks or code[place(one.moment)] == "o" else "."
    rows: list[str] = []  # the numbers of the steps; two that would touch stand in two rows
    for number, step in enumerate(found.steps, 1):
        at = min(place(step.moment), max(0, size - len(str(number))))
        row = next((one for one in range(len(rows)) if len(rows[one]) < at or not rows[one]), len(rows))
        rows[row:row + 1] = [(rows[row] if row < len(rows) else "").ljust(at) + str(number)]  # fmt: skip
    each = "a day" if wide == DAY else f"{wide // DAY} days"
    lines = ["```text", f"held back  {held}".rstrip()]
    if found.code == READ:
        lines.append(f"commits    {''.join(code)}".rstrip())
    lines += [f"{'steps' if not at else '':<11}{row}" for at, row in enumerate(rows)]
    first, last = (time.strftime("%Y-%m-%d", time.gmtime(one)) for one in (found.moments[0], found.moment))
    lines += [f"           {first}{last:>{max(0, size - 10)}}", "```", ""]
    said = f"One character is {each}. Held back: up to █ where no miner gets any of what neither validators nor owner get, ▒ where it moved by a fifth or more"
    said += f" within {'that day' if wide == DAY else 'these days'}"
    said += ", ? where the chain has no note of it." if None in found.shares else "."
    if found.code == READ:
        said += f" Commits on {_where(found)}: o where the message or the name of a file speaks of scores, weights or pay, . for the others."
    return [*lines, said]


def _where(found: Timeline) -> str:
    if found.branch is None:
        return "the main branch"
    return "the version that is checked out" if found.branch == "HEAD" else f"the branch `{found.branch}`"


def _sample(found: Timeline, moment: int) -> int:
    """The number of the first sample at or after it: a commit stands with what was read after it."""
    return min(bisect_left(found.moments, moment), len(found.moments) - 1)


def _bar(shares: tuple[float | None, ...]) -> str:
    known = [one for one in shares if one is not None]
    if not known:
        return "?"
    if max(known) - min(known) >= LEAST:
        return "▒"  # a height between the two was never there
    share = median_high(known)
    return " " if share == 0 else "▁▂▃▄▅▆▇█"[max(0, round(share * 8) - 1)]


def _step(number: int, one: Step, found: Timeline, how: Callable[[str, str, str], str]) -> list[str]:
    (before, after), where = ends(one), _where(found)
    lines = [f"## {number}. From {part(before)} to {part(after)}: the miners get {direction(one)}", ""]
    place = f"At block {one.block:,}, {watch.when(one.moment)}." if one.block is not None else (
        f"Between {watch.when(one.earliest)} and {watch.when(one.moment)}.")  # fmt: skip
    lines += [" ".join([place, *around(one)]), ""]
    if found.code != READ or one.block is None:
        return lines[:-1]
    said = listed(one, where)
    lines.append(f"**{said}**" if one.commits == 0 and not one.aside else said)
    if one.week:
        lines += ["", *(f"- {_long(one.moment - told.moment)} before: {_said(told)}" for told in one.week)]
        if one.commits > len(one.week):
            lines.append(f"- and {one.commits - len(one.week)} more, not listed")
    if one.next and one.commits is None:
        lines += ["", f"Its first commit: {_said(one.next)}"]
    elif one.next:
        lines += ["", f"The next one came {_long(one.next.moment - one.moment)} later: {_said(one.next)}"]
    elif one.commits is not None:
        lines += ["", "None came since."]
    if one.week and one.old and found.repository:
        lines += ["", f"What that week changed: {how(found.repository, one.old, one.new)}"]
    return lines


def _splits(found: Timeline) -> list[str]:
    """What the owner set for all rewards, where that changed."""
    if not found.splits:
        return []
    names = [one.name for one in fields(Shares) if any(getattr(a, one.name) or getattr(b, one.name)
             for a, b in ((change.before, change.after) for change in found.splits))]  # fmt: skip
    heads = [NAMES.get(name, name).capitalize() for name in names]
    lines = ["## The owner's split of all rewards", "", f"| After | Until | {' | '.join(heads)} |",
             "|---|---|" + "---|" * len(names)]  # fmt: skip
    for one in found.splits:
        pairs = [(part(getattr(one.before, name)), part(getattr(one.after, name))) for name in names]
        moved_ = " | ".join(old if old == new else f"{old} → {new}" for old, new in pairs)
        lines.append(f"| {watch.when(one.earliest)} | {watch.when(one.moment)} | {moved_} |")
    since = (
        f" The chain has such a split only since {watch.when(found.split_since)[:10]}."
        if found.split_since
        else ""
    )
    return [
        *lines,
        "",
        f"It was read every twelve hours, and changed somewhere between the two times. {CALL}{since}",
        "",
    ]


def _command(repository: str, old: str, new: str) -> str:
    return f"`{started_as()} update {quoted(repository)} --from {old} --to {new}`"  # GitHub wants whole ids


def _said(one: Commit) -> str:
    files = f" It touched {', '.join(f'`{name}`' for name in one.pay)}." if one.pay else ""
    return f"`{one.said}` (`{one.id[:12]}`).{files}"


def _long(seconds: int) -> str:
    for size, name in ((86400, "day"), (3600, "hour"), (60, "minute")):
        if seconds >= (2 * size if name != "minute" else size):
            count = round(seconds / size)
            return f"{count} {name}{'' if count == 1 else 's'}"
    return "less than a minute"


def about_code(found: Timeline) -> str:
    """How busy the repository was, and what is not known."""
    if found.code == NONE:
        return "The chain names no repository on GitHub for this subnet."
    if found.code == UNREAD:
        return f"Its repository, {found.repository}, could not be read."
    busy, days = len({_sample(found, one.moment) // DAY for one in found.commits}), len(found.shares) // DAY
    where = _where(found)
    often = ", so that one came shortly before a step says little" if busy > days / 2 else ""
    return (
        f"{where[0].upper()}{where[1:]} had commits on {busy} of the {days} days{often}. A step after a commit does not "
        "prove that the commit caused it. The times are those that the commits carry; one can have been pushed later. "
        "Other branches, private code and what a team wrote in its chat are not read."
    )


def _notes(found: Timeline) -> list[str]:
    other = " `--repository` takes one." if found.code == NONE else ""
    return [about_code(found) + other, "", watch.NOTE, *(["", found.origin] if found.origin else [])]


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog=f"{started_as()} timeline",
        description="One subnet over months: which part of the miners' rewards was held back, each step in it with its block, "
        "and what the main branch of its repository did before and after. No key is needed, and nothing is run.",
        epilog="Exit code: 0, or 3 if the chain or a repository that was given cannot be read.",
    )
    parser.add_argument("netuid", type=int, metavar="N", help="the number of the subnet")
    parser.add_argument("--days", type=int, default=DAYS, metavar="N", help=f"14 to 365 (default {DAYS})")
    parser.add_argument(
        "--repository",
        metavar="WHERE",
        help="another one than the chain names: an address on GitHub or a folder",
    )
    parser.add_argument(
        "--network", default=watch.HISTORY, metavar="NODE", help="a node that keeps the history"
    )
    parser.add_argument("--fresh", action="store_true", help=watch.FRESH)
    parser.add_argument("--json", action="store_true", help="emit JSON instead of Markdown")
    given = parser.parse_args(argv)
    if not 0 < given.netuid <= 0xFFFF:
        parser.error("the subnet must be a number from 1 to 65535")
    if not 14 <= given.days <= 365:
        parser.error("--days must be a number from 14 to 365")
    memory = watch.remembered(given.fresh)
    found = read(node(given.network), given.netuid, given.days, given.repository, memory)
    print((to_json if given.json else to_markdown)(found), end="")
    return 0
