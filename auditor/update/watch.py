"""subnet-auditor watch [--netuid N ...]: which part of the miners' rewards is held back on each subnet, and since when.

An owner can have a part of all rewards burned or recycled before anybody gets one, and a subnet can send the miners' part
to neurons of its own owner, where the chain burns or recycles it. Both are counted here, see rewards.py. This is read for
all subnets at once, every twelve hours of the last four weeks. Nothing here says why: a design, a pause before the launch
and a mistake look the same on the chain.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import time
from collections.abc import Iterable, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from statistics import median

from auditor.chain import (
    AT_ONCE,
    STANDARD,
    Ask,
    ChainError,
    Split,
    _identity,
    _values,
    node,
    split,
    storage_key,
    withheld,
)
from auditor.invocation import started_as
from auditor.update.memory import Memory, usual
from auditor.update.receipt import HISTORY, TIME_KEY, incentives
from auditor.update.rewards import CALL, Shares, alike, difference, held_back, part, shared, words

EVERY = 3600  # blocks, twelve hours: a node gives out only so much of the past
DAY = 2  # samples
DAYS = 28
_LAST = 3  # samples, the last day or a little less
_WEEK = 7 * DAY
_MONTH = 30 * DAY
_STEP = 0.1  # of the rewards; less than that is no news
_KEYS = 200  # at once
_AGAIN = 2  # of the lent blocks, and of the lent steps
_BEAT = 360  # blocks from one payout of a subnet to the next: only there the part is noted anew
_FIRST = 107  # and this is where most subnets have theirs: (block + netuid) % 360, as seen in December 2026


@dataclass(frozen=True)
class Turn:
    """The largest step of a change: the first block after it."""

    block: int
    moment: int
    before: float  # at the block before it
    after: float  # at this one
    split: tuple[Shares, Shares] | None = None  # of all rewards, where the owner changed it at this block


@dataclass(frozen=True)
class Change:
    """The owner set another split of all rewards between two readings."""

    earliest: int
    moment: int
    before: Shares
    after: Shares


@dataclass(frozen=True)
class Subnet:
    netuid: int
    name: str
    repository: str  # as the owner wrote it on the chain
    now: float  # at the last block that was read
    day: float  # the middle of the last day: what is compared
    low: float | None  # on the two weeks that ended a week ago; None for a subnet that is too young
    high: float | None
    turned: Turn | None  # where the last day is outside of that, by a tenth or more
    shares: tuple[float | None, ...]  # the oldest first
    paid: Shares | None  # what becomes of all its rewards at the last block; None: it pays none
    split: Shares = shared(STANDARD)  # of all rewards, as the owner set it
    # the split of a week ago and this one, where they differ, and the two readings of the last change
    recut: Change | None = None


@dataclass(frozen=True)
class Watch:
    block: int
    moment: int
    moments: tuple[int, ...]  # of the shares, the oldest first
    subnets: tuple[Subnet, ...]
    origin: str = ""  # see origin()


@dataclass(frozen=True)
class Past:
    """What was held back on all subnets, the oldest first. To ask for one or for all is the same work for a node."""

    known: dict[
        int, tuple[int, str, str]
    ]  # netuid -> the block of its registration, its name, its repository
    blocks: tuple[int, ...]
    hashes: tuple[str, ...]
    moments: tuple[int, ...]
    rows: tuple[list, ...]  # as the memory keeps them
    short: bool  # the chain began to keep this note later than the time that was asked for
    paid: dict[
        int, Shares | None
    ]  # what becomes of all rewards at the last block; None: the subnet pays none


def read(ask: Ask, only: Iterable[int] = (), memory: Memory | None = None) -> Watch:
    memory, only = memory or Memory(), sorted(set(only))
    with reading(memory):
        found = past(ask, DAYS, memory)
        if missing := [one for one in only if one not in found.known]:
            raise ChainError(f"there is no subnet {missing[0]} on this network")
        with ThreadPoolExecutor(AT_ONCE) as pool:
            subnets = tuple(pool.map(lambda one: _subnet(ask, found, one, memory), only or found.known))
        there = tuple(one for one in subnets if one is not None)
        return Watch(found.blocks[-1], found.moments[-1], found.moments, there, origin(ask, memory))


@contextmanager
def reading(memory: Memory) -> Iterator[None]:
    """Whatever a node says that cannot be read becomes one error, and what was read before it is kept."""
    try:
        yield
    except (KeyError, TypeError, ValueError, IndexError, AttributeError):
        raise ChainError("the node gave no answer that can be read") from None
    except ChainError as error:
        if "discarded" in str(error):
            raise ChainError(
                "this node does not keep the history of the chain: leave out --network"
            ) from None
        raise
    finally:
        memory.keep()


def past(ask: Ask, days: int, memory: Memory) -> Past:
    """The newest final block, and before it the same blocks whenever it is asked."""
    head = int(ask("chain_getHeader", [ask("chain_getFinalizedHead", [])])["number"], 16)
    grid = range(head - head % EVERY, 0, -EVERY)[: days * DAY]
    blocks = tuple(sorted({head, *grid})[-days * DAY :])
    hashes = tuple(_hashes(ask, blocks))
    known = _subnets(ask, hashes[-1])
    rows: dict[str, list] = {}

    def sample(one: tuple[int, str]) -> None:
        block, at = one
        wanted = [netuid for netuid in known if known[netuid][0] <= block]
        rows[at] = memory.block(at, wanted) or _row(ask, wanted, at)
        if block % EVERY == 0 and at not in memory.lent[0]:  # nobody asks for the newest block again
            memory.blocks[at] = rows[at]

    def noted(at: str) -> bool:
        return any(share is not None for share in rows[at][1].values())

    left, begins = list(zip(blocks, hashes)), 0
    with ThreadPoolExecutor(AT_ONCE) as pool:
        while left:  # the newest month first: the chain does not keep this note since it began
            left, part = left[:-_MONTH], left[-_MONTH:]
            list(pool.map(sample, part))
            if not noted(part[0][1]):
                begins = len(left) + next((at for at, (_, one) in enumerate(part) if noted(one)), 0)
                break
    blocks, hashes = blocks[begins:], hashes[begins:]
    read_ = tuple(rows[at] for at in hashes)
    moments = tuple(row[0] for row in read_)
    return Past(known, blocks, hashes, moments, read_, bool(begins), _paid(ask, known, read_[-1], hashes[-1]))


def _row(ask: Ask, netuids: Iterable[int], at: str) -> list:
    """As the memory keeps it: the second of a block, the chain's notes, and the splits that are not the standard one."""
    notes = {netuid: storage_key("MinerBurned", netuid) for netuid in netuids}
    splits = {netuid: storage_key("SubnetEmissionWeights", netuid) for netuid in notes}
    found = _values(ask, [TIME_KEY, *notes.values(), *splits.values()], at)
    there = {str(netuid): split(found[key]) for netuid, key in splits.items()}
    others = {netuid: list(one) for netuid, one in there.items() if one not in (None, STANDARD)}
    noted = {str(netuid): withheld(found[key]) for netuid, key in notes.items()}
    return [_second(found[TIME_KEY]), noted, others if any(there.values()) else None]


