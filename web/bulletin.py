"""The data of the public bulletin: which part of its miners' rewards each subnet holds back, and what its public code did.

    python3 web/bulletin.py OUT [--only NETUID ...]

It writes OUT/bulletin.json for bulletin.html, OUT/bulletin.xml, a feed with every change that lasts, and
OUT/timeline/NETUID.json with the last 90 days of each subnet. OUT/past.json holds what was read of the chain's past:
put the last one there, and it is not read again. The chain is only read, and nothing from a repository is run. It
needs git and the network, no key and no bittensor.
"""

from __future__ import annotations

import argparse
import gzip
import json
import sys
import time
import xml.etree.ElementTree as ElementTree
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from dataclasses import asdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from auditor.chain import ChainError, node, plain  # noqa: E402
from auditor.launch import _slug  # noqa: E402
from auditor.model import AuditError  # noqa: E402
from auditor.update import leaflet, show, timeline, versions, watch  # noqa: E402
from auditor.update.memory import Memory  # noqa: E402
from auditor.update.receipt import HISTORY  # noqa: E402
from auditor.update.rewards import CALL, part, words  # noqa: E402

SCHEMA = "slra-bulletin/1"
BROUGHT = Path(__file__).with_name("past.json.gz")
DAYS = 9  # of code: the week that is watched, and the two days before it
LEFT_OUT = (44, 80, 114)  # connected with the contest that this tool takes part in; the page says so
PAGE = "https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/"
LOOK_UP = 6  # blocks of older steps with each reading: a node gives out only so much of the past at once
_LINES = 8  # of one section
_SAID = 6  # commit messages


def gather(ask, only: list[int], memory: Memory | None = None, workers: int = 4) -> dict:
    seen = watch.read(ask, only, memory)
    shown = [one for one in seen.subnets if one.netuid not in LEFT_OUT]
    where = {one.netuid: address(one.repository) for one in shown}
    urls = sorted({url for url in where.values() if url})
    if workers:
        with ProcessPoolExecutor(workers) as pool:
            read = dict(zip(urls, pool.map(code, urls)))
    else:
        read = {url: code(url) for url in urls}
    return {
        "schema": SCHEMA,
        "block": seen.block,
        "moment": seen.moment,
        "moments": seen.moments,
        "days": DAYS,
        "left_out": len(seen.subnets) - len(shown),
        "subnets": [
            {
                "netuid": one.netuid,
                "name": plain(one.name),
                "repository": where[one.netuid],
                "now": one.now,
                "day": one.day,
                "low": one.low,
                "high": one.high,
                "change": watch.change(one),
                "turned": one.turned and asdict(one.turned),
                "recut": one.recut
                and asdict(one.recut),  # its owner's split of all rewards a week ago and now
                "cut": _cut(one),
                "paid": one.paid and asdict(one.paid),  # what becomes of all its rewards; null: it pays none
                "words": words(one.paid),
                "shares": [None if share is None else round(share, 4) for share in one.shares],
                "code": read.get(where[one.netuid] or ""),
            }
            for one in shown
        ],
    }


def _cut(one: watch.Subnet) -> str:
    said = watch.recut(one)
    return f"{said[0].upper()}{said[1:]} {CALL}" if said else ""


def address(written: str) -> str | None:
    slug = _slug(written)
    return f"https://github.com/{slug}" if slug else None


def code(url: str) -> dict:
    """The last days of a repository's main branch, in the words of the leaflet."""
    try:
        with versions.fetched(url, "", "HEAD", DAYS) as (root, old, new, history):
            if old == new:
                return {"commits": 0}
            found = leaflet.read(root, old, new, target=url, history=history)
    except AuditError:
        return {"unread": True}
    sections = [
        {
            "title": title,
            "lines": [{"text": line.text, "told": line.told} for line in lines[:_LINES]],
            "more": max(0, len(lines) - _LINES),
        }
        for title, lines in show.sections(found)
    ]
    return {
        "commits": found.words.commits,
        "files": found.changed,
        "weighty": show.weighty(found),
        "compare": f"{url}/compare/{old}...{new}",
        "said": list(found.words.said[:_SAID]),
        "sections": sections,
    }


def timelines(
    ask, shown: list[int], memory: Memory, most: int = LOOK_UP, workers: int = 6
) -> dict[int, dict]:
    """The last 90 days of each subnet, beside the commits of its repository."""
    with watch.reading(memory):
        past = watch.past(ask, timeline.DAYS, memory)
        there = [one for one in shown if one in past.known]
        timeline.look_up(ask, past, memory, there, most)
        found = [timeline.moved(ask, past, one, memory, look_up=False) for one in there]
    with ThreadPoolExecutor(workers) as pool:
        return {one.netuid: _page(one) for one in pool.map(timeline.with_code, found)}


