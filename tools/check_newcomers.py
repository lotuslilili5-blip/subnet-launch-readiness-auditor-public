"""Does the tool read rightly who took which place when, and who is paid? Asked again of the node, for every subnet.

    python3 tools/check_newcomers.py [--names] [REPORT.json]

`newcomers` reads from where the chain stores it: the block in which each place was taken, its account, whether it may
validate, and what it is paid as a miner. A node can be asked for its own list of a subnet's places, which its own program
puts together. Here the two are compared, place by place, on every subnet.

The pay itself is in no list: the tool works it out. But with each payout the chain writes down in its events what each
miner got. So for every subnet whose last payout the node still knows, that record is held against what the tool says.
When an update of the chain changes a place, a shape or the way it pays, this check fails.

It reads the main network, about a minute, and needs no key and no bittensor. Exit 1: on some subnet the two differ, or
there was nothing to compare.
"""

from __future__ import annotations

import json
import struct
import sys
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE)]

from check_rules import _compact  # noqa: E402

from auditor.accounts import key_of, list_in, number_in, u16  # noqa: E402
from auditor.chain import AT_ONCE, Ask, ChainError, _values, node, split, storage_key, twox  # noqa: E402
from auditor.newcomers import accounts, readings, wages  # noqa: E402
from auditor.rulebook import _all, _hashes  # noqa: E402
from auditor.scores import _APART, HISTORY, numbers  # noqa: E402
from auditor.update.watch import _sizes  # noqa: E402

API = "SubnetInfoRuntimeApi_get_selective_mechagraph"
# the places of these lists in the node's answer, counted from 0, and how each value in them is written
ASKED = {53: "account", 57: "flag", 60: "number", 61: "number", 62: "number", 66: "number"}
ACCOUNTS, PERMITS, PAY, EARNED, SHARES, ENTERED = ASKED
LAST = 76  # the last place that the answer has
EVENTS = "0x" + (twox(b"System", 2) + twox(b"Events", 2)).hex()
KEEPS = 210  # blocks: so far back the node surely answers, also when this check has run for some minutes


def their_lists(data: bytes) -> dict[int, list]:
    """Place in the answer -> the list there. What was not asked for is a single 0."""
    if data[:1] != b"\1":
        raise ChainError("the node has no list for a subnet that is there")
    _, at = _compact(data, 1)
    found: dict[int, list] = {}
    for place in range(1, LAST + 1):
        there, at = data[at], at + 1
        if bool(there) != (place in ASKED):
            raise ChainError("the node writes its list in a way that this check does not know")
        if not there:
            continue
        count, at = _compact(data, at)
        some: list = []
        for _ in range(count):
            if ASKED[place] == "account":
                some.append(data[at : at + 32])
                at += 32
            elif ASKED[place] == "flag":
                some.append(bool(data[at]))
                at += 1
            else:
                value, at = _compact(data, at)
                some.append(value)
        found[place] = some
    if at != len(data):
        raise ChainError("the node's list is longer than this check knows")
    return found


def _count(count: int) -> bytes:
    return bytes([count << 2]) if count < 64 else u16(count << 2 | 1)


def record(events: bytes, index: int, shares: Sequence[int]) -> list[int] | None:
    """What each place of a mechanism got, from the events of the block of the payout: IncentiveAlphaEmittedToMiners.

    The event is the mechanism's number and the list of the amounts. It is known by these two and by paying exactly those
    who have a share; a share under 1/65,535 is written as none, and so is one that the chain's rounding puts a hair under it.
    """
    head, size = u16(index) + _count(len(shares)), 8 * len(shares)
    at = events.find(head)
    while at >= 0:
        there = events[at + len(head) : at + len(head) + size]
        if len(there) == size:
            got = struct.unpack(f"<{len(shares)}Q", there)
            whole = sum(got)
            fits = all((pay > 0) >= (share > 0) and (share > 0 or pay * 65535 <= whole * 1.001) for pay, share in zip(got, shares, strict=True))  # fmt: skip
            if fits or not whole:  # a subnet that is not started yet has nothing to give
                return list(got)
        at = events.find(head, at + 1)
    return None