def _paid(ask: Ask, known: Iterable[int], row: list, at: str) -> dict[int, Shares | None]:
    """What becomes of all rewards at a block. A subnet can pay nothing, or no miner can have a part, and the chain notes
    a zero for both."""
    names = {"RecycleOrBurn": "identity", "SubnetAlphaOutEmission": "identity", "SubtokenEnabled": "identity",
             "FirstEmissionBlockNumber": "identity", "NetworkRegistrationAllowed": "identity",
             "MechanismCountCurrent": "twox64", "MechanismEmissionSplit": "twox64"}  # fmt: skip
    keys = {(name, one): storage_key(name, one, how) for name, how in names.items() for one in known}
    told = _values(ask, list(keys.values()), at)
    said = {one: int.from_bytes(told[key] or b"", "little") for one, key in keys.items()}

    def pays(one: int) -> bool:
        """The three conditions of the chain; what it paid at last stays where it pays no more."""
        opened = told[keys["NetworkRegistrationAllowed", one]] != b"\0"
        started = told[keys["FirstEmissionBlockNumber", one]] is not None and said["SubtokenEnabled", one]
        return bool(opened and started and said["SubnetAlphaOutEmission", one])

    # each mechanism of a subnet has a list of its own
    parts = {one: [storage_key("Incentive", one + 4096 * at) for at in range(said["MechanismCountCurrent", one] or 1)]
             for one in known}  # fmt: skip
    earned = _values(ask, [key for some in parts.values() for key in some], at)
    found: dict[int, Shares | None] = {}
    for one in known:
        noted, recycles = row[1].get(str(one)) or 0.0, bool(said["RecycleOrBurn", one])
        size = _sizes(told[keys["MechanismEmissionSplit", one]], len(parts[one]))
        earning = sum(part for part, key in zip(size, parts[one]) if incentives(earned[key])) / sum(size)
        found[one] = shared(split_at(row, one) or STANDARD, noted, recycles, earning) if pays(one) else None
    return found


