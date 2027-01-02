"""The data of the public page about validators: who decides what the miners of each subnet are paid.

    python3 web/validators.py OUT [--only NETUID ...]

It writes OUT/validators.json for validators.html, and OUT/validators.xml, a feed of the changes that last.
OUT/votes.json holds one reading of each day for the last 90 days: put the last one there, and it goes on from it.
The chain is only read. It needs the network, no key and no bittensor.
"""

from __future__ import annotations

import argparse
import gzip
import json
import sys
import time
import xml.etree.ElementTree as ElementTree
from collections import Counter
from itertools import groupby
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "web")]

from bulletin import LEFT_OUT, PAGE  # noqa: E402

from auditor import owner, scores  # noqa: E402
from auditor.chain import ChainError, node, plain  # noqa: E402

SCHEMA = "slra-who-decides/1"
KEPT = "slra-votes/1"
BROUGHT = Path(__file__).with_name("votes.json.gz")
DAYS = 90
WEEK = 7
SOON = 90  # days: another owner that comes later than that is not announced yet
STALE = 90  # days: an announced move that has been possible for so long is not shown any more; one came after 35 days
_SHOWN = 12  # accounts of one subnet
_ALONE, _COUNTED = -1, -2  # in votes.json: nobody decided alone, and no score counted
NOTE = "The chain does not show why anybody scores as they do. An account can stand for many people."