def payout(ask: Ask, netuid: int, block: int, at: str) -> list[tuple[int, int, int, int]]:
    """(subnet, place, rao by the tool, rao by the record) of whoever got something with the payout in this block."""
    here = readings(ask, [netuid], block, at)[netuid]
    count = storage_key("MechanismCountCurrent", netuid, "twox64")
    told = _values(ask, [count, EVENTS], at)
    indexes = [netuid + number * _APART for number in range(max(1, number_in(told[count], 1, 1)))]
    keys = [key_of("Incentive", u16(index)) for index in indexes]
    found = _values(ask, keys, at)
    got = [0] * len(here.entered)
    for index, key in zip(indexes, keys, strict=True):
        shares = [share for (share,) in list_in(found[key], "H")]
        there = record(told[EVENTS] or b"", index, shares)
        if there is None:
            raise ChainError(f"no record of the payout of subnet {netuid} in block {block:,}")
        got = [one + more for one, more in zip(got, there, strict=True)]
    return [
        (netuid, uid, here.pay.get(uid, 0), pay) for uid, pay in enumerate(got) if pay or here.pay.get(uid)
    ]


def apart(paid: Sequence[tuple[int, int, int, int]]) -> list[tuple[int, int, int, int]]:
    """Those of one payout for whom the tool says something else than the record.

    The chain keeps a miner's share in steps of 1/65,535 of what all miners get, and so the earnings of a validator. What
    is worked out from both is right to 1 %, or to two of these steps.
    """
    step = sum(one[3] for one in paid) / 65535
    return [one for one in paid if abs(one[2] - one[3]) > max(one[3] / 100, 2 * step)]


def payouts(
    ask: Ask, every: Sequence[int], block: int, at: str
) -> dict[tuple[int, int], list[tuple[int, int, int, int]]]:
    """(subnet, block of its last payout) -> what `payout` says of it."""
    keys = {netuid: storage_key("BlocksSinceLastStep", netuid) for netuid in every}
    found = _all(ask, keys.values(), at)
    ago = {netuid: number_in(found[key], 8) for netuid, key in keys.items()}
    blocks = {netuid: block - past for netuid, past in ago.items() if past <= KEEPS}
    hashes = _hashes(ask, blocks.values())
    with ThreadPoolExecutor(8) as pool:
        told = pool.map(lambda one: payout(ask, one[0], one[1], hashes[one[1]]), blocks.items())
        return {one: some for one, some in zip(blocks.items(), told, strict=True) if some}


def changed(netuid: int, block: int) -> bool:
    """Did the owner change the split while the pay of this payout was gathered?

    A miner's pay is gathered block by block, each with the split of that block. The tool tells the one of now, so the
    payout of a round in which it was changed cannot be held against it. Most nodes have forgotten where a round began.
    """
    ask = node(HISTORY)
    split_of = storage_key("SubnetEmissionWeights", netuid, "identity")
    last = storage_key("LastMechansimStepBlock", netuid)
    hashes = _hashes(ask, [block - 1, block])
    began = number_in(_all(ask, [last], hashes[block - 1])[last], 8)
    then = _hashes(ask, [began])[began]
    return _all(ask, [split_of], then)[split_of] != _all(ask, [split_of], hashes[block])[split_of]


