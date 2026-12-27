"""subnet-auditor watch [--netuid N ...]: which part of the miners' rewards is held back on each subnet, and since when.

A subnet can send rewards to neurons of its own owner. The chain then destroys or recycles them and notes the part
that no miner got (MinerBurned). This is read for all subnets at once, every twelve hours of the last four weeks.
Nothing here says why: a design, a pause before the launch and a mistake look the same on the chain.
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

from auditor.chain import AT_ONCE, Ask, ChainError, _identity, _values, node, storage_key
from auditor.invocation import started_as
from auditor.update.memory import Memory, usual
from auditor.update.receipt import HISTORY, TIME_KEY, withheld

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
    held: tuple[dict[str, float | None], ...]  # with the netuid as text, as JSON keeps it
    short: bool  # the chain began to keep this note later than the time that was asked for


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
    keys = {netuid: storage_key("MinerBurned", netuid) for netuid in known}
    rows: dict[str, list] = {}

    def sample(one: tuple[int, str]) -> None:
        block, at = one
        wanted = {netuid: key for netuid, key in keys.items() if known[netuid][0] <= block}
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
    moments, held = zip(*(rows[at] for at in hashes))
    return Past(known, blocks, hashes, moments, held, bool(begins))


def _row(ask: Ask, keys: dict[int, str], at: str) -> list:
    """As the memory keeps it: the second of a block, and what was held back there."""
    found = _values(ask, [TIME_KEY, *keys.values()], at)
    return [_second(found[TIME_KEY]), {str(netuid): withheld(found[key]) for netuid, key in keys.items()}]


def held(past: Past, netuid: int) -> list[float | None]:
    born = past.known[netuid][0]
    return [held.get(str(netuid)) if block >= born else None for block, held in zip(past.blocks, past.held)]


def between(past: Past, netuid: int, at: int) -> str:
    return f"{netuid} {past.hashes[at - 1]} {past.hashes[at]}"


def turned(ask: Ask, past: Past, netuid: int, at: int, memory: Memory) -> list:
    """The block of the step between a sample and the one before it, its second, and the parts before it and at it."""
    if known := memory.turn(between(past, netuid, at)):
        return known
    shares = held(past, netuid)
    ends = past.blocks[at - 1], past.blocks[at], shares[at - 1], shares[at]
    turn = _turn(ask, netuid, *ends, memory.beat(netuid))
    found = memory.turns[between(past, netuid, at)] = [turn.block, turn.moment, turn.before, turn.after]
    return found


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
    return _row(ask, {int(netuid): storage_key("MinerBurned", int(netuid)) for netuid in told[1]}, at)


def _turn_again(ask: Ask, at: str, told: list) -> list:
    netuid = int(at.split()[0])
    keys = {netuid: storage_key("MinerBurned", netuid)}
    (_, before), (second, after) = (_row(ask, keys, one) for one in _hashes(ask, [told[0] - 1, told[0]]))
    return [told[0], second, before[str(netuid)] or 0.0, after[str(netuid)] or 0.0]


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
        turn = Turn(*turned(ask, past, netuid, len(shares) - 1 - back, memory))
    return Subnet(netuid, *past.known[netuid][1:], day[0], now, low, high, turn, tuple(reversed(shares)))


def _turn(
    ask: Ask, netuid: int, before: int, after: int, old: float, new: float, beat: int | None = None
) -> Turn:
    """The step between two samples, found by halving: first among the blocks where a payout is due, and among all of
    them only where that does not fit. ``beat``: one block of a payout of this subnet, if any is known."""
    key, hashes = storage_key("MinerBurned", netuid), _hashes(ask, range(before, after + 1))
    seen: dict[int, tuple[int, float]] = {}

    def share(block: int) -> float:
        if block not in seen:
            found = _values(ask, [TIME_KEY, key], hashes[block - before])
            seen[block] = _second(found[TIME_KEY]), withheld(found[key]) or 0.0
        return seen[block][1]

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
    shares = share(low), share(high)
    return Turn(high, seen[high][0], *shares)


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
        everything = sum(one.now < 0.005 for one in found.subnets)
        nothing = sum(one.now > 0.995 for one in found.subnets)
        lines += [f"On {everything} of {len(found.subnets)} subnets the miners get all of their rewards; on {nothing} they "
                  "get none.", ""]  # fmt: skip
    lines += [NOTE, "", *([found.origin, ""] if found.origin else [])]
    return "\n".join(lines)


NOTE = (
    "Held back, or burned as miners say, is the part of the miners' rewards that goes to neurons of the subnet's own owner: "
    "no miner gets it, and the chain destroys or recycles it. The chain does not say why: a design, a pause and a mistake look the same."
)


def change(one: Subnet) -> int:
    """1 where the miners get less than before, -1 where they get more, else 0."""
    return 0 if one.turned is None else 1 if one.day > (one.high or 0) else -1


def blinks(one: Subnet) -> bool:
    """The last block says something else than most of the last day."""
    return abs(one.now - one.day) >= _STEP


def _table(some: list[Subnet], last: str) -> list[str]:
    lines = [
        f"| Subnet | Name | Held back now | Two weeks, until a week ago | {last} |",
        "|---:|---|---:|---:|---|",
    ]
    for one in some:
        name = one.name.replace("[", "(").replace("]", ")")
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
        lines.append(f"| {one.netuid} | {name} | {now} | {was} | {since} |")
    return [*lines, ""]


def part(share: float) -> str:
    return f"{share * 100:.0f} %"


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
        epilog="Exit code: 1 if a subnet given with --netuid changed, 3 if the chain cannot be read, else 0.",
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
    return int(bool(given.netuid) and any(one.turned for one in found.subnets))
