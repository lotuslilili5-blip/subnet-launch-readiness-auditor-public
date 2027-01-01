"""The data of the public page about rules: how every subnet has set them, and what was changed in the last 90 days.

    python3 web/rules.py OUT

It writes OUT/rules.json for rules.html, and OUT/rules.xml, a feed of the changes. OUT/rules-kept.json holds the changes
that are known and the block up to which: put the last one there, and it goes on from it.
The chain is only read. It needs the network, no key and no bittensor.
"""

from __future__ import annotations

import argparse
import gzip
import json
import sys
import time
import xml.etree.ElementTree as ElementTree
from itertools import groupby
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "web")]

from bulletin import LEFT_OUT, PAGE  # noqa: E402

from auditor import rulebook, scores  # noqa: E402
from auditor.accounts import number_in  # noqa: E402
from auditor.chain import node, plain  # noqa: E402
from auditor.rulebook import RULES, Change, born, common, note, read, said  # noqa: E402
from auditor.scores import DAY  # noqa: E402

SCHEMA = "slra-rules-page/1"
KEPT = "slra-rules-kept/1"
BROUGHT = Path(__file__).with_name("rules.json.gz")
ITEMS = [rule.item for rule in RULES]
DAYS = 90
FEED = 30  # days
NOTE = (
    "The chain does not say why, or who asked for it. Most rules can be set by the owner, all by the network."
)


class Kept:
    """The changes from the block ``first`` to the block ``block``; nothing is known if that is 0."""

    def __init__(self, text: str = "") -> None:
        self.first = self.block = 0
        self.changes: list[Change] = []
        try:
            told = json.loads(text)
            if (
                told["schema"] == KEPT and told["rules"] == ITEMS
            ):  # of a rule that came later nothing is known
                self.changes = [_change(some) for some in told["changes"]]
                self.first, self.block = int(told["first"]), int(told["block"])
        except (ValueError, TypeError, KeyError):
            pass

    def text(self) -> str:
        changes = [
            [
                one.netuid,
                one.item,
                one.block,
                one.moment,
                *(raw and raw.hex() for raw in (one.before, one.after)),
            ]
            for one in self.changes
        ]
        told = {"schema": KEPT, "rules": ITEMS, "first": self.first, "block": self.block, "changes": changes}
        return json.dumps(told, separators=(",", ":"))


def _change(told: list) -> Change:
    netuid, item, block, moment, before, after = told
    raw = [None if one is None else bytes.fromhex(one) for one in (before, after)]
    change = Change(int(netuid), str(item), int(block), int(moment), *raw)
    assert change.rule
    return change


def brought() -> Kept:
    """What the repository brings along: the days before the page was there."""
    return Kept(gzip.decompress(BROUGHT.read_bytes()).decode())


def gather(ask, kept: Kept) -> dict:
    """The page's data; ``kept`` then knows what was changed up to now."""
    with scores._readable():
        block, head = scores._until(ask, None)
        every = scores.numbers(ask, head)
        books = rulebook.book(ask, every, head)
        names = rulebook.names(ask, every, head)
        moment = number_in(rulebook._values(ask, [rulebook.TIME_KEY], head)[rulebook.TIME_KEY], 8) // 1000
        first = max(kept.first, block - DAYS * DAY)
        if block > kept.block:
            kept.changes = rulebook.history(ask, every, max(kept.block, first), block, books) + kept.changes
    kept.block, kept.first = max(block, kept.block), first
    began = {netuid: born(some) for netuid, some in books.items()}
    # a number can be given to another subnet, which has nothing to do with what was changed before
    shown = {netuid: some for netuid, some in books.items() if netuid not in LEFT_OUT}
    kept.changes = [
        one
        for one in kept.changes
        if one.netuid in shown and one.block > max(kept.first, began[one.netuid]) and one.readable
    ]
    values = [common(rule, shown) for rule in RULES]
    places = [{words: place for place, (words, _) in enumerate(some)} for some in values]
    number = {rule.item: place for place, rule in enumerate(RULES)}
    return {
        "schema": SCHEMA,
        "block": block,
        "moment": moment,
        "first": kept.first,
        "left_out": len(books) - len(shown),
        "rules": [
            {
                "item": rule.item,
                "name": rule.name,
                "means": rule.means,
                "for": rule.whom,
                "root": rule.root,
                "values": some,
            }
            for rule, some in zip(RULES, values, strict=True)
        ],
        "subnets": [
            {
                "netuid": netuid,
                "name": plain(names[netuid]),
                "began": began[netuid],
                "here": [
                    place[said(rule, read(rule, some[rule.item]))]
                    for rule, place in zip(RULES, places, strict=True)
                ],
            }
            for netuid, some in sorted(shown.items())
        ],
        "changes": [
            {
                "netuid": one.netuid,
                "rule": number[one.item],
                "block": one.block,
                "moment": one.moment,
                "before": one.said[0],
                "after": one.said[1],
                **({"moved": one.moved} if one.moved[0][0] else {}),
                **({"note": said_too} if (said_too := note(one, kept.changes)) else {}),
            }
            for one in kept.changes
        ],
    }


