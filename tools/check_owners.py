"""Does the tool know the rule by which a subnet gets another owner? Asked again of the node, for every subnet.

    python3 tools/check_owners.py [--names] [REPORT.json]

`validators` tells who could take a subnet over: which hotkey has the most conviction, and how much. It works that out
from the locks that the chain stores. A node can be asked for its own answer, which its own program works out. Here the
two are compared on every subnet. When an update of the chain changes the rule, this check fails.

It reads the main network, about ten seconds, and needs no key and no bittensor. Exit 1: on some subnet the two differ, or
there was nothing to compare.
"""

from __future__ import annotations

import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from auditor import owner, scores  # noqa: E402
from auditor.accounts import address, u16  # noqa: E402
from auditor.chain import AT_ONCE, RAO, Ask, ChainError, node  # noqa: E402

API = "StakeInfoRuntimeApi_"
CLOSE = 1e-6  # of the conviction: the chain counts in whole steps of its own


def own_answer(ask: Ask, netuid: int, at: str) -> tuple[str, float] | None:
    """The hotkey with the most conviction and how much it has, as the node's program says."""
    told = str(ask("state_call", [f"{API}get_most_convicted_hotkey_on_subnet", "0x" + u16(netuid).hex(), at]))
    if told == "0x00":
        return None
    hot = bytes.fromhex(told[4:])
    most = str(ask("state_call", [f"{API}get_hotkey_conviction", "0x" + (hot + u16(netuid)).hex(), at]))
    return address(hot), int.from_bytes(bytes.fromhex(most[2:]), "little") / 2**64 / RAO


def same(seat: owner.Seat, theirs: tuple[str, float] | None) -> bool:
    if not seat.claims or theirs is None:
        return not seat.claims and theirs is None
    most = seat.claims[0]
    return most.hotkey == theirs[0] and abs(most.conviction - theirs[1]) <= CLOSE * max(1.0, theirs[1])


def main(arguments: list[str]) -> int:
    ask = node("finney")
    at = str(ask("chain_getFinalizedHead", []))
    block = int(ask("chain_getHeader", [at])["number"], 16)
    seats = owner.seats(ask, scores.numbers(ask, at), block, at)
    with ThreadPoolExecutor(AT_ONCE) as pool:
        theirs = dict(zip(seats, pool.map(lambda one: own_answer(ask, one, at), seats)))
    agree = {netuid for netuid, seat in seats.items() if same(seat, theirs[netuid])}
    locked = [one for one in seats.values() if one.claims]
    report = {
        "schema": "slra-owner-check/1",
        "network": "finney",
        "block": block,
        "subnets": len(seats),
        "same": len(agree),
        "with_locks": len(locked),
        "others_have_locked": sum(one.rival is not None for one in locked),
        "older_than_a_year": sum(one.block >= one.opens for one in seats.values()),
        "about_to_change": sum(one.next is not None for one in seats.values()),
    }
    for name in arguments:
        if name != "--names":
            Path(name).write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    if "--names" in arguments:
        for netuid in sorted(set(seats) - agree):
            print(f"subnet {netuid}: {seats[netuid].claims[:1]} here, {theirs[netuid]} from the node")
    print(
        f"Block {block:,}: on {len(agree)} of {len(seats)} subnets the hotkey with the most conviction, and how much it "
        f"has, is what the node itself answers. On {len(locked)} of them somebody has locked alpha."
    )
    if not locked:
        print("That is too little to say anything.")
    return 0 if locked and len(agree) == len(seats) else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main(sys.argv[1:]))
    except ChainError as error:
        print(f"Not checked to the end: {error}", file=sys.stderr)
        raise SystemExit(3) from None
