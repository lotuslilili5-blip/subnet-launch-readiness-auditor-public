"""The data of the public page about newcomers: what became of the miners who took a place in the last 30 days.

    python3 web/newcomers.py OUT

It writes OUT/newcomers.json for newcomers.html. OUT/newcomers-kept.json holds the newcomers that are known and the block
up to which: put the last one there, and it goes on from it.
The chain is only read. It needs the network, no key and no bittensor.
"""

from __future__ import annotations

import argparse
import gzip
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "web")]

from bulletin import LEFT_OUT  # noqa: E402

from auditor import scores  # noqa: E402
from auditor.accounts import number_in  # noqa: E402
from auditor.chain import BLOCK_SECONDS, RAO, _values, node, plain  # noqa: E402
from auditor.newcomers import (  # noqa: E402
    DAYS,
    TIME_KEY,
    Found,
    foremost,
    Newcomer,
    grid,
    others,
    pursue,
    summary,
    terms,
    today,
    told,
)
from auditor.rulebook import _length, _tao  # noqa: E402

SCHEMA = "slra-newcomers-page/1"
KEPT = "slra-newcomers-kept/1"
BROUGHT = Path(__file__).with_name("newcomers.json.gz")
MOST = 16  # readings in one run; the next one goes on


class Kept:
    """The newcomers after the block ``first``, as they are at the block ``block``; nothing is known if that is 0."""

    def __init__(self, text: str = "") -> None:
        self.first = self.block = 0
        self.some: dict[int, list[Newcomer]] = {}
        try:
            read = json.loads(text)
            if read["schema"] == KEPT:
                whose = [bytes.fromhex(one) for one in read["accounts"]]
                first, block = int(read["first"]), int(read["block"])
                self.some = {
                    int(one): [_newcomer(row, whose, block) for row in rows]
                    for one, rows in read["some"].items()
                }
                self.first, self.block = first, block
        except (ValueError, TypeError, KeyError, IndexError):
            self.some = {}

    def text(self) -> str:
        every = [one for some in self.some.values() for one in some]
        whose = {who: place for place, who in enumerate(sorted({one.account for one in every}))}
        some = {
            str(netuid): [
                [
                    one.uid,
                    one.seat,
                    one.entered,
                    self.block - one.last,
                    *(one.paid or (0, 0)),
                    one.pay,
                    int(one.gone),
                    int(one.voter),
                    whose[one.account],
                ]
                for one in rows
            ]
            for netuid, rows in sorted(self.some.items())
        }
        told = {
            "schema": KEPT,
            "first": self.first,
            "block": self.block,
            "accounts": [one.hex() for one in whose],
            "some": some,
        }
        return json.dumps(told, separators=(",", ":"))


def _newcomer(row: list, whose: list[bytes], block: int) -> Newcomer:
    uid, seat, entered, ago, after, by, pay, gone, voter, who = map(int, row)
    return Newcomer(
        uid, entered, block - ago, (after, by) if by else None, pay, bool(gone), bool(voter), whose[who], seat
    )


def brought() -> Kept:
    """What the repository brings along: the days before the page was there."""
    return Kept(gzip.decompress(BROUGHT.read_bytes()).decode())


def gather(ask, kept: Kept) -> dict:
    """The page's data; ``kept`` then knows who came up to its last reading."""
    with scores._readable():
        newest, head = scores._until(ask, None)
        every = scores.numbers(ask, head)
        blocks = grid(newest)
        if kept.block < blocks[0]:
            kept.first, kept.block, kept.some = blocks[0], 0, {}
        todo = [block for block in blocks if block >= kept.block][: MOST + 1]
        if len(todo) > 1:
            kept.some = pursue(ask, every, todo, kept.some or None)
            kept.block = todo[-1]
        now = terms(ask, every, head)
        moment = number_in(_values(ask, [TIME_KEY], head)[TIME_KEY], 8) // 1000
    terms_moment = moment
    moment -= (newest - kept.block) * BLOCK_SECONDS
    kept.first = max(kept.first, kept.block - DAYS * scores.DAY)
    kept.some = {
        netuid: [one for one in some if one.entered > kept.first] for netuid, some in kept.some.items()
    }
    subnets = []
    for netuid in every:
        if netuid in LEFT_OUT:
            continue
        here = now[netuid]
        fate = summary(others(kept.some.get(netuid, []), here), here.protection)
        found = Found(
            "finney",
            netuid,
            (kept.block - kept.first) // scores.DAY,
            kept.block,
            moment,
            here,
            fate,
            terms_moment,
        )
        alpha, tao = here.a_day(fate.pay)
        subnets.append(
            {
                "netuid": netuid,
                "name": plain(here.name),
                "started": here.started,
                "came": fate.came,
                "accounts": fate.accounts,
                "paid": fate.paid,
                "lost": fate.lost,
                "waiting": fate.waiting,
                "first_pay": fate.first_pay,
                "within": _length(fate.first_pay or 0),
                "late": fate.late,
                "price": _tao(here.price),
                "open": here.open,
                "price_tao": here.price / RAO,
                "protection": _length(here.protection),
                "taken": here.taken,
                "places": here.places,
                "now": fate.now,
                "alpha": float(f"{alpha:.3g}"),
                "tao": float(f"{tao:.3g}"),
                "miners": round(here.miners, 4),
                "said": [*foremost(found), *told(found), *today(found)],
            }
        )
    return {
        "schema": SCHEMA,
        "block": kept.block,
        "moment": moment,
        "terms_moment": terms_moment,
        "first": kept.first,
        "left_out": len(every) - len(subnets),
        "subnets": subnets,
    }


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("out", type=Path, help="folder of the page")
    given = parser.parse_args(arguments)
    place = given.out / "newcomers-kept.json"
    last = Kept(place.read_text(encoding="utf-8") if place.is_file() else "")
    kept = max(brought(), last, key=lambda one: one.block)
    found = gather(node(scores.HISTORY), kept)
    given.out.mkdir(parents=True, exist_ok=True)
    place.write_text(kept.text(), encoding="utf-8")
    (given.out / "newcomers.json").write_text(json.dumps(found, separators=(",", ":")), encoding="utf-8")
    came = sum(one["came"] for one in found["subnets"])
    print(
        f"block {found['block']:,}: {came:,} newcomers on {len(found['subnets'])} subnets since block {found['first']:,}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
