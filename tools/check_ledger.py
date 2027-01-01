"""Does the tool see everything that is burned or recycled? What it says of each subnet, against the chain's own books.

    python3 tools/check_ledger.py [--names] [REPORT.json]

`watch`, `timeline` and the page read what a subnet is set to do: the split of its owner, and the part that its weights
hold back. The chain also books how much of each subnet's alpha was burned and how much recycled so far. Here both are
compared over the last 1,440 blocks, in four spans of 360, with one payout of most subnets in each. When the chain gets
one more way to burn or recycle rewards, the books show it and this check fails, before anybody reads "nothing is held
back" where that is wrong.

Two things in the books are not part of the rewards:

* The chain takes a tax from the trading pool of every subnet with every block, and recycles that alpha. How much is
  written on the chain (PendingPoolLiquidityTax), and it is taken off here.
* Whoever has alpha can burn it by a call, to pay for a service for example. So where a span differs, the block of its
  payout and the two before it are read alone. What a subnet is set to do is in these with each payout, and such a call
  is there by chance. So the two have to agree at one of the four payouts.

It reads the main network, and needs no key and no bittensor. Exit 1: on some subnet the two differ.
"""

from __future__ import annotations

import json
import struct
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from auditor.chain import AT_ONCE, Ask, ChainError, Split, _values, node, storage_key, twox  # noqa: E402
from auditor.update import watch  # noqa: E402
from auditor.update.rewards import Shares  # noqa: E402

SPAN, TIMES = 360, 4  # blocks from one payout to the next, and how many
APART = 0.01  # of all rewards
BOOKS = "AlphaBurned", "AlphaRecycled"


class End(NamedTuple):
    """One subnet at the end of a span."""

    split: Split | None
    shares: Shares | None  # what becomes of all its rewards, as the tool says it; None: it pays nobody
    tempo: int
    pays: int  # alpha with every block
    paid: int  # the block of its last payout
    burned: int  # so far, as the chain has booked it
    recycled: int
    tax: float | None  # of its pool, with every block; None: nothing is noted in this very block


class Line(NamedTuple):
    """Parts of all that a subnet paid in these blocks."""

    netuid: int
    said: float  # to be burned, by this tool
    burned: float  # as the chain has booked it
    recycles: float  # what is recycled, by this tool
    recycled: float  # as it is booked, without the tax


class Found(NamedTuple):
    block: int  # the newest final one
    lines: list[Line]
    closer: int  # subnets where the blocks of a payout were read alone
    left_out: dict[str, int]  # why -> how many subnets


def booked(name: str, netuid: int) -> str:
    """The key of an item of the pallet AlphaAssets for one subnet."""
    raw = struct.pack("<H", netuid)
    return "0x" + (twox(b"AlphaAssets", 2) + twox(name.encode(), 2) + twox(raw, 1) + raw).hex()


def compare(ask: Ask) -> Found:
    """The newest final block, and every subnet whose books and settings can be compared."""
    head = int(ask("chain_getHeader", [ask("chain_getFinalizedHead", [])])["number"], 16)
    blocks = [head - SPAN * back for back in range(TIMES, -1, -1)]
    with ThreadPoolExecutor(len(blocks)) as pool:
        ends = list(pool.map(lambda at: _end(ask, at[0], at[1]), zip(blocks, watch._hashes(ask, blocks))))
    left_out: Counter[str] = Counter()
    spans = {}
    for netuid in ends[-1]:
        some = [end[netuid] for end in ends if netuid in end]
        if why := _not_compared(some):
            left_out[why] += 1
        else:
            spans[netuid] = [(before, after) for before, after in zip(some, some[1:])]
    lines = {}
    for netuid, pairs in spans.items():
        pairs.sort(key=lambda pair: -_apart(_whole(netuid, *pair)))
        lines[netuid] = _whole(netuid, *pairs[0])
    again = [one for one, line in lines.items() if off(line)]
    with ThreadPoolExecutor(AT_ONCE) as pool:
        lines |= zip(again, pool.map(lambda one: _closer(ask, one, spans[one]), again))
    return Found(head, list(lines.values()), len(again), dict(left_out))


def _closer(ask: Ask, netuid: int, pairs: list[tuple[End, End]]) -> Line:
    """The first span whose payout agrees; where none does, the last one. The chance of a call can hit a payout as well,
    but not each."""
    for pair in pairs:
        line = _payout(ask, netuid, *pair)
        if not off(line):
            break
    return line


def _not_compared(some: list[End]) -> str:
    if len(some) <= TIMES:
        return "too young"
    if not all(one.shares and one.pays for one in some):
        return "pays nobody"
    if some[-1].tempo > SPAN:
        return "paid less often"
    return "" if len({one.split for one in some}) == 1 else "another split than before"


