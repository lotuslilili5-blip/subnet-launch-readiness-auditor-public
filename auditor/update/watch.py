"""subnet-auditor watch [--netuid N ...]: which part of the miners' rewards is held back on each subnet, and since when.

A subnet can send rewards to neurons of its own owner. The chain then destroys or recycles them and notes the part
that no miner got (MinerBurned). This is read for all subnets at once, every six hours of the last four weeks.
Nothing here says why: a design, a pause before the launch and a mistake look the same on the chain.
"""

from __future__ import annotations

import argparse
import json
import time
from collections.abc import Iterable, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from statistics import median

from auditor.chain import AT_ONCE, Ask, ChainError, _identity, _values, node, storage_key
from auditor.invocation import started_as
from auditor.update.receipt import HISTORY, TIME_KEY, withheld

EVERY = 1800  # blocks, six hours
SAMPLES = 113  # four weeks
_DAY = 4  # samples
_WEEK = 7 * _DAY
_STEP = 0.1  # of the rewards; less than that is no news
_AT_ONCE = 200  # keys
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
    every: int
    subnets: tuple[Subnet, ...]


def read(ask: Ask, only: Iterable[int] = ()) -> Watch:
    with readable():
        return of(ask, *sampled(ask, sorted(set(only)), SAMPLES))


@contextmanager
def readable() -> Iterator[None]:
    """Whatever a node says that cannot be read becomes one error."""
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


Sample = tuple[int, dict[int, "float | None"]]  # when, and netuid -> the part held back


def sampled(
    ask: Ask, only: list[int], count: int
) -> tuple[int, dict[int, tuple[int, str, str]], list[Sample]]:
    """The newest final block, what is known of each subnet, and the samples up to there, the newest first."""
    head = int(ask("chain_getHeader", [ask("chain_getFinalizedHead", [])])["number"], 16)
    blocks = [head - back * EVERY for back in range(count) if head > back * EVERY]
    hashes = _hashes(ask, blocks)
    known = _subnets(ask, only, hashes[0])
    keys = {netuid: storage_key("MinerBurned", netuid) for netuid in known}

    def sample(block: int, at: str) -> tuple[int, dict[int, float | None]]:
        found = _values(ask, [TIME_KEY, *keys.values()], at)
        kept = {netuid: withheld(found[key]) for netuid, key in keys.items() if known[netuid][0] <= block}
        return _second(found[TIME_KEY]), kept

    with ThreadPoolExecutor(AT_ONCE) as pool:
        return head, known, list(pool.map(sample, blocks, hashes))


def of(ask: Ask, head: int, known: dict[int, tuple[int, str, str]], samples: list[Sample]) -> Watch:
    samples = samples[:SAMPLES]
    with ThreadPoolExecutor(AT_ONCE) as pool:
        subnets = pool.map(lambda one: _subnet(ask, head, one, known[one], samples), known)
        return Watch(head, samples[0][0], EVERY, tuple(one for one in subnets if one is not None))


def _subnets(ask: Ask, only: list[int], at: str) -> dict[int, tuple[int, str, str]]:
    """netuid -> the block of its registration, its name and its repository."""
    found: dict[int, tuple[int, str, str]] = {}
    for first in range(0, len(only) or 1 << 16, _AT_ONCE):
        some = only[first : first + _AT_ONCE] or range(max(1, first), first + _AT_ONCE)
        there = _values(ask, [storage_key("NetworksAdded", one) for one in some], at)
        some = [one for one in some if (there[storage_key("NetworksAdded", one)] or b"\0") != b"\0"]
        if not some and not only:
            break  # numbers are given in order
        names = {one: storage_key("SubnetIdentitiesV3", one, "blake2") for one in some}
        born = {one: storage_key("NetworkRegisteredAt", one) for one in some}
        told = _values(ask, [*names.values(), *born.values()], at)
        for one in some:
            found[one] = int.from_bytes(told[born[one]] or b"", "little"), *_identity(told[names[one]])
    if missing := [one for one in only if one not in found]:
        raise ChainError(f"there is no subnet {missing[0]} on this network")
    return found


def _subnet(
    ask: Ask, head: int, netuid: int, known: tuple[int, str, str], samples: list[Sample]
) -> Subnet | None:
    shares = [kept.get(netuid) for _, kept in samples]
    day = [one for one in shares[:_DAY] if one is not None]
    if not day:
        return None
    now = median(day)  # one reading alone can be a blink
    past = [one for one in shares[_WEEK : 3 * _WEEK] if one is not None]
    low, high = (min(past), max(past)) if len(past) >= _WEEK else (None, None)
    turned = None
    if low is not None and high is not None and not low - _STEP < now < high + _STEP:
        up = 1 if now > high else -1
        week = shares[: _WEEK + 1]
        steps = [
            (up * (new - old), back)
            for back, (new, old) in enumerate(zip(week, week[1:]))
            if None not in (new, old)
        ]
        _, back = max(steps)
        turned = _turn(
            ask, netuid, head - (back + 1) * EVERY, head - back * EVERY, shares[back + 1], shares[back]
        )
    return Subnet(netuid, *known[1:], day[0], now, low, high, turned, tuple(reversed(shares)))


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
    lines += [NOTE, ""]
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
    parser.add_argument("--json", action="store_true", help="emit JSON instead of Markdown")
    given = parser.parse_args(argv)
    if any(not 0 < one <= 0xFFFF for one in given.netuid or ()):
        parser.error("--netuid must be a number from 1 to 65535")
    found = read(node(given.network), given.netuid or ())
    print(
        json.dumps(asdict(found), indent=2) if given.json else to_markdown(found, bool(given.netuid)), end=""
    )
    return int(bool(given.netuid) and any(one.turned for one in found.subnets))
