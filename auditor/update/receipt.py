"""The third witness: what the chain shows once the update was out.

First the part of the miners' rewards that no miner gets. A subnet can send rewards to neurons of its own owner; the
chain then destroys or recycles them and notes the part (MinerBurned). Then how the rest moved between neurons.

The way of an event study: the day after the update against the fourteen days before it. A subnet whose
split jumps every day jumps after an update too, and then the receipt says so. Read from a node that keeps the
chain's history; nothing is sent but questions.
"""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from statistics import median

from auditor.chain import AT_ONCE, BLOCK_SECONDS, Ask, ChainError, _compact, _values, storage_key, twox

HISTORY = "https://archive.chain.opentensor.ai"  # the public node that keeps every block's state
TIME_KEY = "0x" + (twox(b"Timestamp", 2) + twox(b"Now", 2)).hex()
_DAY = 86400 // BLOCK_SECONDS
_BEFORE, _AFTER = 14, 3  # days
_SHOWN = 8


@dataclass(frozen=True)
class Receipt:
    netuid: int
    moment: int  # when the update was committed
    block: int  # the last one before it
    days: int  # that have passed since, at most three
    moved: float | None  # the part of the rewards that went to other neurons a day later
    usual: tuple[float, ...]  # the same for each day before
    shares: tuple[tuple[int, float, float, float], ...]  # (neuron, before, a day later, after the last day)
    withheld_before: tuple[
        float, ...
    ]  # the part that no miner got: each day before, the last one is the update's
    withheld_after: tuple[float, ...]  # and each day after