def _page(found: timeline.Timeline) -> dict:
    """With the sentences of the command, so that the page does not say it in another way."""
    told = {"schema": timeline.SCHEMA, **asdict(found)}
    # the last one of the moments, what is for folders, and what is for those who use this page's own copy
    del told["moment"], told["branch"], told["origin"]
    told["now"], told["since"] = timeline.state(found)
    told["about"], told["words"] = timeline.about_code(found), words(found.paid)
    for one, step in zip(told["steps"], found.steps):
        one["from"], one["to"] = timeline.ends(step)
        one["around"], one["listed"] = timeline.around(step), timeline.listed(step)
    told["shares"] = [None if share is None else round(share, 4) for share in found.shares]
    told["commits"] = [[one.moment, int(one.speaks), one.said[:100]] for one in found.commits]
    return told


def write(found: dict, out: Path, months: dict[int, dict] | None = None) -> None:
    (out / "timeline").mkdir(parents=True, exist_ok=True)
    for netuid, one in (months or {}).items():
        text = json.dumps(one, separators=(",", ":"))
        (out / "timeline" / f"{netuid}.json").write_text(text, encoding="utf-8")
    (out / "bulletin.json").write_text(json.dumps(found, separators=(",", ":")), encoding="utf-8")
    (out / "bulletin.xml").write_text(feed(found), encoding="utf-8")


def feed(found: dict) -> str:
    """One entry for each change of the last week, in what is held back or in the owner's split of all rewards. The same
    change keeps its id from one bulletin to the next."""
    top = ElementTree.Element("feed", xmlns="http://www.w3.org/2005/Atom")

    def add(parent: ElementTree.Element, tag: str, text: str = "", **marks: str) -> ElementTree.Element:
        one = ElementTree.SubElement(parent, tag, marks)
        one.text = text or None
        return one

    add(top, "title", "Bittensor subnets: miners' rewards that are held back")
    add(top, "id", f"{PAGE}bulletin.xml")
    add(top, "updated", _stamp(found["moment"]))
    add(top, "link", rel="self", href=f"{PAGE}bulletin.xml")
    add(top, "link", href=f"{PAGE}bulletin.html")
    add(add(top, "author"), "name", "Subnet Launch Readiness Auditor")
    entries = []  # when, what it is known by, its title, and what comes first in its text
    for one in found["subnets"]:
        turn, cut, name = one["turned"], one["recut"], f"Subnet {one['netuid']}, {one['name']}"
        if turn:
            was, since = part(one["low"] if one["change"] < 0 else one["high"]), watch.when(turn["moment"])
            entries.append((turn["moment"], one, f"block-{turn['block']}", f"{name}: {part(one['day'])} held back, before {was}",
                            f"Since block {turn['block']:,}, {since}. "))  # fmt: skip
        if cut and not (turn and turn["split"] and cut["earliest"] <= turn["moment"] <= cut["moment"]):
            old, new = (part(cut[one]["miners"]) for one in ("before", "after"))
            miners = "" if old == new else f", miners from {old} to {new}"
            title = f"{name}: its owner changed the split of all rewards{miners}"
            entries.append((cut["moment"], one, f"split-{cut['earliest']}", title, ""))
    for moment, one, known, title, first in sorted(entries, key=lambda one: -one[0]):
        entry = add(top, "entry")
        add(entry, "title", title)
        add(entry, "id", f"{PAGE}bulletin.html#subnet-{one['netuid']}-{known}")
        add(entry, "updated", _stamp(moment))
        add(entry, "link", href=f"{PAGE}bulletin.html?subnets={one['netuid']}")
        said = f"{first}Of all its rewards now: {one['words']}. {one['cut']}".rstrip()
        add(entry, "summary", f"{said} {watch.NOTE}")
    ElementTree.indent(top)
    return ElementTree.tostring(top, encoding="unicode", xml_declaration=True) + "\n"


def _stamp(moment: int) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(moment))


def remembered(place: Path) -> Memory:
    """What this page read before, and under it what the repository brings along."""
    memory = Memory(place)
    brought = Memory(text=gzip.decompress(BROUGHT.read_bytes()).decode())
    memory.blocks, memory.turns = brought.blocks | memory.blocks, brought.turns | memory.turns
    return memory


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("out", type=Path, help="folder of the page")
    parser.add_argument("--only", type=int, nargs="+", default=[], metavar="NETUID")
    given = parser.parse_args(arguments)
    ask, memory = node(HISTORY), remembered(given.out / "past.json")
    found = gather(ask, given.only, memory)
    try:
        months = timelines(ask, [one["netuid"] for one in found["subnets"]], memory)
    except ChainError as error:
        months = {}  # the page then draws the four weeks of the bulletin
        print(f"no timelines this time: {error}")
    write(found, given.out, months)
    unread = sum(bool((one["code"] or {}).get("unread")) for one in found["subnets"])
    print(
        f"block {found['block']:,}: {len(found['subnets'])} subnets, {unread} repositories could not be read"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
