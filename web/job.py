"""What the web page shows about one repository.

It runs in the browser, in Pyodide, with this tool as it is: the page has no second
implementation of anything. The repository's files are read and none of them is run.
"""

from __future__ import annotations

import datetime
import io
import json
import os
import re
import stat
import zipfile
from bisect import bisect_right
from collections import defaultdict
from collections.abc import Callable, Sequence
from pathlib import Path, PurePosixPath

from auditor.audit import run_audit
from auditor import why
from auditor.chain import NETWORKS, ChainError, Subnet, question, result_of, results_of
from auditor.files import SKIP_DIRS, SKIP_NAMES, SKIP_SUFFIXES
from auditor.launch import board_of, look, repository_of, to_dict as board_to_dict
from auditor.migrate.apply import ApplyResult, apply_repo
from auditor.migrate.deps import LOCK_TOOLS
from auditor.migrate.edits import Source, unified_diff
from auditor.migrate.lookup import look_up, to_text
from auditor.migrate.report import apply_to_dict
from auditor.migrate.scan import Finding, load_sdk
from auditor.model import AuditError
from auditor.report import to_dict

GATE = 80.0  # the score that the audit's own command and action ask for
TOGETHER = 8  # the most questions in one request to the chain
STEPS = 5  # payouts that are looked at between two: every one is a few questions more
WIDTH = 120  # columns of a file's outline
ALL = 80_000_000  # bytes to read that fit into a browser tab
_HUNK = re.compile(r"@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@")


def subnet(netuid: int, send: Callable[[str, str], str], network: str = "finney") -> str:
    """What the network says about one subnet, with ``named``: the repository on GitHub that it names, or "".

    ``send`` posts a text to an address and gives the answer's text: Python in a browser has no network of its own.
    """

    def ask(method: str, params: list) -> object:
        try:
            text = send(NETWORKS[network], question(method, params))
        except Exception:  # noqa: BLE001 - whatever the browser says, the chain did not answer
            raise ChainError("the chain could not be reached: nothing about it was checked") from None
        return result_of(text)

    try:
        found = look(ask, netuid, network)
    except ChainError as error:
        text = str(error)
        raise Refused(f"{text[0].upper()}{text[1:]}.") from None
    if not found.exists:
        if network == "test":
            raise Refused(f"There is no subnet {netuid} on the test network.")
        raise Refused(
            f"There is no subnet {netuid} on the main network. If it is on the test network, choose that beside "
            "the number."
        )
    try:
        named = repository_of(found).removeprefix("https://github.com/")
    except AuditError:
        named = ""
    return json.dumps({**found.to_dict(), "named": named})


class Asking:
    """``ask`` for a browser. It has no threads, so questions that do not wait for each other go out in one request."""

    def __init__(self, send: Callable[[str, str], str], address: str) -> None:
        self.send, self.address = send, address

    def __call__(self, method: str, params: list) -> object:
        return self.many([(method, params)])[0]

    def many(self, asked: Sequence[tuple[str, list]]) -> list[object]:
        found: list[object] = []
        for first in range(0, len(asked), TOGETHER):
            some = [question(*one, number) for number, one in enumerate(asked[first : first + TOGETHER])]
            try:
                text = self.send(self.address, f"[{','.join(some)}]")
            except Exception:  # noqa: BLE001 - whatever the browser says, the chain did not answer
                raise ChainError(
                    "the chain could not be reached, or its public node wants a rest: it takes about a hundred "
                    "questions in a minute from one address. Wait a minute, then ask again"
                ) from None
            found += results_of(text, len(some))
        return found


def pay(asked: str, send: Callable[[str, str], str]) -> str:
    """Why the pay of a miner changed. ``asked`` has netuid and who, and days, or the blocks first and last."""
    given = json.loads(asked)
    try:
        found = why.look(
            Asking(send, NETWORKS["test"] if given["network"] == "test" else why.HISTORY),
            given["netuid"],
            given["who"],
            given["network"],
            given["days"],
            given["first"],
            given["last"],
            steps=STEPS,
        )
    except ChainError as error:
        text = str(error)
        raise Refused(f"{text[0].upper()}{text[1:]}.") from None
    return json.dumps(why.as_data(found))