def read(ask: Ask, netuid: int, moment: int) -> Receipt:
    try:
        head = int(ask("chain_getHeader", [ask("chain_getFinalizedHead", [])])["number"], 16)
        block = _block(ask, head, moment)
        days = min(_AFTER, (head - block) // _DAY)
        with ThreadPoolExecutor(AT_ONCE) as pool:
            read_ = pool.map(lambda day: _day(ask, netuid, block + day * _DAY), range(-_BEFORE, days + 1))
            splits, parts = zip(*read_)
    except (KeyError, TypeError, ValueError, IndexError, AttributeError):
        raise ChainError("the node gave no answer that can be read") from None
    except ChainError as error:
        if "discarded" in str(error):
            raise ChainError(
                "this node does not keep the history of the chain: leave out --network"
            ) from None
        raise
    before, after = splits[: _BEFORE + 1], splits[_BEFORE + 1 :]
    usual = tuple(_moved(a, b) for a, b in zip(before, before[1:]) if a and b)
    known = bool(after and before[-1] and after[0])
    first, last = (after[0], after[-1]) if after else ({}, {})
    neurons = sorted(before[-1].keys() | first.keys() | last.keys())
    shares = [(uid, before[-1].get(uid, 0.0), first.get(uid, 0.0), last.get(uid, 0.0)) for uid in neurons]
    top = sorted(shares, key=lambda one: (-abs(one[2] - one[1]), -max(one[1:]), one[0]))[:_SHOWN]
    moved = _moved(before[-1], first) if known else None
    shown = tuple(sorted(top)) if after else ()
    kept, now = parts[: _BEFORE + 1], parts[_BEFORE + 1 :]
    if None in (*kept, *now):
        kept, now = (), ()
    return Receipt(netuid, moment, block, days, moved, usual, shown, kept, now)


def _hash(ask: Ask, block: int) -> str:
    return str(ask("chain_getBlockHash", [block]))


def _block(ask: Ask, head: int, moment: int) -> int:
    """The last block before that second. Blocks do not come exactly on time, so the guess is corrected."""

    def second(block: int) -> int:
        value = _values(ask, [TIME_KEY], _hash(ask, block))[TIME_KEY]
        return int.from_bytes(value or b"", "little") // 1000

    block, now = head, second(head)
    if now < moment:
        return head
    for _ in range(8):
        off = (now - moment) // BLOCK_SECONDS
        if abs(off) <= 1:
            break
        block = min(head, block - off)
        if block < 1:
            raise ChainError("the update is older than the chain")
        now = second(block)
    return block - (now > moment)


def _day(ask: Ask, netuid: int, block: int) -> tuple[dict[int, float], float | None]:
    """neuron -> its part of the miners' rewards at that block, and the part of all that is withheld."""
    if block < 1:
        return {}, None
    split, kept = storage_key("Incentive", netuid), storage_key("MinerBurned", netuid)
    found = _values(ask, [split, kept], _hash(ask, block))
    return _split(found[split]), withheld(found[kept])


def _split(data: bytes | None) -> dict[int, float]:
    if not data:
        return {}
    size, at = _compact(data, 0)
    if len(data) != at + 2 * size:
        raise ValueError("another shape")
    numbers = [int.from_bytes(data[at + 2 * n : at + 2 * n + 2], "little") for n in range(size)]
    total = sum(numbers)
    return {uid: number / total for uid, number in enumerate(numbers) if number}


def withheld(data: bytes | None) -> float | None:
    """MinerBurned, a number with 32 bits behind the point."""
    if data is None:
        return None
    if len(data) != 16:
        raise ValueError("another shape")
    return min(1.0, round(int.from_bytes(data, "little") / 2**32, 4))


def _moved(a: dict[int, float], b: dict[int, float]) -> float:
    return round(sum(abs(a.get(uid, 0.0) - b.get(uid, 0.0)) for uid in a.keys() | b.keys()) / 2, 4)


def to_markdown(found: Receipt) -> str:
    when = time.strftime("%Y-%m-%d %H:%M", time.gmtime(found.moment))
    lines = [f"## Receipt: the rewards of subnet {found.netuid} once it was out", ""]
    lines += [f"Committed {when} UTC, after block {found.block:,}.", ""]
    if not found.days:
        return "\n".join([*lines, "The update is less than a day old: ask again tomorrow.", ""])
    if found.moved is None:
        return "\n".join([*lines, "The subnet paid no miner on the day of the update or after it.", ""])
    lines += _withheld(found)
    lines += [f"In the day after it, {_part(found.moved)} of the miners' rewards went to other neurons than before. "
              + _compared(found), ""]  # fmt: skip
    last = f" | after {found.days} days" if found.days > 1 else ""
    lines += [f"| Neuron | before | a day later{last} |", "|---|---:|---:|" + ("---:|" if last else "")]
    for uid, *parts in found.shares:
        shown = [f"{part * 100:.1f} %" for part in (parts if last else parts[:2])]
        lines.append(f"| {uid} | {' | '.join(shown)} |")
    lines += ["", "That the two came together does not prove that the update did it: who installed it when, and what "
              "else happened that day, is not on the chain.", ""]  # fmt: skip
    return "\n".join(lines)


def _withheld(found: Receipt) -> list[str]:
    if not found.withheld_after:
        return []
    before, after = found.withheld_before, found.withheld_after[0]
    low, high = min(before), max(before)
    was = (
        _part(low)
        if high - low < 0.01
        else (f"between {_part(low)} and {_part(high)}, on half of them {_part(median(before))} or less")
    )
    text = f"A day later {_part(after)} of the miners' rewards were held back. On the 14 days before it was {was}."
    if after > high + 0.1 or after < low - 0.1:
        text = f"**{text}**"
    return [text, "", "Held back means that no miner gets it: it goes to neurons of the subnet's owner, and there the chain "
            "destroys or recycles it.", ""]  # fmt: skip


def _part(share: float) -> str:
    return f"{share * 100:.0f} %"


def _compared(found: Receipt) -> str:
    if not found.usual:
        return "There are no days before to compare it with."
    days = len(found.usual)
    often = sum(one >= found.moved for one in found.usual)
    usual = f" (half of them moved less than {median(found.usual) * 100:.0f} %)."
    if not often:
        return f"On none of the {days} days before was it as much{usual}"
    return f"On {often} of the {days} days before it was as much or more{usual}"
