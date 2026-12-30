"""The third witness: what the chain shows once the update was out.

First the part of the miners' rewards that no miner gets, see rewards.py. Then how the rest moved between neurons.

The way of an event study: the day after the update against the fourteen days before it. A subnet whose
split jumps every day jumps after an update too, and then the receipt says so. Read from a node that keeps the
chain's history; nothing is sent but questions.
"""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from statistics import median

from auditor.chain import (
    AT_ONCE,
    BLOCK_SECONDS,
    STANDARD,
    Ask,
    ChainError,
    Split,
    _compact,
    _returned_values,
    _values,
    split,
    storage_key,
    twox,
    withheld,
)
from auditor.update.rewards import CALL, Shares, difference, held_back, part as _part, shared, whose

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
    split: tuple[Shares, Shares] | None = (
        None  # of all rewards, where the owner changed it in the day after the update
    )
    # which rewards, see rewards.whose(): the split itself can have burned some on one of these days
    of: str = whose(STANDARD)
    born: int = 0  # block where the current subnet was registered
    incentive_samples: tuple[str, ...] = ()  # at the commit and on each day after
    # Keep complete numeric series backwards compatible. For gaps retain the day offsets explicitly.
    partial_withheld: tuple[tuple[int, float | None], ...] = ()


def read(ask: Ask, netuid: int, moment: int) -> Receipt:
    if not 0 <= netuid <= 0xFFFF:
        raise ChainError("netuid must be a number from 0 to 65535")
    try:
        head = int(ask("chain_getHeader", [ask("chain_getFinalizedHead", [])])["number"], 16)
        block = _block(ask, head, moment)
        key = storage_key("NetworkRegisteredAt", netuid)
        born = int.from_bytes(_values(ask, [key], _hash(ask, head))[key] or b"", "little")
        days = min(_AFTER, (head - block) // _DAY)
        if born > block:
            return Receipt(netuid, moment, block, days, None, (), (), (), (), born=born)
        back = min(_BEFORE, (block - max(born, 1)) // _DAY)
        with ThreadPoolExecutor(AT_ONCE) as pool:
            read_ = pool.map(lambda day: _day(ask, netuid, block + day * _DAY), range(-back, days + 1))
            splits, parts, divided_, states = zip(*read_)
    except (KeyError, TypeError, ValueError, IndexError, AttributeError):
        raise ChainError("the node gave no answer that can be read") from None
    except ChainError as error:
        if "discarded" in str(error):
            raise ChainError(
                "this node does not keep the history of the chain: leave out --network"
            ) from None
        raise
    before, after = splits[: back + 1], splits[back + 1 :]
    usual = tuple(_moved(a, b) for a, b in zip(before, before[1:]) if a and b)
    known = bool(after and before[-1] and after[0])
    first, last = (after[0], after[-1]) if after else ({}, {})
    neurons = sorted(before[-1].keys() | first.keys() | last.keys())
    shares = [(uid, before[-1].get(uid, 0.0), first.get(uid, 0.0), last.get(uid, 0.0)) for uid in neurons]
    top = sorted(shares, key=lambda one: (-abs(one[2] - one[1]), -max(one[1:]), one[0]))[:_SHOWN]
    moved = _moved(before[-1], first) if known else None
    shown = tuple(sorted(top)) if after else ()
    kept, now = parts[: back + 1], parts[back + 1 :]
    partial = ()
    if None in parts:
        partial = tuple(enumerate(parts, -back))
        kept, now = (), ()
    both = divided_[back], divided_[back + 1] if after else None
    changed = tuple(map(shared, both)) if None not in both and both[0] != both[1] else None
    of = whose(next((one for one in divided_ if one and one.burned + one.recycled), STANDARD))
    return Receipt(netuid, moment, block, days, moved, usual, shown, kept, now, changed, of, born,
                   states[back:], partial)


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


def _day(ask: Ask, netuid: int, block: int) -> tuple[dict[int, float], float | None, Split | None, str]:
    """neuron -> its part of the miners' rewards at that block, the part that is held back, and the split of all."""
    keys = [storage_key(name, netuid) for name in ("Incentive", "MinerBurned", "SubnetEmissionWeights")]
    found = _returned_values(ask, keys, _hash(ask, block))
    earned, noted, set_ = (found.get(key) for key in keys)
    whole = split(set_)
    # A missing row for either component makes the total unknown. A returned null has chain semantics.
    held = held_back(withheld(noted), whole) if keys[1] in found and keys[2] in found else None
    vector = incentives(earned)
    state = "positive" if vector else ("zero" if earned and _compact(earned, 0)[0] else "missing")
    return vector, held, whole, state


def incentives(data: bytes | None) -> dict[int, float]:
    """neuron -> its part of what goes to miners; those that get nothing are left out."""
    if not data:
        return {}
    size, at = _compact(data, 0)
    if len(data) != at + 2 * size:
        raise ValueError("another shape")
    numbers = [int.from_bytes(data[at + 2 * n : at + 2 * n + 2], "little") for n in range(size)]
    total = sum(numbers)
    return {uid: number / total for uid, number in enumerate(numbers) if number}


def _moved(a: dict[int, float], b: dict[int, float]) -> float:
    return round(sum(abs(a.get(uid, 0.0) - b.get(uid, 0.0)) for uid in a.keys() | b.keys()) / 2, 4)


def unavailable(netuid: int) -> str:
    return f"**Chain verification unavailable for subnet {netuid}. Only the code comparison follows.**\n"


def to_markdown(found: Receipt) -> str:
    when = time.strftime("%Y-%m-%d %H:%M", time.gmtime(found.moment))
    lines = [f"## Receipt: the rewards of subnet {found.netuid} once it was out", ""]
    lines += [f"Committed {when} UTC, after block {found.block:,}.", ""]
    if not found.days and found.born <= found.block:
        return "\n".join([*lines, "The update is less than a day old: ask again tomorrow.", ""])
    if found.born > found.block:
        text = f"Subnet {found.netuid} was registered later, at block {found.born:,}: there are no rewards to compare with."
        return "\n".join([*lines, text, ""])
    lines += _withheld(found)
    if found.split:
        lines += [f"In that day the owner changed the split of all rewards: {difference(*found.split)}. {CALL}", ""]
    lines += ["UID shares refer to the default mechanism only.", ""]
    caution = ("A change in rewards does not prove the update caused it. "
               "The chain does not show who installed the update or when.")
    if found.moved is None:
        states = found.incentive_samples[:2]
        for when, state in zip(("At the commit", "A day later"), states):
            if state == "missing":
                lines.append(f"{when} the incentive vector was unavailable.")
            elif state == "zero":
                lines.append(f"{when} all entries in the incentive vector were zero.")
        lines += ["The UID shares cannot be compared for these two readings.", "", caution, ""]
        return "\n".join(lines)
    lines += [f"In the day after it, {_part(found.moved)} of the miners' rewards went to other neurons than before. "
              + _compared(found), ""]  # fmt: skip
    last = f" | after {found.days} days" if found.days > 1 else ""
    lines += [f"| Neuron | before | a day later{last} |", "|---|---:|---:|" + ("---:|" if last else "")]
    last_state = found.incentive_samples[-1] if found.incentive_samples else "positive"
    for uid, *parts in found.shares:
        shown = [_part(value) if 0 < value < 0.01 or 0.99 < value < 1 else f"{value * 100:.1f} %"
                 for value in (parts if last else parts[:2])]
        if last and last_state != "positive":
            shown[-1] = "unavailable" if last_state == "missing" else "all entries zero"
        lines.append(f"| {uid} | {' | '.join(shown)} |")
    lines += ["", caution, ""]
    return "\n".join(lines)


@dataclass(frozen=True)
class Window:
    expected: int
    observed: int
    low: float | None
    median: float | None
    high: float | None
    at_commit: float | None
    # Day offset, share held back, change from day zero in percentage points.
    following: tuple[tuple[int, float | None, float | None], ...]
    missing_before: tuple[int, ...]


def window(found: Receipt) -> Window:
    # The legacy series includes day zero in withheld_before. Keep that wire format
    # but never use the commit reading to estimate the historical range.
    samples = dict(found.partial_withheld) if found.partial_withheld else dict(
        enumerate(found.withheld_before + found.withheld_after, 1 - len(found.withheld_before))
    )
    prior = [v for day, v in samples.items() if day < 0 and v is not None]
    missing = tuple(day for day, v in samples.items() if day < 0 and v is None)
    at = samples.get(0)
    following = tuple(
        (day, v, None if at is None or v is None else round((v - at) * 100, 10))
        for day, v in samples.items() if day > 0
    )
    return Window(len(prior) + len(missing), len(prior), min(prior, default=None),
                  median(prior) if prior else None, max(prior, default=None), at, following, missing)


def to_dict(found: Receipt) -> dict:
    return {**asdict(found), "withheld_window": asdict(window(found))}


def _reading(value: float | None) -> str:
    if value is None:
        return "unavailable"
    if 0.01 <= value <= 0.99:
        return f"{value * 100:.2f}".rstrip("0").rstrip(".") + " %"
    return _part(value)


def _points(value: float | None) -> str:
    if value is None:
        return "—"
    if value == 0:
        return "0"
    if abs(value) < 0.01:
        return "increase under 0.01" if value > 0 else "decrease under 0.01"
    return f"{value:+.2f}".rstrip("0").rstrip(".")


def _withheld(found: Receipt) -> list[str]:
    w = window(found)
    if not w.observed and w.at_commit is None and all(v is None for _, v, _ in w.following):
        return ["The chain has no note of what was held back on each of these days.", ""]
    after = next((v for day, v, _ in w.following if day == 1), None)
    text = (f"A day later {_reading(after)} {found.of} were held back." if after is not None
            else "A day later the share held back was unavailable.")
    if w.observed:
        low, high = _reading(w.low), _reading(w.high)
        was = low if low == high else (
            f"between {low} and {high}, on half of them "
            + (f"or more {high}" if w.median == w.high else f"{_reading(w.median)} or less")
        )
        if w.missing_before:
            text += f" On {w.observed} of {w.expected} readings before the commit it was {was}."
        else:
            days = f"{w.expected} days" if w.expected > 1 else "day"
            text += f" On the {days} before it was {was}."
        if after is not None and (after > w.high + 0.1 or after < w.low - 0.1):
            text = f"**{text}**"
    elif w.expected:
        text += " No readings were available before the commit."
    elif w.at_commit is not None:
        text += f" When it was committed it was {_reading(w.at_commit)}; the subnet was not a day old."
    lines = [text, ""]
    if w.missing_before:
        lines += ["Missing days before the commit: " + ", ".join(map(str, w.missing_before)) + ".", ""]
    lines += ["| Sample | Share held back | Change from commit (percentage points) |", "|---|---:|---:|",
              f"| Commit | {_reading(w.at_commit)} | — |"]
    for day, value, delta in w.following:
        share = _reading(value)
        lines.append(f"| Day +{day} | {share} | {_points(delta)} |")
    lines += ["", f"Samples are {_DAY:,} blocks apart (about one day).", "",
              "Held back means that no miner gets it: the owner's split of all rewards burns or recycles it, or it goes "
              "to neurons of the subnet's owner, and there the chain burns or recycles it.", ""]
    return lines


def _compared(found: Receipt) -> str:
    if not found.usual:
        return "There are no days before to compare it with."
    days = len(found.usual)
    often = sum(one >= found.moved for one in found.usual)
    usual = f" (median change {_part(median(found.usual))})."
    if not often:
        return f"On none of the {days} days before was it as much{usual}"
    return f"On {often} of the {days} days before it was as much or more{usual}"