def explain(asked: str) -> str:
    """What the name, or the error message, that somebody typed is about: its lines, as `migrate lookup` prints them."""
    return json.dumps(to_text(look_up(load_sdk(), asked)).splitlines())


def check(
    folder: str | Path, say: Callable[[str], object] = lambda step: None, chain: str = "", address: str = ""
) -> dict:
    """The migration and the launch audit of ``folder``; ``say`` hears each step's name before it starts.

    ``chain`` is an answer of ``subnet``, to hold the code against; ``address`` is the repository's on GitHub.
    """
    root = Path(folder)
    say("migration")
    plan = apply_repo(root, adapter=True)
    changes = apply_to_dict(plan)
    say("audit")
    report = run_audit(root, GATE)
    audit = to_dict(report)
    board = None
    if chain:
        told = {key: value for key, value in json.loads(chain).items() if key != "named"}
        board = board_to_dict(
            board_of(report, plan.before, Subnet.from_dict(told), target=address or root.name)
        )
    return {
        "board": board,
        "sdk_from": plan.before.sdk_from,
        "sdk_to": plan.before.sdk_to,
        "scanned": plan.before.files_scanned,
        "summary": changes["summary"],
        "files": _files(root, plan),
        "change": _change(plan),
        "patch": plan.diff(),
        "notes": _notes(plan, changes),
        "audit": {
            key: audit[key] for key in ("percent", "threshold", "exit_code", "hard_fail_reasons", "checks")
        },
    }


def answer(folder: str | Path, say: Callable[[str], object], chain: str = "", address: str = "") -> str:
    """``check`` as text, which goes from Python to the page in one piece."""
    return json.dumps(check(folder, say, chain, address), ensure_ascii=False)


class Refused(Exception):
    """What the reader can do something about: the page shows the message as it is."""


def is_read(name: str) -> bool:
    """Whether this tool looks into a file; of the others only the name matters, because a link may lead there."""
    path = PurePosixPath(name)
    if any(one in SKIP_DIRS or one.endswith(".egg-info") for one in path.parts[:-1]):
        return False
    return path.name.lower() in LOCK_TOOLS or not (
        path.name in SKIP_NAMES or path.suffix.lower() in SKIP_SUFFIXES
    )