def _moved(one: dict) -> str:
    parts = one.get("moved") or [("", one["before"], one["after"])]
    return ", ".join(f"{part} {old} → {new}".strip() for part, old, new in parts)


def feed(found: dict) -> str:
    """One entry for each subnet and block with changes. Once it is there it stays as it is."""
    top = ElementTree.Element("feed", xmlns="http://www.w3.org/2005/Atom")

    def add(parent: ElementTree.Element, tag: str, text: str = "", **marks: str) -> ElementTree.Element:
        one = ElementTree.SubElement(parent, tag, marks)
        one.text = text or None
        return one

    def stamp(moment: float) -> str:
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(moment))

    add(top, "title", "Bittensor subnets: rules that were changed")
    add(top, "id", f"{PAGE}rules.xml")
    add(top, "updated", stamp(found["moment"]))
    add(top, "link", rel="self", href=f"{PAGE}rules.xml")
    add(top, "link", href=f"{PAGE}rules.html")
    add(add(top, "author"), "name", "Subnet Launch Readiness Auditor")
    names = {one["netuid"]: one["name"] for one in found["subnets"]}
    news = [one for one in found["changes"] if one["block"] > found["block"] - FEED * DAY]
    place = lambda one: (-one["block"], one["netuid"])  # noqa: E731
    for (block, number), some in groupby(sorted(news, key=place), key=place):
        entry, some = add(top, "entry"), list(some)
        what = f"{len(some)} rule{'' if len(some) == 1 else 's'} changed"
        add(entry, "title", f"Subnet {number}, {names[number] or 'without a name'}: {what}")
        add(entry, "id", f"{PAGE}rules.html#subnet-{number}-block-{-block}")
        add(entry, "updated", stamp(some[0]["moment"]))
        add(entry, "link", href=f"{PAGE}rules.html?subnets={number}")
        lines = [
            f"{found['rules'][one['rule']]['name']}: {_moved(one)}{' (' + one['note'] + ')' if 'note' in one else ''}."
            for one in some
        ]
        add(entry, "summary", " ".join([*lines, NOTE]))
    ElementTree.indent(top)
    return ElementTree.tostring(top, encoding="unicode", xml_declaration=True) + "\n"


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("out", type=Path, help="folder of the page")
    given = parser.parse_args(arguments)
    place = given.out / "rules-kept.json"
    last = Kept(place.read_text(encoding="utf-8") if place.is_file() else "")
    kept = max(brought(), last, key=lambda one: one.block)
    found = gather(node(scores.HISTORY), kept)
    given.out.mkdir(parents=True, exist_ok=True)
    place.write_text(kept.text(), encoding="utf-8")
    (given.out / "rules.json").write_text(json.dumps(found, separators=(",", ":")), encoding="utf-8")
    (given.out / "rules.xml").write_text(feed(found), encoding="utf-8")
    print(
        f"block {found['block']:,}: {len(RULES)} rules on {len(found['subnets'])} subnets, "
        f"{len(found['changes'])} changes since block {found['first']:,}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