def _sizes(data: bytes | None, count: int) -> list[int]:
    """How the miners' part is divided between the mechanisms of a subnet: evenly, unless its owner set it."""
    sizes = [int.from_bytes(data[at : at + 2], "little") for at in range(1, len(data), 2)] if data else []
    return sizes if len(sizes) == count and any(sizes) else [1] * count


def split_at(row: list, netuid: int) -> Split | None:
    """None where the chain did not have it yet: nothing was burned by it then."""
    return None if row[2] is None else Split(*row[2].get(str(netuid), STANDARD))


def held(past: Past, netuid: int) -> list[float | None]:
    born = past.known[netuid][0]
    return [
        held_back(row[1].get(str(netuid)), split_at(row, netuid)) if block >= born else None
        for block, row in zip(past.blocks, past.rows)
    ]


def between(past: Past, netuid: int, at: int) -> str:
    return f"{netuid} {past.hashes[at - 1]} {past.hashes[at]}"


def turned(ask: Ask, past: Past, netuid: int, at: int, memory: Memory) -> Turn:
    """The step between a sample and the one before it."""
    known = memory.turn(between(past, netuid, at))
    if known is None:
        shares = held(past, netuid)
        ends = past.blocks[at - 1], past.blocks[at], shares[at - 1], shares[at]
        known = memory.turns[between(past, netuid, at)] = _turn(ask, netuid, *ends, memory.beat(netuid))
    return as_turn(known)


def as_turn(kept: list) -> Turn:
    *turn, changed = kept
    return Turn(*turn, changed and tuple(shared(Split(*one)) for one in changed))


def origin(ask: Ask, memory: Memory) -> str:
    """Where the readings come from that nobody made here, said after some of them were asked for again."""
    blocks, turns = map(sorted, memory.lent)
    if memory.copy is None or not blocks + turns:
        return ""
    some = [(_row_again, at, memory.copy.blocks[at]) for at in _any(blocks)]
    some += [(_turn_again, at, memory.copy.turns[at]) for at in _any(turns)]
    with ThreadPoolExecutor(AT_ONCE) as pool:
        if not all(pool.map(lambda one: one[0](ask, *one[1:]) == one[2], some)):
            memory.path = None  # what was worked out from it is not kept
            raise ChainError(
                "the published copy of earlier readings does not agree with the chain: use --fresh"
            )
    return (f"{len(blocks) + len(turns)} of the readings come from the copy that this project publishes with its bulletin. "
            f"{len(some)} of them, picked at random, were asked of the chain again now, and it says the same.")  # fmt: skip