def unzip(data: bytes, folder: str | Path) -> Path:
    """Open a repository that was packed, and say where it stands: GitHub packs everything into one folder."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise Refused("That file is not a zip.") from None
    entries = [
        one
        for one in archive.infolist()
        if not one.is_dir() and not {"..", "/"} & set(PurePosixPath(one.filename).parts)
    ]
    if not entries:
        raise Refused("That zip has no files.")
    if sum(one.file_size for one in entries if is_read(one.filename)) > ALL:
        raise Refused(f"That zip is too large for a browser tab: more than {ALL // 1_000_000} MB to read.")
    if any(one.flag_bits & 1 for one in entries):
        raise Refused("That zip is locked with a password. Pack the repository without one.")
    for one in entries:
        path = Path(folder, one.filename)
        path.parent.mkdir(parents=True, exist_ok=True)
        if stat.S_ISLNK(one.external_attr >> 16):
            path.symlink_to(archive.read(one).decode())
            continue
        path.write_bytes(archive.read(one) if is_read(one.filename) else b"")
        time = datetime.datetime(*one.date_time).timestamp()
        os.utime(path, (time, time))
    tops = {PurePosixPath(one.filename).parts[0] for one in entries}
    inside = len(tops) == 1 and all("/" in one.filename for one in entries)
    return Path(folder, *tops) if inside else Path(folder)


def _files(root: Path, plan: ApplyResult) -> list[dict]:
    """Every file with breaking places, each ``fixed`` by the patch or ``left`` for the owner.

    All lines are those of the owner's file, not of the changed one.
    """
    was = {
        change.path: _old_line(
            unified_diff(
                change.path, Source.from_bytes(change.original).text, Source.from_bytes(change.updated).text
            )
        )
        for change in plan.changed
    }
    before: dict[str, list[Finding]] = defaultdict(list)
    for finding in plan.before.findings:
        before[finding.path].append(finding)
    places: dict[str, list[dict]] = defaultdict(list)
    waiting = [(finding, was.get(finding.path, int)(finding.line)) for finding in plan.remaining]
    for at_its_line in (True, False):  # a name of a long import can come to stand at another line
        unknown = []
        for finding, line in waiting:
            mine = before[finding.path]
            like = [
                one for one in mine if (one.line == line if at_its_line else one.message == finding.message)
            ]
            if like:
                same = min(like, key=lambda one: (one.message != finding.message, abs(one.line - line)))
                mine.remove(same)
                places[finding.path].append(_place(finding, same.line, same.col, same.code, "left"))
            else:
                unknown.append((finding, line))
        waiting = unknown
    for finding, line in waiting:
        places[finding.path].append(_place(finding, line, finding.col, finding.code, "left"))
    for path, repaired in before.items():
        places[path] += [_place(one, one.line, one.col, one.code, "fixed") for one in repaired]
    return [
        {
            "path": path,
            "lines": len(outline := _outline(root / path)) // 2,
            "outline": outline,
            "places": sorted(found, key=lambda one: (one["line"], one["col"])),
        }
        for path, found in sorted(places.items())
    ]


def _place(finding: Finding, line: int, col: int, code: str, state: str) -> dict:
    return {
        "line": line,
        "col": col,
        "rule": finding.rule,
        "code": code,
        "why": finding.message,
        "do": finding.suggestion,
        "tests": finding.in_tests,
        "state": state,
    }


def _outline(path: Path) -> list[int]:
    """The shape of a file: for each line the columns where its text begins and ends."""
    text = path.read_text(encoding="utf-8", errors="replace")
    outline: list[int] = []
    for line in text.removesuffix("\n").split("\n"):
        line = line.rstrip().expandtabs(4)[:WIDTH]
        outline += [len(line) - len(line.lstrip()), len(line)]
    return outline


def _old_line(diff: str) -> Callable[[int], int]:
    """From a line of the changed file to the line it had before, or for a new line to the one it stands for."""
    written: dict[int, int] = {}
    moved = [(1, 0)]  # from this line of the changed file on, lines stand so many lines lower than before
    old = new = first = 0
    for line in diff.split("\n"):
        if start := _HUNK.match(line):
            old, new = int(start[1]), int(start[2])
            first = old
        elif new and line[:1] == "-":
            old += 1
        elif new and line[:1] == "+":
            written[new] = first
            new += 1
        elif new and line[:1] == " ":
            old, new = old + 1, new + 1
            first = old
        if moved[-1][1] != new - old:
            moved.append((new, new - old))

    def before(line: int) -> int:
        return written.get(line) or line - moved[bisect_right(moved, line, key=lambda one: one[0]) - 1][1]

    return before


def _change(plan: ApplyResult) -> dict:
    """The size of the patch in the owner's files, and the files that it adds."""
    lines = plan.diff(copies=False).splitlines()
    copies = [copy.path for copy in plan.adapter.copies if not copy.restored] if plan.adapter else []
    return {
        "files": len(plan.changed),
        "added": sum(line.startswith("+") and not line.startswith("+++ ") for line in lines),
        "removed": sum(line.startswith("-") and not line.startswith("--- ") for line in lines),
        "new": sorted(copies),
    }


def _notes(plan: ApplyResult, told: dict) -> list[dict]:
    """What to look at besides the places: a line number of 0 means the file as a whole."""
    adapter = told["adapter"] or {"problems": [], "notes": []}
    notes = [*adapter["problems"], *adapter["notes"], *told["follow_up"]]
    notes += [
        {
            "path": item["path"],
            "line": 0,
            "message": f"Add by hand, because {item['reason']}: "
            + ", ".join(need["requirement"] for need in item["requirements"]),
        }
        for item in told["requirements_by_hand"]
    ]
    notes += [{"path": one.path, "line": one.line, "message": one.message} for one in plan.before.unparseable]
    notes += [
        {"path": path, "line": 0, "message": "Not read: a copy of somebody else's code."}
        for path in plan.before.skipped
    ]
    return [{"path": one["path"], "line": one["line"], "message": one["message"]} for one in notes]