def main(arguments: list[str]) -> int:
    ask = node("finney")
    at = str(ask("chain_getFinalizedHead", []))
    block = int(ask("chain_getHeader", [at])["number"], 16)
    every = numbers(ask, at)
    paid_out = payouts(ask, every, block, at)  # first: the node soon forgets
    ours = readings(ask, every, block, at)
    whose = accounts(
        ask, [(netuid, uid) for netuid, one in ours.items() for uid in range(len(one.entered))], at
    )
    keys = {
        (netuid, name): storage_key(name, netuid, how)
        for netuid in every
        for name, how in (
            ("MechanismCountCurrent", "twox64"),
            ("MechanismEmissionSplit", "twox64"),
            ("SubnetEmissionWeights", "identity"),
            ("SubnetEpochConsensus", "identity"),
        )
    }
    found = _all(ask, keys.values(), at)
    terms = {one: found[key] for one, key in keys.items()}
    wanted = bytes([len(ASKED) << 2]) + b"".join(u16(one) for one in ASKED)
    asked = [
        (netuid, one)
        for netuid in every
        for one in range(max(1, number_in(terms[netuid, "MechanismCountCurrent"], 1, 1)))
    ]
    with ThreadPoolExecutor(AT_ONCE) as pool:
        told = pool.map(
            lambda one: str(
                ask("state_call", [API, "0x" + (u16(one[0]) + bytes([one[1]]) + wanted).hex(), at])
            ),
            asked,
        )
        theirs: dict[int, list[dict[int, list]]] = {}
        for (netuid, _), text in zip(asked, told, strict=True):
            theirs.setdefault(netuid, []).append(their_lists(bytes.fromhex(text[2:])))
    same, differ, paid = 0, [], 0
    for netuid, here in ours.items():
        lists = theirs[netuid]
        there = lists[0]
        parts = split(terms[netuid, "SubnetEmissionWeights"])
        pay = wages(
            there[PAY],
            [one[SHARES] for one in lists],
            _sizes(terms[netuid, "MechanismEmissionSplit"], len(lists)),
            there[EARNED],
            (parts.miners, parts.validators) if parts else (0.41, 0.41),
            number_in(terms[netuid, "SubnetEpochConsensus"], 1) == 1,
        )
        for uid in range(max(len(here.entered), len(there[ENTERED]))):
            try:
                node_says = (there[ENTERED][uid], there[ACCOUNTS][uid], there[PERMITS][uid], pay.get(uid, 0))
                we_say = (here.entered[uid], whose[netuid, uid], uid in here.permits, here.pay.get(uid, 0))
            except (IndexError, KeyError):
                node_says, we_say = "a place", "none"
            if node_says == we_say:
                same += 1
                paid += we_say[3] > 0
            else:
                differ.append((netuid, uid, we_say, node_says))
    left = [one for one, some in paid_out.items() if apart(some) and changed(*one)]
    for one in left:
        del paid_out[one]
    got = [one for some in paid_out.values() for one in some]
    off = [one for some in paid_out.values() for one in apart(some)]
    report = {
        "schema": "slra-newcomer-check/1",
        "network": "finney",
        "block": block,
        "subnets": len(ours),
        "places": same + len(differ),
        "same": same,
        "paid": paid,
        "payouts": len(paid_out),
        "paid_by_the_record": len(got),
        "same_pay": len(got) - len(off),
        "split_changed": [netuid for netuid, _ in left],
    }
    for name in arguments:
        if name != "--names":
            Path(name).write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    if "--names" in arguments:
        for netuid, uid, here, there in differ[:200]:
            print(f"subnet {netuid}, place {uid}: {here} here, {there} from the node")
        for netuid, uid, here, there in off[:200]:
            print(f"subnet {netuid}, place {uid}: {here:,} here, {there:,} by the record of the payout")
    print(
        f"Block {block:,}: {same:,} of {same + len(differ):,} places on {len(ours)} subnets are as the node itself lists them: "
        "when each was taken, by whose account, whether it may validate, and what it is paid as a miner."
    )
    print(
        f"In {len(paid_out)} payouts of the last minutes {len(got) - len(off):,} of {len(got):,} miners got what the tool "
        "says, to 1 % or two of the 65,535 steps in which the chain keeps a share."
    )
    if left:
        some = ", ".join(str(netuid) for netuid, _ in left)
        print(f"Left out, as its owner changed the split while that pay was gathered: subnet {some}.")
    if differ:
        print("Of these subnets: " + ", ".join(map(str, sorted({one[0] for one in differ}))))
    return 0 if same and got and not differ and not off else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main(sys.argv[1:]))
    except ChainError as error:
        print(f"Not checked to the end: {error}", file=sys.stderr)
        raise SystemExit(3) from None