def _any(some: list[str]) -> list[str]:
    return random.sample(some, min(_AGAIN, len(some)))


def _row_again(ask: Ask, at: str, told: list) -> list:
    return _row(ask, map(int, told[1]), at)


def _turn_again(ask: Ask, at: str, told: list) -> list:
    netuid = int(at.split()[0])
    return _step(told[0], netuid, *(_row(ask, [netuid], one) for one in _hashes(ask, [told[0] - 1, told[0]])))


def _step(block: int, netuid: int, before: list, after: list) -> list:
    """As the memory keeps it, from what was read at the block before a step and at its own."""
    old, new = split_at(before, netuid), split_at(after, netuid)
    shares = [held_back(row[1][str(netuid)], one) or 0.0 for row, one in ((before, old), (after, new))]
    return [block, after[0], *shares, None if old is None or old == new else [list(old), list(new)]]


def _subnets(ask: Ask, at: str) -> dict[int, tuple[int, str, str]]:
    """netuid -> the block of its registration, its name and its repository."""
    found: dict[int, tuple[int, str, str]] = {}
    for first in range(0, 1 << 16, _KEYS):
        some = range(max(1, first), first + _KEYS)
        there = _values(ask, [storage_key("NetworksAdded", one) for one in some], at)
        some = [one for one in some if (there[storage_key("NetworksAdded", one)] or b"\0") != b"\0"]
        if not some:
            break  # numbers are given in order
        names = {one: storage_key("SubnetIdentitiesV3", one, "blake2") for one in some}
        born = {one: storage_key("NetworkRegisteredAt", one) for one in some}
        told = _values(ask, [*names.values(), *born.values()], at)
        for one in some:
            found[one] = int.from_bytes(told[born[one]] or b"", "little"), *_identity(told[names[one]])
    return found


def _subnet(ask: Ask, past: Past, netuid: int, memory: Memory) -> Subnet | None:
    shares = held(past, netuid)[::-1]
    day = [one for one in shares[:_LAST] if one is not None]
    if not day:
        return None
    now = median(day)  # one reading alone can be a blink
    before = [one for one in shares[_WEEK : 3 * _WEEK] if one is not None]
    low, high = (min(before), max(before)) if len(before) >= _WEEK else (None, None)
    turn = None
    if low is not None and high is not None and not low - _STEP < now < high + _STEP:
        up = 1 if now > high else -1
        week = shares[: _WEEK + 1]
        steps = [
            (up * (new - old), back)
            for back, (new, old) in enumerate(zip(week, week[1:]))
            if None not in (new, old)
        ]
        _, back = max(steps)
        turn = turned(ask, past, netuid, len(shares) - 1 - back, memory)
    rest = turn, tuple(reversed(shares)), past.paid[netuid], *_recut(past, netuid)
    return Subnet(netuid, *past.known[netuid][1:], day[0], now, low, high, *rest)


def _recut(past: Past, netuid: int) -> tuple[Shares, Change | None]:
    """The split of all rewards, and what its owner made of it in the last week."""
    readings = list(zip(past.blocks, past.moments, past.rows))[-_WEEK - 1 :]
    week = [(moment, split_at(row, netuid) or STANDARD) for block, moment, row in readings
            if block >= past.known[netuid][0]]  # fmt: skip
    old, new = shared(week[0][1]), shared(week[-1][1])
    if alike(old, new):
        return new, None
    at = max(at for at in range(1, len(week)) if week[at][1] != week[at - 1][1])
    return new, Change(week[at - 1][0], week[at][0], old, new)


