"""The data of the public page about newcomers: what became of the miners who took a place in the last 30 days.

    python3 web/newcomers.py OUT

It writes OUT/newcomers.json for newcomers.html and OUT/join.json for join.html. OUT/newcomers-kept.json holds the newcomers that are known and the block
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

from auditor import join, scores  # noqa: E402
from auditor.accounts import number_in  # noqa: E402
from auditor.chain import BLOCK_SECONDS, RAO, _values, node, plain  # noqa: E402
from auditor.newcomers import (  # noqa: E402
    DAYS,
    TIME_KEY,
    Found,
    Terms,
    foremost,
    foremost_of,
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
JOIN = "slra-join-page/1"
KEPT = "slra-newcomers-kept/2"  # 2: with what the place cost, what it has brought since, and how long a pay lasts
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
                    -1 if one.cost is None else one.cost,
                    one.got,
                    *(one.back or (0, 0)),
                    one.times,
                    one.once,
                    one.run,
                    one.end - one.last if one.end else 0,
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
    uid, seat, entered, ago, after, by, pay, gone, voter, who, cost, got, since, until, times, once, run, more = map(int, row)  # fmt: skip
    return Newcomer(
        uid,
        entered,
        block - ago,
        (after, by) if by else None,
        pay,
        bool(gone),
        bool(voter),
        whose[who],
        seat,
        cost if cost >= 0 else None,
        got,
        (since, until) if until else None,
        times,
        once,
        run,
        block - ago + more if more else None,
    )


def brought() -> Kept:
    """What the repository brings along: the days before the page was there."""
    return Kept(gzip.decompress(BROUGHT.read_bytes()).decode())


def gather(ask, kept: Kept) -> tuple[dict, dict | None]:
    """The data of both pages; ``kept`` then knows who came up to its last reading.

    None for the page before joining while a part of the 30 days is still to be read: whoever came then has had no time
    to earn anything back, and would be counted among those who did not."""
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
        paid = join.places(ask, every, newest, head, now)
        moment = number_in(_values(ask, [TIME_KEY], head)[TIME_KEY], 8) // 1000
    terms_moment = moment
    moment -= (newest - kept.block) * BLOCK_SECONDS
    kept.first = max(kept.first, kept.block - DAYS * scores.DAY)
    kept.some = {
        netuid: [one for one in some if one.entered > kept.first] for netuid, some in kept.some.items()
    }
    subnets, before = [], []
    for netuid in every:
        if netuid in LEFT_OUT:
            continue
        here = now[netuid]
        some = others(kept.some.get(netuid, []), here)
        before.append({"netuid": netuid, **_before(here, some, paid[netuid], kept)})
        fate = summary(some, here.protection)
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
    left_out = len(every) - len(subnets)
    found = {
        "schema": SCHEMA,
        "block": kept.block,
        "moment": moment,
        "terms_moment": terms_moment,
        "first": kept.first,
        "left_out": left_out,
        "subnets": subnets,
    }
    if kept.block < blocks[-1] or kept.first > blocks[0]:
        return found, None
    return found, {
        "schema": JOIN,
        "block": newest,
        "moment": terms_moment,
        "last": kept.block,
        "days": (kept.block - kept.first) // scores.DAY,
        "left_out": left_out,
        "subnets": before,
    }


def _before(here: Terms, some: list[Newcomer], paid: join.Places, kept: Kept) -> dict:
    """One subnet for whoever thinks of a place there. Four digits that count: the page compares them with the reader's cost."""
    one, days = join.worth(some, kept.block, here.price), (kept.block - kept.first) // scores.DAY
    came = sum(1 for one in some if one.paid or not one.voter)
    return {
        "name": plain(here.name),
        "started": here.started,
        "open": here.open,
        "price": here.price / RAO,
        "pledge": round(here.pledge, 4),
        "miners": round(here.miners, 4),
        "code": here.code,
        "came": came,
        "had": one.came,
        "back": one.back,
        "less": one.less,
        "none": one.none,
        "unknown": one.unknown,
        "whose": one.whose,
        "lost": one.lost,
        "back_lost": one.back_lost,
        "lasted": one.lasted,
        "stay": one.stay,
        "today": one.today,
        "short": one.short,
        "within": one.within,
        "cost": one.cost,
        "rates": [float(f"{rate:.4g}") for rate in one.rates],
        "pays": [float(f"{pay:.4g}") for pay in paid.pays],
        "taken": paid.taken,
        "accounts": paid.accounts,
        "top": round(paid.top, 4),
        "held": round(paid.held, 4),
        "said": {
            "first": " ".join(foremost_of(here)),
            "price": join.the_price_now(here),
            "came": " ".join(join.earned_back(one, came, days)),
            "kept": " ".join(join.kept_it(one)),
            "left": " ".join([*join.left_over(one), *join.the_price_of_today(one, here)]),
            "now": " ".join(join.now_paid(paid)),
        },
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
    found, before = gather(node(scores.HISTORY), kept)
    given.out.mkdir(parents=True, exist_ok=True)
    place.write_text(kept.text(), encoding="utf-8")
    for name, data in (("newcomers", found), ("join", before)):
        if data is None:
            print(f"{name}.json is not made: a part of the {DAYS} days is still to be read, by the next run")
            continue
        text = json.dumps(data, separators=(",", ":"))
        (given.out / f"{name}.json").write_text(text, encoding="utf-8")
    came = sum(one["came"] for one in found["subnets"])
    print(
        f"block {found['block']:,}: {came:,} newcomers on {len(found['subnets'])} subnets since block {found['first']:,}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
