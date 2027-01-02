"""Is "earned back what the place had cost" right? Said again from the chain's own record of every payout.

    python3 tools/check_payback.py [--most COUNT] [--report REPORT.json] NETUID...

`join` reads one block of every 12 hours. What came in between is taken as the middle of two readings, and the price of a
place is worked out from the one at the reading before, by the chain's rule. Here nothing is sampled: for each payout of
the last 30 days the chain has written down in its events what each miner got, and the counter of what was burned for
places is read right before and right after each place was taken. Then the newcomers are judged once more.

A subnet has 600 payouts in 30 days, and the public node that keeps the past answers only so many questions a minute:
about ten minutes for each subnet. Of a subnet with more than COUNT newcomers (250) so many are drawn, always the same
ones. It needs no key and no bittensor. Exit 1: for more than one of twenty the two differ, or nothing was compared.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from statistics import median

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from auditor.accounts import key_of, list_in, number_in, u16  # noqa: E402
from auditor.chain import RAO, Ask, ChainError, _several, node, storage_key  # noqa: E402
from auditor.join import SEASONED  # noqa: E402
from auditor.newcomers import DAYS, EVERY, Newcomer, grid, others, pursue, terms  # noqa: E402
from auditor.rulebook import _hashes  # noqa: E402
from auditor.scores import HISTORY, _until  # noqa: E402
from auditor.why import _APART, EVENTS, record  # noqa: E402

ENOUGH = 0.95  # of the newcomers must be judged alike
SUMS = (
    "newcomers",
    "same",
    "back_by_samples",
    "back_by_the_record",
    "back_by_samples_only",
    "back_by_the_record_only",
    "not_seen_paid",
    "not_seen_paid_but_back",
    "not_seen_paid_but_less",
    "not_seen_paid_but_less_above_a_hundredth",
    "prices",
    "prices_right",
)

Paid = Mapping[
    int, tuple[float, Sequence[int]]
]  # block -> TAO for an alpha, and the rao of alpha that each place got


@dataclass(frozen=True)
class Judged:
    uid: int
    entered: int
    by_samples: bool
    by_record: bool
    got: int  # rao of TAO, by the record
    price: int  # exactly, in rao
    said: int | None  # the price by samples
    block: int | None  # with this payout it had the price back
    seen: bool  # paid at a sample


@dataclass(frozen=True)
class Compared:
    last: int
    payouts: int
    of: int  # so many newcomers have had ten days
    each: list[Judged]


def payouts(ask: Ask, netuid: int, first: int, last: int) -> dict[int, tuple[float, list[int]]]:
    """Every payout after the block ``first`` and up to ``last``."""
    step, tempo = storage_key("LastMechansimStepBlock", netuid), storage_key("Tempo", netuid)
    count = storage_key("MechanismCountCurrent", netuid, "twox64")
    tao, alpha = storage_key("SubnetTAO", netuid), storage_key("SubnetAlphaIn", netuid)
    at = [*range(last, first, -EVERY), first]
    hashes = _hashes(ask, at)
    there = _several(ask, [([step, tempo, count], hashes[block]) for block in at])
    shortest = max(1, min(number_in(one[tempo], 2, 360) for one in there))
    indexes = [
        netuid + number * _APART
        for number in range(max(max(1, number_in(one[count], 1, 1)) for one in there))
    ]
    shares = [key_of("Incentive", u16(index)) for index in indexes]
    sold = storage_key("RegistrationsThisBlock", netuid)
    keys = [step, tao, alpha, sold, EVENTS, *shares]
    found: dict[int, tuple[float, list[int]]] = {}
    wanted = list(range(number_in(there[0][step], 8), first, -shortest))
    asked: set[int] = set()
    while wanted:  # a second time only for those that came at another moment than expected
        hashes, missed = _hashes(ask, wanted), set()
        asked |= set(wanted)
        for start in range(0, len(wanted), 100):
            some = wanted[start : start + 100]
            for block, one in zip(
                some, _several(ask, [(keys, hashes[block]) for block in some]), strict=True
            ):
                was = number_in(one[step], 8)
                if was != block:
                    missed.add(was)
                    continue
                got = []
                for index, key in zip(indexes, shares, strict=True):
                    if one[key] is None and index != netuid:
                        continue  # a mechanism that the subnet did not have yet
                    told = record(
                        one[EVENTS] or b"",
                        index,
                        [share for (share,) in list_in(one[key], "H")],
                        number_in(one[sold], 2),
                    )
                    if told is None:
                        raise ChainError(
                            f"no clear record of the payout of subnet {netuid} in block {block:,}"
                        )
                    got.append(told)
                price = number_in(one[tao], 8) / max(1, number_in(one[alpha], 8))
                found[block] = price, [sum(pays) for pays in zip(*got, strict=True)]
        known = sorted(found)
        missed |= {
            after - 1
            for before, after in zip([first, *known], known, strict=False)
            if after - before > shortest
        }
        wanted = sorted(block for block in missed - asked if block > first)
    return dict(sorted(found.items()))


def prices(ask: Ask, netuid: int, blocks: Iterable[int]) -> dict[int, int]:
    """What a place cost that was taken in this block, in rao, with the part that is locked and not burned."""
    blocks = sorted(set(blocks))
    burned, sold = (
        storage_key(name, netuid) for name in ("RAORecycledForRegistration", "RegistrationsThisBlock")
    )
    locked = storage_key("CollateralLockShare", netuid)
    found = {}
    for start in range(0, len(blocks), 100):
        some = blocks[start : start + 100]
        hashes = _hashes(ask, [block - back for block in some for back in (0, 1)])
        told = _several(
            ask, [([burned, sold, locked], hashes[block - back]) for block in some for back in (1, 0)]
        )
        for block, before, after in zip(some, told[::2], told[1::2], strict=True):
            count, part = number_in(after[sold], 2), number_in(after[locked], 2) / 65535
            rise = number_in(after[burned], 8) - number_in(before[burned], 8)
            if count and rise >= 0 and part < 1:
                found[block] = round(rise / (1 - part) / count)
    return found


def settled(
    ask: Ask,
    netuid: int,
    some: Sequence[Newcomer],
    every: Sequence[Newcomer],
    paid: Paid,
    price: Mapping[int, int],
    last: int,
) -> list[Judged]:
    """What ``judge`` says, after a look at who had the place wherever it depends on payouts after the last sample of
    somebody who was replaced: another one can have come and gone again before the next sample. Who did not have the
    price back is looked at only if no sample shows a pay: then these payouts can be all that it got."""
    found = judge(some, every, paid, price, last)
    seen = {(one.uid, one.entered): one.last for one in some if one.gone}
    asked: dict[tuple[int, int], list[int]] = {}  # the payouts in question
    for one in found:
        here = one.uid, one.entered
        if here not in seen or (one.block is None and one.seen) or (one.block or last) <= seen[here]:
            continue
        end = min(
            (next.entered for next in every if next.seat == one.uid and next.entered > one.entered),
            default=last,
        )
        blocks = [block for block in paid if seen[here] < block <= end]
        if one.block or any(one.uid < len(paid[block][1]) and paid[block][1][one.uid] for block in blocks):
            asked[here] = blocks
    # a payout is made at the beginning of a block: who had the place at the end of the one before?
    hashes = _hashes(ask, sorted({block - 1 for blocks in asked.values() for block in blocks}))
    keys = {here: key_of("BlockAtRegistration", u16(netuid), u16(here[0])) for here in asked}
    had = [(here, block) for here, blocks in asked.items() for block in blocks]
    told = _several(ask, [([keys[here]], hashes[block - 1]) for here, block in had])
    until = {here: seen[here] for here in asked}
    left = set()
    for (here, block), answer in zip(had, told, strict=True):
        if number_in(answer[keys[here]], 8) != here[1]:
            left.add(here)
        elif here not in left:
            until[here] = block
    return judge(some, every, paid, price, last, until) if until else found


def judge(
    some: Iterable[Newcomer],
    every: Sequence[Newcomer],
    paid: Paid,
    price: Mapping[int, int],
    last: int,
    until: Mapping[tuple[int, int], int] | None = None,
) -> list[Judged]:
    """``some`` of the newcomers ``every``. Left out: who was moved to another place, and whose price is not known.

    ``until``: the last payout of some of them, where it is known better than from who was seen next at the place.
    """
    result = []
    for one in some:
        if one.seat != one.uid or one.entered not in price:
            continue
        # a payout is made at the beginning of a block: in the block of its end it still gets one
        end = min(
            (next.entered for next in every if next.seat == one.seat and next.entered > one.entered),
            default=last,
        )
        end = (until or {}).get((one.uid, one.entered), end)
        got, back = 0.0, None
        for block, (alpha, pays) in paid.items():
            if one.entered < block <= min(end, last) and one.uid < len(pays):
                got += pays[one.uid] * alpha
                if back is None and got and got >= price[one.entered]:
                    back = block
        result.append(
            Judged(
                one.uid,
                one.entered,
                one.back is not None,
                back is not None,
                round(got),
                price[one.entered],
                one.cost,
                back,
                one.got > 0,
            )
        )
    return result


def compared(ask: Ask, netuid: int, most: int) -> Compared:
    newest, head = _until(ask, None)
    blocks = grid(newest, DAYS)
    here = terms(ask, [netuid], head)[netuid]
    every = pursue(ask, [netuid], blocks)[netuid]
    last = blocks[-1]
    had = [
        one for one in others(every, here) if last - one.entered >= SEASONED and (one.paid or not one.voter)
    ]
    some = (
        had
        if len(had) <= most
        else random.Random(netuid).sample(sorted(had, key=lambda one: (one.entered, one.uid)), most)
    )
    paid = payouts(ask, netuid, blocks[0], last)
    price = prices(ask, netuid, {one.entered for one in some})
    return Compared(last, len(paid), len(had), settled(ask, netuid, some, every, paid, price, last))


def main(arguments: list[str]) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").partition("\n")[0])
    parser.add_argument("--most", type=int, default=250, metavar="COUNT")
    parser.add_argument("--report", metavar="REPORT.json")
    parser.add_argument("netuid", nargs="+", type=int)
    given = parser.parse_args(arguments)
    ask, rows = node(HISTORY), []
    for netuid in given.netuid:
        found = compared(ask, netuid, given.most)
        each = found.each
        known = [(one.price, one.said) for one in each if one.said is not None]
        unseen = [one for one in each if not one.seen]
        less = [one for one in unseen if one.got and not one.by_record]
        row = {
            "netuid": netuid,
            "up_to_block": found.last,
            "payouts": found.payouts,
            "of": found.of,
            "newcomers": len(each),
            "same": sum(one.by_samples == one.by_record for one in each),
            "back_by_samples": sum(one.by_samples for one in each),
            "back_by_the_record": sum(one.by_record for one in each),
            "back_by_samples_only": sum(one.by_samples and not one.by_record for one in each),
            "back_by_the_record_only": sum(one.by_record and not one.by_samples for one in each),
            "not_seen_paid": len(unseen),
            "not_seen_paid_but_back": sum(one.by_record for one in unseen),
            "not_seen_paid_but_less": len(less),
            "not_seen_paid_but_less_above_a_hundredth": sum(one.got > one.price / 100 for one in less),
            "middle_price_tao": median(one.price for one in each) / RAO if each else None,
            "prices": len(known),
            "prices_right": sum(abs(said - price) <= 0.01 * price for price, said in known),
        }
        rows.append(row)
        print(
            f"subnet {netuid}: {row['same']:,} of {row['newcomers']:,} newcomers the same, by {row['payouts']:,} payouts; "
            f"earned back: {row['back_by_samples']:,} by samples, {row['back_by_the_record']:,} by the record; "
            f"the price right for {row['prices_right']:,} of {row['prices']:,}; not seen paid: {len(unseen):,}, of them by the "
            f"record {row['not_seen_paid_but_back']:,} back and {len(less):,} with less",
            flush=True,
        )
        total = {key: sum(one[key] for one in rows) for key in SUMS}
        if given.report:  # after each subnet: what is read is not lost if the node goes away
            report = {
                "schema": "slra-payback-check/1",
                "network": "finney",
                "days": DAYS,
                **total,
                "subnets": rows,
            }
            Path(given.report).write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"{total['same']:,} of {total['newcomers']:,} newcomers are judged alike")
    return 0 if total["newcomers"] and total["same"] >= ENOUGH * total["newcomers"] else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main(sys.argv[1:]))
    except ChainError as error:
        print(error, file=sys.stderr)
        raise SystemExit(3) from None