class Kept:
    """One reading of each day.

    ``days``: day -> {netuid: (who decided, the part of the pay that the others would have sent elsewhere)}. Who: the
    address of an account, None if nobody decided alone, "" if no score counted. The days are counted in blocks, from
    the first one of the chain. ``names``: address -> what the account calls itself. ``heirs``: netuid -> the account that
    is about to become the owner, and the day on which that was seen first.
    """

    def __init__(self, text: str = "") -> None:
        self.days: dict[int, dict[int, tuple[str | None, float | None]]] = {}
        self.names: dict[str, str] = {}
        self.heirs: dict[int, tuple[str, int]] = {}
        if text:
            try:
                self._take(json.loads(text))
            except (ValueError, TypeError, KeyError, IndexError, AttributeError):
                self.days, self.names, self.heirs = {}, {}, {}

    def _take(self, told: dict) -> None:
        if told["schema"] != KEPT:
            return
        self.names = {str(address): str(name) for address, name in told["accounts"]}
        who = {_ALONE: None, _COUNTED: ""} | dict(enumerate(self.names))
        for day, some in told["days"].items():
            self.days[int(day)] = {
                int(netuid): (who[one], None if part is None else part / 1000)
                for netuid, (one, part) in some.items()
            }
        self.heirs = {
            int(netuid): (str(who), int(day)) for netuid, (who, day) in told.get("heirs", {}).items()
        }

    def text(self) -> str:
        used = {who for some in self.days.values() for who, _ in some.values() if who}
        accounts = {who: number for number, who in enumerate(sorted(used))}
        known = accounts | {None: _ALONE, "": _COUNTED}
        days = {
            day: {
                netuid: [known[who], None if part is None else round(part * 1000)]
                for netuid, (who, part) in sorted(some.items())
            }
            for day, some in sorted(self.days.items())
        }
        names = [[who, self.names.get(who, "")] for who in accounts]
        told = {"schema": KEPT, "accounts": names, "days": days, "heirs": self.heirs}
        return json.dumps(told, separators=(",", ":"))

    def add(self, other: Kept) -> None:
        """What the other one knows and this one does not."""
        for day, some in other.days.items():
            self.days[day] = some | self.days.get(day, {})
        self.names = other.names | {
            who: name for who, name in self.names.items() if name or who not in other.names
        }
        self.heirs = other.heirs | self.heirs

    def note(self, found: scores.Found, day: int | None = None) -> None:
        one = found.main
        self.names |= {some.address: plain(some.name) for some in one.accounts}
        some = self.days.setdefault(found.block // scores.DAY if day is None else day, {})
        some.setdefault(found.netuid, (_who(one), one.otherwise))

    def forget(self, first: int) -> None:
        self.days = {day: some for day, some in self.days.items() if day >= first}


def _who(one: scores.Round) -> str | None:
    if not one.paid or not one.accounts:
        return ""
    return one.accounts[0].address if one.single else one.decider and one.decider.address


def brought() -> Kept:
    """What the repository brings along: the days before the page was there."""
    return Kept(gzip.decompress(BROUGHT.read_bytes()).decode())


def fill(ask, kept: Kept, today: int) -> None:
    """The newest day of the last week on which nothing was read, if there is one: GitHub does not start every run."""
    known = min(kept.days, default=today)
    missing = [day for day in range(today - 1, today - WEEK, -1) if day > known and day not in kept.days]
    if not missing:
        return
    try:
        found = scores.every(ask, newest=(missing[0] + 1) * scores.DAY - 1)
    except ChainError as error:
        print(f"the day before was not read: {error}")
        return
    for one in found:
        if one.netuid not in LEFT_OUT:
            kept.note(one, missing[0])


def gather(ask, only, kept: Kept, live=None) -> dict:
    every = scores.with_seats(ask, scores.every(ask, only, live=live), live)
    shown = [one for one in every if one.netuid not in LEFT_OUT]
    latest = max(one.latest for one in every)
    today = latest // scores.DAY
    kept.forget(today - DAYS + 1)
    before, asked = kept.heirs, {one.netuid for one in every}
    kept.heirs = {netuid: one for netuid, one in before.items() if netuid not in asked}
    for one in shown:
        kept.note(one)
        if coming := heir(one):
            who, _ = before.get(one.netuid, ("", 0))
            kept.heirs[one.netuid] = before[one.netuid] if who == coming else (coming, today)
    compared = [some.apart for one in shown for some in one.rounds if some.apart is not None]
    return {
        "schema": SCHEMA,
        "block": latest,
        "moment": max(one.moment for one in every),
        "first": min(kept.days, default=today),  # the days are numbers; the last one is this block's
        "last": today,
        "compared": len(compared),  # mechanisms whose pay the chain wrote down
        "same": sum(apart <= scores.SAME for apart in compared),
        "left_out": len(every) - len(shown),
        "subnets": [subnet(one, kept, today) for one in shown],
    }


def heir(found: scores.Found) -> str:
    """What makes it another owner's before long: an account that is about to take it over, or the owner's own move, by
    the block that was announced. Empty if there is nothing."""
    seat = found.seat
    if seat and seat.next and seat.next[1] - found.latest <= SOON * scores.DAY:
        return seat.next[0].account
    if seat and seat.moves is not None and seat.moves > found.latest - STALE * scores.DAY:
        return f"move-{seat.moves}"
    return ""


def _heir(found: scores.Found, kept: Kept) -> dict | None:
    if not (who := heir(found)):
        return None
    moment = found.moment + (found.seat.block - found.block) * 12
    said = owner.moving if who.startswith("move-") else owner.coming
    return {"who": who, "since": kept.heirs[found.netuid][1], "said": said(found.seat, moment)}


def subnet(found: scores.Found, kept: Kept, today: int) -> dict:
    one, brief = found.main, scores.brief(found)
    past = [
        (day, *kept.days[day][found.netuid])
        for day in sorted(kept.days)
        if found.netuid in kept.days[day] and day > found.born // scores.DAY
    ]
    parts = [part for day, _, part in past if day > today - WEEK and part is not None]
    return {
        "netuid": found.netuid,
        "name": plain(found.name),
        "block": found.block,
        "moment": found.moment,
        "who": "single" if one.single and brief["who"] != "none" else brief["who"],
        "line": round(one.kappa, 4),
        "mechanisms": sum(some.part > 0 for some in found.rounds),
        "short": plain(short(one)),
        "told": scores.told(found),
        "otherwise": None if one.otherwise is None else round(one.otherwise, 4),
        "often": [sum(part >= scores.OTHERWISE for part in parts), len(parts)],
        "accounts": [
            {
                "name": plain(scores.called(some)),
                "address": some.address,
                "owner": some.mine,
                "share": round(some.share, 4),
                "lent": round(some.lent, 4),
                "own": round(some.own, 4),
                "counted": round(some.kept, 4),
                "scores": any(vote.scores for vote in one.voters if vote.uid in some.uids),
                "scored": found.block - some.scored,
            }
            for some in one.accounts[:_SHOWN]
        ],
        "more": max(0, len(one.accounts) - _SHOWN),
        "heir": _heir(found, kept),
        "changed": changed([(day, who) for day, who, _ in past], today, found.owner, kept.names),
        "spells": spells([(day, who) for day, who, _ in past], _who(one), found.owner, kept.names),
    }


def short_name(address: str, name: str) -> str:
    return name or f"{address[:6]}…{address[-4:]}"


def short(one: scores.Round) -> str:
    """One line for the list of all subnets. The number is the part of the scoring power, as the bar beside it."""
    if one.single and one.accounts:
        first = one.accounts[0]
        whose = "the owner's own" if first.mine else scores.called(first)
        return f"The owner chose that only the strongest validator counts: {whose}."
    if not one.paid or not one.accounts:
        return "No score counts yet."
    first = one.accounts[0]
    if one.decider is None:
        return f"It takes {one.needed} accounts together. The strongest has {first.share * 100:.0f} %."
    whose = "The owner" if first.mine else scores.called(first)
    if one.otherwise is None:
        others = "Nobody else gives a score."
    elif one.otherwise < scores.SAME:
        others = "The others would pay the same."
    else:
        part = "all" if one.otherwise > 0.995 else f"{one.otherwise * 100:.0f} %"
        others = f"The others would send {part} of the pay elsewhere."
    return f"{whose}, {first.share * 100:.0f} %. {others}"


def _called(who: str | None, owner: str, names: dict[str, str]) -> str:
    if not who:
        return "nobody alone" if who is None else "no score counted"
    return "the owner" if who == owner else short_name(who, names.get(who, ""))


def _first(who: str | None, owner: str, names: dict[str, str]) -> str:
    """The same where a sentence begins. A name stays as it was written."""
    said = _called(who, owner, names)
    return said if who and who != owner else f"{said[0].upper()}{said[1:]}"


def spells(
    past: list[tuple[int, str | None]], now: str | None, owner: str, names: dict[str, str]
) -> list[dict]:
    """The days in a row with the same answer. A day without a reading ends one, as nothing is known of it."""
    found = []
    numbered = [(day - at, day, who) for at, (day, who) in enumerate(past)]
    for (_, who), some in groupby(numbered, key=lambda one: (one[0], one[2])):
        days = [day for _, day, _ in some]
        kind = "several" if who is None else "none" if not who else "now" if who == now else "other"
        found.append({"first": days[0], "last": days[-1], "who": _first(who, owner, names), "kind": kind})
    return found


def changed(past: list[tuple[int, str | None]], today: int, owner: str, names: dict[str, str]) -> dict | None:
    """Another answer than in the week before, on two readings or more, and since a week at most."""
    now = past[-1][1]
    at = next((at for at in range(len(past) - 1, -1, -1) if past[at][1] != now), None)
    if at is None or len(past) - at - 1 < 2 or past[at + 1][0] <= today - WEEK:
        return None
    before = [who for _, who in past[max(0, at - WEEK + 1) : at + 1]]
    if now in before:
        return None  # it goes to and fro
    most = Counter(before).most_common(1)[0][0]
    first = "Nobody decides alone now" if now is None else "No score counts now" if not now else None
    if first is None:
        first = f"{_first(now, owner, names)} decides now"
    said = f"{first}. In the week before: {_called(most, owner, names)}."
    return {"day": past[at + 1][0], "said": plain(said)}


def feed(found: dict) -> str:
    """One entry for each change. It keeps its id from one refresh to the next."""
    top = ElementTree.Element("feed", xmlns="http://www.w3.org/2005/Atom")

    def add(parent: ElementTree.Element, tag: str, text: str = "", **marks: str) -> ElementTree.Element:
        one = ElementTree.SubElement(parent, tag, marks)
        one.text = text or None
        return one

    def stamp(moment: float) -> str:
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(moment))

    add(top, "title", "Bittensor subnets: who decides what the miners are paid")
    add(top, "id", f"{PAGE}validators.xml")
    add(top, "updated", stamp(found["moment"]))
    add(top, "link", rel="self", href=f"{PAGE}validators.xml")
    add(top, "link", href=f"{PAGE}validators.html")
    add(add(top, "author"), "name", "Subnet Launch Readiness Auditor")
    news = [one for one in found["subnets"] if one["changed"]]
    for one in sorted(news, key=lambda one: (-one["changed"]["day"], one["netuid"])):
        entry, number, day = add(top, "entry"), one["netuid"], one["changed"]["day"]
        what = {"several": "nobody decides alone any more", "none": "no score counts any more"}
        what = what.get(one["who"], "another account decides")
        about = "" if one["who"] == "none" else " what the miners are paid"
        add(entry, "title", f"Subnet {number}, {one['name']}: {what}{about}")
        add(entry, "id", f"{PAGE}validators.html#subnet-{number}-day-{day}")
        add(entry, "updated", stamp(found["moment"] - (found["block"] - day * scores.DAY) * 12))
        add(entry, "link", href=f"{PAGE}validators.html?subnets={number}")
        add(entry, "summary", f"{one['changed']['said']} {one['told']['decides']} {NOTE}")
    for one in sorted(
        (one for one in found["subnets"] if one["heir"]), key=lambda one: -one["heir"]["since"]
    ):
        entry, number = add(top, "entry"), one["netuid"]
        move = one["heir"]["who"].startswith("move-")
        what = (
            "its owner has announced to move to another account"
            if move
            else "it is about to get another owner"
        )
        add(entry, "title", f"Subnet {number}, {one['name']}: {what}")
        add(entry, "id", f"{PAGE}validators.html#subnet-{number}-owner-{one['heir']['who']}")
        add(
            entry,
            "updated",
            stamp(found["moment"] - (found["block"] - one["heir"]["since"] * scores.DAY) * 12),
        )
        add(entry, "link", href=f"{PAGE}validators.html?subnets={number}")
        add(entry, "summary", f"{one['heir']['said']} {one['told']['seat']}")
    ElementTree.indent(top)
    return ElementTree.tostring(top, encoding="unicode", xml_declaration=True) + "\n"


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("out", type=Path, help="folder of the page")
    parser.add_argument("--only", type=int, nargs="+", default=[], metavar="NETUID")
    parser.add_argument(
        "--day-before",
        action="store_true",
        help="read nothing but the newest day of the last week that is missing, for the next time",
    )
    given = parser.parse_args(arguments)
    place = given.out / "votes.json"
    kept = brought()  # what was corrected here later wins over what the page has kept
    kept.add(Kept(place.read_text(encoding="utf-8") if place.is_file() else ""))
    ask = node(scores.HISTORY)
    if given.day_before:
        fill(ask, kept, json.loads((given.out / "validators.json").read_text(encoding="utf-8"))["last"])
        place.write_text(kept.text(), encoding="utf-8")
        return 0
    found = gather(ask, given.only, kept, node("finney"))
    given.out.mkdir(parents=True, exist_ok=True)
    place.write_text(kept.text(), encoding="utf-8")
    (given.out / "validators.json").write_text(json.dumps(found, separators=(",", ":")), encoding="utf-8")
    (given.out / "validators.xml").write_text(feed(found), encoding="utf-8")
    print(
        f"block {found['block']:,}: {len(found['subnets'])} subnets; the pay worked out here is what the chain wrote "
        f"down for {found['same']} of {found['compared']} mechanisms"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