def _turn(
    ask: Ask, netuid: int, before: int, after: int, old: float, new: float, beat: int | None = None
) -> list:
    """The step between two samples, found by halving: first among the blocks where a payout is due, and among all of
    them only where that does not fit, as where the owner changed the split. ``beat``: one block of a payout of this
    subnet, if any is known."""
    hashes = _hashes(ask, range(before, after + 1))
    seen: dict[int, list] = {}

    def share(block: int) -> float:
        if block not in seen:
            seen[block] = _row(ask, [netuid], hashes[block - before])
        return held_back(seen[block][1][str(netuid)], split_at(seen[block], netuid)) or 0.0

    def halved(blocks: Sequence[int]) -> tuple[int, int]:
        """Two neighbours of these: the last one that is like the old sample, the first one that is like the new one."""
        low, high = 0, len(blocks) - 1
        while high - low > 1:
            middle = (low + high) // 2
            value = share(blocks[middle])
            low, high = (low, middle) if abs(value - new) <= abs(value - old) else (middle, high)
        return blocks[low], blocks[high]

    rhythm = (_FIRST - netuid if beat is None else beat) % _BEAT
    low, high = halved([before, *(one for one in range(before + 1, after) if one % _BEAT == rhythm), after])
    if high - low > 1:
        low, high = halved([low, high - 1, high])
        low, high = halved(range(low, high + 1))
    share(low), share(high)
    return _step(high, netuid, seen[low], seen[high])


def _hashes(ask: Ask, blocks: Iterable[int]) -> list[str]:
    numbers = list(blocks)
    found = ask("chain_getBlockHash", [numbers])
    if (
        not isinstance(found, list)
        or len(found) != len(numbers)
        or not all(isinstance(one, str) for one in found)
    ):
        raise ValueError("not the blocks that were asked for")
    return found


def _second(value: bytes | None) -> int:
    return int.from_bytes(value or b"", "little") // 1000


# ---- What is shown


def to_markdown(found: Watch, asked: bool = False) -> str:
    lines = ["# Miners' rewards that are held back", ""]
    lines += [f"{len(found.subnets)} subnets at block {found.block:,}, {when(found.moment)}." if not asked else
              f"At block {found.block:,}, {when(found.moment)}.", ""]  # fmt: skip
    if asked:
        lines += _table(list(found.subnets), "Since")
    else:
        for title, some in (
            ("More than before", [one for one in found.subnets if change(one) > 0]),
            ("Less than before", [one for one in found.subnets if change(one) < 0]),
        ):
            lines += [f"## {title}", "", *(_table(some, "The step") if some else ["Nowhere.", ""])]
        paying = [one for one in found.subnets if one.paid is not None]
        nothing = [one for one in paying if one.paid.miners == 0]
        free = sum(one.now == 0 and one not in nothing for one in paying)
        silent = len(found.subnets) - len(paying)
        lines += [f"On {free} of {len(found.subnets)} subnets the recorded share held back is 0 %. On {len(nothing)} the recorded miner share is 0 %."
                  + (f" {silent} {'pays' if silent == 1 else 'pay'} no rewards now." if silent else ""), ""]  # fmt: skip
    recuts = [
        f"- Subnet {one.netuid}, {_named(one)}: {said}" for one in found.subnets if (said := recut(one))
    ]
    if recuts:
        title = [] if asked else ["## Another split of all rewards in the last week", ""]
        lines += [*title, *recuts, "", CALL, ""]
    lines += [NOTE, "", *([found.origin, ""] if found.origin else [])]
    return "\n".join(lines)


NOTE = (
    "Held back, or burned as miners say: of the rewards that neither the validators nor the owner get, the part that no miner "
    "gets either. The owner's split of all rewards can burn or recycle a part at once, and the miners' part can go to neurons of "
    "the owner, where the chain burns or recycles it. What is burned is gone; what is recycled can be paid out again later. The "
    "chain does not say why: a design, a pause and a mistake look the same."
)


def changed(both: tuple[Shares, Shares]) -> str:
    return f"its owner's split of all rewards changed: {difference(*both)}. {CALL}"


