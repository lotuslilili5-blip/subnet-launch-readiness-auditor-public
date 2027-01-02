"""Does the tool know who has to go when somebody comes? Held against who went, on every subnet.

    python3 tools/check_line.py [--most K] [--day] [--names] [REPORT.json]

`why` tells how many others have to go before a miner. That line is worked out from what the chain stores, by the chain's
rule. Here it is read as it stood one block before a place was taken, and compared with whose place it was: for every
place that was taken in the last 200 blocks (40 minutes), as long as the newcomer is still there. The ordinary node knows
that. When an update of the chain changes the rule, this check fails.

With --most it is done for the last K blocks with a newcomer on each subnet, however long ago. That takes the archive node,
and five questions for each block: it gives one address only so many answers, and may refuse the rest.

Most places that go are easy to name: no pay, no protection. So the check also counts how often each part of the rule was
needed: without it the tool would have named somebody else.

It reads the main network and needs no key and no bittensor. Left out are places that were free, and blocks with a payout:
it comes first and changes the line, and what it gave to those who then went is wiped. Exit 1: somebody else went, or with
--most there was nothing to compare. Exit 3: the node does not answer, or nobody lost a place in the last 200 blocks. With
--day it also counts what the line of the day before was worth: which places got somebody new since, and where they had
stood then. That takes the archive node, too.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field, replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from auditor import scores  # noqa: E402
from auditor.accounts import key_of, number_in, u16  # noqa: E402
from auditor.chain import Ask, ChainError, node, storage_key  # noqa: E402
from auditor.line import Line, _went, anew, lines  # noqa: E402
from auditor.rulebook import _all, _each, _hashes  # noqa: E402

_BLOCKS = 64  # that are looked at together
_LAST = 200  # blocks: the ordinary node knows some 250, and the reading takes a while


@dataclass(frozen=True)
class Taken:
    """What was taken in one block."""

    netuid: int
    block: int
    went: tuple[int, ...]  # places that somebody had
    free: int  # with 0 and nobody who went, the newcomer was not found
    paid: bool  # a payout came first
    line: tuple[int, ...]  # who had to go, as read one block before
    protected: int = 0  # so many of those who went were protected
    without: dict[str, int] = field(
        default_factory=dict
    )  # part of the rule -> so many others it would have named

    @property
    def right(self) -> bool:
        return set(self.went) == set(self.line[: len(self.went)])


def parts(line: Line) -> dict[str, Line]:
    """The line as it would be without one part of the rule."""
    last = line.block + 1 - line.protection  # who came up to this block is not protected any more
    return {
        "protection": replace(line, protection=0),
        "last_ones": replace(line, spare=0),
        "owner": replace(line, kept=frozenset()),
        # of equals the one that came last
        "first_came": replace(
            line, entered=tuple(last - one if one <= last else one for one in line.entered)
        ),
    }


def last_ones(
    ask: Ask, netuids: list[int], at: str, most: int | None, after: int = 0
) -> list[tuple[int, int]]:
    """The last blocks of each subnet in which somebody came who is still there: so many, or all after a block."""
    counts = {one: storage_key("SubnetworkN", one) for one in netuids}
    born = {one: storage_key("NetworkRegisteredAt", one) for one in netuids}
    told = _all(ask, [*counts.values(), *born.values()], at)
    sizes = {one: number_in(told[key], 2) for one, key in counts.items()}
    since = {(one, uid): _since(one, uid) for one, size in sizes.items() for uid in range(size)}
    entered = _all(ask, since.values(), at)
    blocks = {
        one: {number_in(entered[_since(one, uid)], 8) for uid in range(size)} for one, size in sizes.items()
    }
    # with its registration a subnet gives the first place to its owner
    return [
        (one, block)
        for one in netuids
        for block in sorted(
            (some for some in blocks[one] if some > max(after, number_in(told[born[one]], 8))), reverse=True
        )[:most]
    ]


def _since(netuid: int, uid: int) -> str:
    return key_of("BlockAtRegistration", u16(netuid), u16(uid))


def taken(ask: Ask, wanted: list[tuple[int, int]]) -> list[Taken]:
    hashes = _hashes(ask, [block - back for _, block in wanted for back in (0, 1)])
    before = lines(ask, [(netuid, block - 1, hashes[block - 1]) for netuid, block in wanted])
    # how many places there were then: an owner can have taken some away since
    heads = [
        [storage_key(name, netuid) for name in ("LastMechansimStepBlock", "SubnetworkN")]
        for netuid, _ in wanted
    ]
    told = _each(ask, [(keys, hashes[block]) for keys, (_, block) in zip(heads, wanted, strict=True)])
    places = [
        [_since(netuid, uid) for uid in range(number_in(one[count], 2))]
        for (netuid, _), (_, count), one in zip(wanted, heads, told, strict=True)
    ]
    since = _each(ask, [(keys, hashes[block]) for keys, (_, block) in zip(places, wanted, strict=True)])
    found = []
    for (netuid, block), then, (last, _), one, keys, now in zip(
        wanted, before, heads, told, places, since, strict=True
    ):
        new = [uid for uid, key in enumerate(keys) if number_in(now[key], 8) == block]
        went = tuple(uid for uid in new if uid < then.taken)
        paid = number_in(one[last], 8) == block
        without = {
            name: len({*went} - {*other.order[: len(new)]}) for name, other in parts(then).items() if went
        }
        protected = sum(then.protected(uid) for uid in went)
        found.append(
            Taken(netuid, block, went, len(new) - len(went), paid, then.order[: len(new)], protected, without)
        )
    return found


def a_day(ask: Ask, netuids: list[int], newest: int) -> dict:
    """Which places got somebody new in the last day, and where they stood in the line before."""
    first = newest - scores.DAY
    hashes = _hashes(ask, [first, newest])
    found = lines(ask, [(netuid, block, hashes[block]) for block in (first, newest) for netuid in netuids])
    born = [storage_key("NetworkRegisteredAt", one) for one in netuids]
    since = _all(ask, born, hashes[newest])
    # not one that has the number of another subnet since, nor one where the places were numbered anew
    pairs = [
        (then, now)
        for key, then, now in zip(born, found[: len(netuids)], found[len(netuids) :], strict=True)
        if number_in(since[key], 8) <= first and not anew(then, now)
    ]
    went = [_went(*pair) for pair in pairs]
    lost = [len(there) + len(others) for _, there, others in went]
    covered = [
        {uid for uid in range(then.taken) if then.protected(uid) and uid not in {*then.standing, *then.kept}}
        for then, _ in pairs
    ]
    return {
        "first_block": first,
        "last_block": newest,
        "taken": sum(taken for taken, _, _ in went),
        "free": sum(taken for taken, _, _ in went) - sum(lost),
        "lost": sum(lost),
        "subnets": sum(map(bool, lost)),
        "stood_in_the_line": sum(len(there) for _, there, _ in went),
        "under_protection": sum(
            now.entered[uid] > first
            for (_, now), some in zip(pairs, covered, strict=True)
            for uid in some
            if uid < now.taken
        ),
        "of_so_many_under_protection": sum(map(len, covered)),
        "subnets_where_the_first_went": sum(
            there == list(range(1, count + 1))
            for count, (_, there, _) in zip(lost, went, strict=True)
            if count
        ),
        "subnets_compared": len(pairs),
        "subnets_left_out": len(netuids) - len(pairs),
    }


def main(arguments: list[str]) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--most",
        type=int,
        metavar="K",
        help="the last K blocks with a newcomer on each subnet, from the archive",
    )
    parser.add_argument("--day", action="store_true", help="count who lost a place in the last day, too")
    parser.add_argument("--names", action="store_true", help="name the subnets where somebody else went")
    parser.add_argument("report", nargs="?", metavar="REPORT.json")
    given = parser.parse_args(arguments)
    ask = node(scores.HISTORY if given.most or given.day else "finney")
    with scores._readable():
        newest, at = scores._until(ask, None)
        netuids = scores.numbers(ask, at)
        wanted = last_ones(ask, netuids, at, given.most, 0 if given.most else newest - _LAST)
        some = []
        for first in range(0, len(wanted), _BLOCKS):
            some += taken(ask, wanted[first : first + _BLOCKS])
            print(f"{len(some):,} of {len(wanted):,} blocks read", file=sys.stderr, flush=True)
        day = a_day(ask, netuids, newest) if given.day else None
    held = [one for one in some if one.went and not one.paid]
    places = sum(len(one.went) for one in held)
    right = sum(len(one.went) for one in held if one.right)
    lost = [one for one in some if not one.went and not one.free]
    free, paid = sum(one.free for one in some), sum(len(one.went) for one in some if one.paid)
    report = {
        "schema": "slra-line-check/1",
        "network": "finney",
        "block": newest,
        "first_block": min((one.block for one in held), default=None),
        "last_block": max((one.block for one in held), default=None),
        "subnets": len({one.netuid for one in held}),
        "places": places,
        "right": right,
        "free_places": free,
        "with_a_payout": paid,
        "not_found": len(lost),
        "somebody_else_without": {
            name: sum(one.without[name] for one in held)
            for name in ("protection", "last_ones", "owner", "first_came")
        },
        "protected_ones_went": sum(one.protected for one in held),
    }
    if day:
        report["day"] = day
    if given.report:
        Path(given.report).write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    if given.names:
        for one in lost:
            print(f"subnet {one.netuid}, block {one.block:,}: nobody is found who came")
        for one in held:
            if not one.right:
                went, first = (" and ".join(map(str, uids)) for uids in (one.went, one.line[: len(one.went)]))
                print(
                    f"subnet {one.netuid}, block {one.block:,}: {went} went, and the line began with {first}"
                )
    print(
        f"Block {newest:,}: {right:,} of {places:,} places went as the tool says one block before, on "
        f"{report['subnets']} subnets. Not compared: {free:,} {'was' if free == 1 else 'were'} free, and {paid:,} went in a "
        "block with a payout."
        + (
            f" And {len(lost)} block{'s' * (len(lost) > 1)} in which nobody is found who came."
            if lost
            else ""
        )
    )
    if held:
        other = report["somebody_else_without"]
        print(
            "So many times somebody else would have been named without one part of the rule: who came first "
            f"{other['first_came']:,}, the protection {other['protection']:,}, the owner's place {other['owner']:,}, the last "
            f"ones that are never taken {other['last_ones']:,}. Of those who went {report['protected_ones_went']:,} were "
            "protected."
        )
    if day:
        print(
            f"From block {day['first_block']:,} to {day['last_block']:,} {day['taken']:,} places got somebody new, and "
            f"{day['free']:,} of them had been free. Of the {day['lost']:,} others {day['stood_in_the_line']:,} had stood in "
            f"the line at the beginning, and {day['under_protection']:,} had been under protection, of "
            f"{day['of_so_many_under_protection']:,} that were. On {day['subnets_where_the_first_went']:,} of "
            f"{day['subnets']:,} subnets they were the first of that line. Left out, as registered in that time or with fewer "
            f"places since: {day['subnets_left_out']} of {day['subnets_left_out'] + day['subnets_compared']} subnets."
        )
    if not places:
        print("That is too little to say anything.")
        if not given.most and not lost:
            print(f"In the last {_LAST} blocks nobody lost a place to a newcomer: try again in some minutes.")
            return 3
    return 0 if places and right == places and not lost else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main(sys.argv[1:]))
    except ChainError as error:
        print(f"Not checked to the end: {error}", file=sys.stderr)
        raise SystemExit(3) from None