def _whole(netuid: int, before: End, after: End) -> Line:
    """The span as a whole."""
    return _line(netuid, before, after, after.burned - before.burned, after.recycled - before.recycled)


def _payout(ask: Ask, netuid: int, before: End, after: End) -> Line:
    """The same span, put together from the block of its payout and the two before it. What the split burns is booked with
    every block, and what goes to neurons of the owner only with the payout."""
    keys = [booked(name, netuid) for name in BOOKS]
    hashes = watch._hashes(ask, range(after.paid - 2, after.paid + 1))
    first, second, third = (_values(ask, keys, at) for at in hashes)
    sums = []
    for key in keys:
        a, b, c = (int.from_bytes(one[key] or b"", "little") for one in (first, second, third))
        with_payout, every = c - b, b - a
        sums.append(every * SPAN + (with_payout - every) * SPAN / after.tempo)
    return _line(netuid, before, after, *sums)


def _line(netuid: int, before: End, after: End, burned: float, recycled: float) -> Line:
    minted = (before.pays + after.pays) / 2 * SPAN
    rates = [one.tax for one in (before, after) if one.tax is not None]
    tax = sum(rates) / len(rates) * SPAN if rates else 0.0
    said = after.shares
    return Line(netuid, said.burned, burned / minted, said.recycled, (recycled - tax) / minted)


def _apart(one: Line) -> float:
    return max(abs(one.burned - one.said), abs(one.recycled - one.recycles))


def _end(ask: Ask, block: int, at: str) -> dict[int, End]:
    known = list(range(1, 1000))
    there = _values(ask, [storage_key("NetworksAdded", one) for one in known], at)
    known = [one for one in known if (there[storage_key("NetworksAdded", one)] or b"\0") != b"\0"]
    row = watch._row(ask, known, at)
    shares = watch._paid(ask, known, row, at)
    names = "Tempo", "SubnetAlphaOutEmission", "LastEpochBlock"
    keys = {
        one: [*(storage_key(name, one) for name in names), *(booked(name, one) for name in BOOKS)]
        for one in known
    }
    taxes = {one: storage_key("PendingPoolLiquidityTax", one) for one in known}
    found = _values(ask, [*(key for some in keys.values() for key in some), *taxes.values()], at)
    ends = {}
    for one, some in keys.items():
        numbers = (int.from_bytes(found[key] or b"", "little") for key in some)
        ends[one] = End(watch.split_at(row, one), shares[one], *numbers, _tax(found[taxes[one]], block))
    return ends


def _tax(noted: bytes | None, block: int) -> float | None:
    """The chain sums it up from one payout to the next: since which block, TAO, alpha."""
    if noted is None:
        return None
    since, _, alpha = struct.unpack("<QQQ", noted)
    return alpha / (block - since + 1)


def off(one: Line) -> bool:
    return _apart(one) > APART


def verdict(found: Found, names: bool = False) -> int:
    if not found.lines:
        raise ChainError("no subnet pays anything there: nothing could be compared")
    different = [one for one in found.lines if off(one)]
    for one in different if names else ():
        print(f"subnet {one.netuid}: burned {one.said:.1%} by the tool, {one.burned:.1%} in the books; "
              f"recycled {one.recycles:.1%} by the tool, {one.recycled:.1%} in the books")  # fmt: skip
    print(f"{len(found.lines) - len(different)} of {len(found.lines)} subnets: what the tool says is burned and what it "
          f"says is recycled is what the chain booked, to {APART:.0%} of all rewards.")  # fmt: skip
    print(
        f"On {found.closer} of them the blocks of a payout were read alone, since somebody can burn alpha of his own at any time."
    )
    if found.left_out:
        print(
            "Not compared: "
            + ", ".join(f"{many} ({why})" for why, many in sorted(found.left_out.items()))
            + "."
        )
    if different:
        print(
            f"{len(different)} differ: is there a way to burn or recycle rewards that the tool does not read?"
        )
    return int(bool(different))


def report(found: Found) -> dict:
    return {
        "schema": "slra-ledger-check/2",
        "network": "finney",
        "from_block": found.block - SPAN * TIMES,
        "to_block": found.block,
        "subnets": len(found.lines),
        "same": sum(not off(one) for one in found.lines),
        "points": round(APART * 100),
        "closer": found.closer,
        "left_out": found.left_out,
    }


def main(arguments: list[str]) -> int:
    found = compare(node(watch.HISTORY))
    print(f"Blocks {found.block - SPAN * TIMES:,} to {found.block:,} of the main network")
    for name in arguments:
        if name != "--names":
            Path(name).write_text(json.dumps(report(found), indent=2) + "\n", encoding="utf-8")
    return verdict(found, "--names" in arguments)


if __name__ == "__main__":
    try:
        raise SystemExit(main(sys.argv[1:]))
    except ChainError as error:
        print(f"Not checked to the end: {error}", file=sys.stderr)
        raise SystemExit(3) from None
