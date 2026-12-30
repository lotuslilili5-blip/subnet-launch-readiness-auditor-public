"""subnet-auditor update REPOSITORY --from OLD [--to NEW] [--netuid N]"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from auditor.chain import ChainError, node, plain
from auditor.invocation import started_as
from auditor.remote import is_url
from auditor.update import leaflet, receipt, show, versions

HOLD = {"code": (leaflet.CHANGED, leaflet.LOOK), "look": (leaflet.LOOK,), "stop": ()}


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog=f"{started_as()} update",
        description="What an update does to whoever runs the repository: what the authors say, what the code does, "
        "and with --netuid what the chain showed afterwards. Nothing of the repository is run.",
        epilog="Exit code: 0 go on, 1 held for a person to look, 2 stop, 3 a requested source could not be read.",
    )
    parser.add_argument("repository", help="local path, or https://github.com/<owner>/<repo>")
    since = parser.add_mutually_exclusive_group(required=True)
    since.add_argument("--from", dest="old", metavar="OLD", help="the version you run")
    since.add_argument("--days", type=_days, metavar="N", help="or: the version of N days ago")
    parser.add_argument(
        "--to", dest="new", default="HEAD", metavar="NEW", help="the version offered (default HEAD)"
    )
    parser.add_argument(
        "--netuid", type=int, metavar="N", help="add how the rewards of subnet N moved after the update"
    )
    parser.add_argument(
        "--network",
        default=receipt.HISTORY,
        metavar="NODE",
        help="with --netuid: a node that keeps the history",
    )
    parser.add_argument(
        "--hold",
        choices=HOLD,
        default="look",
        help="where to exit with 1 or 2, so that nothing after && happens: at every change of code, at LOOK FIRST "
        "(the default) or only at STOP",
    )
    parser.add_argument("--all", action="store_true", help="show every line, however long the page gets")
    parser.add_argument("--json", action="store_true", help="emit JSON instead of Markdown")
    given = parser.parse_args(argv)
    found, moment = compare(given.repository, given.old, given.new, given.days)
    paid = None
    failure = None
    if given.netuid is not None:
        try:
            paid = receipt.read(node(given.network), given.netuid, moment)
        except ChainError as error:
            failure = plain(str(error))
            print(f"error: {failure}", file=sys.stderr)
    if given.json:
        report = show.to_dict(found)
        if failure is not None:
            report.update(receipt=None, receipt_error={"netuid": given.netuid, "message": failure}, exit_code=3)
        elif paid is not None:
            report["receipt"] = receipt.to_dict(paid)
        print(json.dumps(report, indent=2))
    else:
        if failure is not None:
            print(receipt.unavailable(given.netuid))
        print(show.to_markdown(found, given.all), end="")
        if paid is not None:
            print("\n" + receipt.to_markdown(paid), end="")
    if failure is not None:
        return 3
    return 2 if found.verdict == leaflet.STOP else int(found.verdict in HOLD[given.hold])


def compare(repository: str, old: str | None, new: str, days: int | None) -> tuple[leaflet.Leaflet, int]:
    """The leaflet from ``old``, or from the version of ``days`` ago, to ``new``, and when ``new`` was committed."""
    if is_url(repository):
        with versions.fetched(repository, old or "", new, days or 0) as (root, old, new, history):
            found = leaflet.read(root, old, new, target=repository, history=history)
            return found, versions.committed(root, new)
    root = Path(repository)
    new = versions.commit(root, new)
    return leaflet.read(root, old or versions.before(root, new, days or 0), new), versions.committed(
        root, new
    )


def _days(text: str) -> int:
    if not text.isdigit() or not 1 <= int(text) <= 3650:
        raise argparse.ArgumentTypeError("a number of days, 1 or more")
    return int(text)