def recut(one: Subnet) -> str:
    """What its owner made of the split of all rewards in the last week, if anything."""
    at, whole = one.turned and one.turned.split, one.recut
    said = []
    if at:
        said.append(
            f"at block {one.turned.block:,} its owner's split of all rewards changed: {difference(*at)}."
        )
    if whole and at != (whole.before, whole.after):
        last = f"between {when(whole.earliest)} and {when(whole.moment)}: {difference(whole.before, whole.after)}."
        said.append(
            f"Over the whole week, with the last change {last}"
            if at
            else f"in the last week its owner changed the split of all rewards, last {last}"
        )
    elif at and not whole:
        said.append("Since then it is again as it was a week ago.")
    return " ".join(said)


def change(one: Subnet) -> int:
    """1 where more is held back than before, -1 where it is less, else 0. The miners can get less all the same, see
    recut()."""
    return 0 if one.turned is None else 1 if one.day > (one.high or 0) else -1


def blinks(one: Subnet) -> bool:
    """The last block says something else than most of the last day."""
    return abs(one.now - one.day) >= _STEP


def _table(some: list[Subnet], last: str) -> list[str]:
    lines = [
        f"| Subnet | Name | Held back now | Two weeks, until a week ago | {last} | All its rewards now |",
        "|---:|---|---:|---:|---|---|",
    ]
    for one in some:
        if one.low is None:
            was, since = "too young to compare", ""
        else:
            was = (
                part(one.low)
                if part(one.low) == part(one.high)
                else f"between {part(one.low)} and {part(one.high)}"
            )
            since = "no change that lasts"
        if one.turned:
            since = f"block {one.turned.block:,}, {when(one.turned.moment)}"
        now = f"{part(one.now)}, most of the last day {part(one.day)}" if blinks(one) else part(one.now)
        lines.append(f"| {one.netuid} | {_named(one)} | {now} | {was} | {since} | {words(one.paid)} |")
    return [*lines, ""]


def _named(one: Subnet) -> str:
    return one.name.replace("[", "(").replace("]", ")") or "without a name"


def when(moment: int) -> str:
    return time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(moment))


FRESH = "ask the chain for all that this computer did not read before, and use no published copy; this can take half an hour"


def remembered(fresh: bool) -> Memory:
    memory = usual(fresh)
    if memory.copy is None:
        why = "" if fresh else "The published copy of earlier readings cannot be had. "
        print(f"{why}What was not read before is asked of the chain. Its public node answers about ninety such questions, and "
              "then four in a minute: the first time can take half an hour. What was read is kept.", file=sys.stderr)  # fmt: skip
    return memory


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog=f"{started_as()} watch",
        description="Which part of the miners' rewards each subnet holds back, where that changed, and since which block. "
        "Read from the chain alone; no key is needed.",
        epilog="Exit code: 1 if a subnet given with --netuid changed, in what it holds back or in its owner's split of all "
        "rewards, 3 if the chain cannot be read, else 0.",
    )
    parser.add_argument(
        "--netuid",
        type=int,
        action="append",
        metavar="N",
        help="only this subnet; can be given several times",
    )
    parser.add_argument("--network", default=HISTORY, metavar="NODE", help="a node that keeps the history")
    parser.add_argument("--fresh", action="store_true", help=FRESH)
    parser.add_argument("--json", action="store_true", help="emit JSON instead of Markdown")
    given = parser.parse_args(argv)
    if any(not 0 < one <= 0xFFFF for one in given.netuid or ()):
        parser.error("--netuid must be a number from 1 to 65535")
    found = read(node(given.network), given.netuid or (), remembered(given.fresh))
    print(
        json.dumps(asdict(found), indent=2) if given.json else to_markdown(found, bool(given.netuid)), end=""
    )
    return int(bool(given.netuid) and any(one.turned or one.recut for one in found.subnets))
