"""How far are the subnets of the main network from bittensor 11? Every subnet, in totals, without names.

    python3 examples/census/census.py [--update] [--details FILE] [--only NETUID ...]

The list comes from the chain: each subnet's owner can write a repository there. Each public one is cloned into a
folder that is deleted again, and read. Nothing from it is installed, imported or run. The report holds totals only,
and so does what this script prints. `--details` writes the numbers of each repository to a file of your own.

It needs git and the network, no key and no bittensor. A repository that cannot be read is counted as that.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from auditor.files import AuditError  # noqa: E402
from auditor.chain import ChainError, Subnet, node, read_subnet  # noqa: E402
from auditor.migrate.deps import generation  # noqa: E402
from auditor.launch import OK, STOP, join, repository_of  # noqa: E402
from auditor.remote import cloned_repo  # noqa: E402

SCHEMA = "slra-census/1"
REPORT = ROOT / "demo-reports" / "census.json"
LAST = 1024  # no network has as many subnets
AT_ONCE = 3
SECONDS = 600  # for one command on one repository
UNREADABLE = "cannot be cloned"


# ---- The chain


def patient(ask, minutes: int = 6):
    """A public node lets nobody ask this much at once, so wait a minute whenever it says so."""

    def asked(method: str, params: list) -> object:
        for _ in range(minutes):
            try:
                return ask(method, params)
            except ChainError as error:
                say(f"waiting a minute: {error}")
                time.sleep(60)
        return ask(method, params)

    return asked


def subnets(ask, only: list[int]) -> list[Subnet]:
    """Every subnet but the root network, all at one block."""
    head = {"chain_getFinalizedHead": ask("chain_getFinalizedHead", [])}
    head |= {name: ask(name, [head["chain_getFinalizedHead"]]) for name in HEAD}

    def here(method: str, params: list) -> object:
        return head[method] if method in head else ask(method, params)

    found, missing = [], 0
    for netuid in only or range(1, LAST):
        one = read_subnet(here, netuid)
        found += [one] if one.exists else []
        missing = 0 if one.exists else missing + 1
        if missing == 8:  # numbers are given in order, and a few in between may be free
            break
    return found


HEAD = ("chain_getHeader", "state_getRuntimeVersion")


# ---- One repository


def say(text: str) -> None:
    print(text, file=sys.stderr, flush=True)


def tool(*words: object) -> dict:
    """One command of the tool, as a user has it. An error of its own is what the census looks for."""
    command = [sys.executable, "-m", "auditor", "migrate", *map(str, words), "--json"]
    done = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=SECONDS)
    if done.returncode not in (0, 1, 2) or not done.stdout.strip():
        lines = done.stderr.strip().splitlines() or [f"exit code {done.returncode}"]
        raise RuntimeError(f"{words[0]}: {lines[-1]}")
    return json.loads(done.stdout)


def one_repository(url: str, netuids: list[Subnet]) -> dict:
    """What the scan, the migration on a copy and the launch board say about it."""
    row: dict = {"repository": url, "netuids": [one.netuid for one in netuids], "error": None}
    try:
        with cloned_repo(url) as source, tempfile.TemporaryDirectory(prefix="slra-census-") as folder:
            copy = Path(folder) / "copy"
            shutil.copytree(source, copy, symlinks=True, ignore=shutil.ignore_patterns(".git"))
            row |= read(source, copy, netuids)
    except AuditError as error:
        row["error"] = UNREADABLE if "clone" in str(error).lower() else f"tool: {error}"
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.TimeoutExpired) as error:
        row["error"] = f"tool: {type(error).__name__}: {error}"
    return row


def takes(specs: list[str]) -> str:
    """Which bittensor all requirements of a repository take together: "10" (or older), "11", or "both"."""
    sides = {generation(spec) for spec in specs}
    return "" if not specs else str(sides.pop()) if len(sides) == 1 and None not in sides else "both"


def by_version(declared: list[dict]) -> dict[str, int]:
    """How many take what; every repository that declares a version is in exactly one group."""
    groups = {"only_10": "10", "only_11": "11", "either_or_mixed": "both"}
    return {name: sum(row["takes"] == one for row in declared) for name, one in groups.items()}


def read(source: Path, copy: Path, netuids: list[Subnet]) -> dict:
    found = tool("scan", source)
    pins = found["dependencies"]
    logging = sum("-LOG" in one["rule"] for one in found["findings"])
    row = {
        "files": found["summary"]["files_scanned"],
        "findings": found["summary"]["findings"],
        "logging": logging,
        "uses": bool(pins or found["findings"] or found["notes"] or found["adapter"]) or imports(source),
        "declares": bool(pins),
        "takes": takes([one["spec"] for one in pins]),
        "left": 0,
        "left_in_code": 0,
        "introduced": 0,
        "broken": 0,
        "boards": [],
    }
    if row["findings"]:
        row["left"] = tool("apply", copy, "--adapter", "--write", "--force")["summary"]["findings_after"]
        verified = tool("verify", copy, "--baseline", source)
        after = verified["summary"]
        row["left_in_code"] = sum("-DEP-" not in one["rule"] for one in verified["findings"])
        row |= {"introduced": after["introduced"], "broken": after["broken"]}
    for subnet in netuids:
        board = join(source, subnet, target=row.get("repository"))
        keys = {one.id: one.state for one in board.points if one.id.startswith("version-key")}
        row["boards"].append(
            {"netuid": subnet.netuid, "verdict": board.verdict, "asks": subnet.version_key or 0, "keys": keys}
        )
    return row


def imports(source: Path) -> bool:
    for path in source.rglob("*.py"):
        with contextlib.suppress(OSError):
            text = path.read_text(encoding="utf-8", errors="replace")
            if "import bittensor" in text or "from bittensor" in text:
                return True
    return False


# ---- Totals


def totals(found: list[Subnet], rows: list[dict]) -> dict:
    read_ = [row for row in rows if not row["error"]]
    uses = [row for row in read_ if row["uses"]]
    breaks = [row for row in uses if row["findings"]]
    declared = [row for row in uses if row["declares"]]
    boards = [board for row in uses for board in row["boards"]]
    asks = [board for board in boards if board["asks"]]
    versions = Counter()
    for subnet in found:
        versions.update(dict(subnet.announced))
    places = sum(row["findings"] for row in breaks)
    left = sum(row["left"] for row in breaks)
    return {
        "subnets": len(found),
        "asking_for_a_version_key": sum(bool(one.version_key) for one in found),
        "neurons_with_an_address": sum(versions.values()),
        "served_with_10_or_older": sum(
            n for version, n in versions.items() if 5_000_000 <= version < 11_000_000
        ),
        "repositories": len(rows),
        "cannot_be_read": sum(row["error"] == UNREADABLE for row in rows),
        "tool_failed": sum(bool(row["error"]) and row["error"] != UNREADABLE for row in rows),
        "without_bittensor": len(read_) - len(uses),
        "with_bittensor": len(uses),
        "that_break": len(breaks),
        "declare_a_version": len(declared),
        **by_version(declared),
        "places": places,
        "places_median": int(statistics.median([row["findings"] for row in breaks] or [0])),
        "logging_places": sum(row["logging"] for row in breaks),
        "settled": places - left,
        "left_in_code": sum(row["left_in_code"] for row in breaks),
        "no_code_left": sum(not row["left_in_code"] for row in breaks),
        "introduced": sum(row["introduced"] for row in breaks),
        "broken_files": sum(row["broken"] for row in breaks),
        "boards_with_a_key": len(asks),
        "key_accepted": sum(board["keys"].get("version-key") == OK for board in asks),
        "key_too_low": sum(board["keys"].get("version-key") == STOP for board in asks),
        "key_lost_on_11": sum("version-key-11" in board["keys"] for board in asks),
    }


def share(part: int, whole: int) -> str:
    return f"{part:,} of {whole:,} ({100 * part / whole:.0f}%)" if whole else f"{part:,}"


def to_markdown(report: dict) -> str:
    t = report["totals"]
    uses, breaks = t["with_bittensor"], t["that_break"]
    asks = t["boards_with_a_key"]
    unclear = asks - t["key_accepted"] - t["key_too_low"]
    rows = [
        ("Subnets on the main network", f"{t['subnets']:,}"),
        ("Neurons that announce an address", f"{t['neurons_with_an_address']:,}"),
        (
            "... served with bittensor 10 or older",
            share(t["served_with_10_or_older"], t["neurons_with_an_address"]),
        ),
        ("Public repositories that the owners name on the chain", f"{t['repositories']:,}"),
        ("... that cannot be cloned", f"{t['cannot_be_read']:,}"),
        ("... without any use of bittensor for Python", f"{t['without_bittensor']:,}"),
        ("... that use it", f"{uses:,}"),
        ("Of these: bittensor 11 breaks something", share(breaks, uses)),
        (
            "Of those that declare a version: shut out bittensor 11",
            share(t["only_10"], t["declare_a_version"]),
        ),
        ("... take only bittensor 11", share(t["only_11"], t["declare_a_version"])),
        (
            "... take both, differ from file to file, or do not say",
            share(t["either_or_mixed"], t["declare_a_version"]),
        ),
        (
            "Places that break",
            f"{t['places']:,}, half of the repositories have {t['places_median']:,} or more",
        ),
        ("... settled by `migrate apply --adapter`", share(t["settled"], t["places"])),
        (
            "... repositories with no code left to change, at most a lock file or a requirement",
            share(t["no_code_left"], breaks),
        ),
        ("New findings / files that no longer compile", f"{t['introduced']:,} / {t['broken_files']:,}"),
        ("Subnets that ask for a version key", share(t["asking_for_a_version_key"], t["subnets"])),
        ("... whose code was read", f"{asks:,}"),
        ("... the code sends one that is accepted", f"{t['key_accepted']:,}"),
        ("... the code sends one that is too low", f"{t['key_too_low']:,}"),
        ("... cannot be told from the code", f"{unclear:,}"),
        ("... names no key: accepted with bittensor 10, refused with 11", f"{t['key_lost_on_11']:,}"),
        ("Repositories where this tool failed", f"{t['tool_failed']:,}"),
    ]
    lines = [
        "# Census: every subnet of the main network, in totals",
        "",
        f"Read on {report['date']} at block {report['block']:,} (runtime {report['runtime']}), without names on purpose.",
        "",
        "| What | Number |",
        "|---|---:|",
        *(f"| {name} | {value} |" for name, value in rows),
        "",
        "The list comes from the chain, where a subnet's owner can name a repository. Each public one was cloned and "
        "read; nothing from it was installed or run. "
        "[`examples/census/census.py`](../examples/census/census.py) does it again for anybody.",
        "",
        "What it does not say: a repository on the chain need not hold all of a subnet's code, nor the code that runs. "
        "An address was announced once and may be old, and many neurons write a number of their own there. The places are "
        "this tool's static count. Settled means that the scan no longer finds anything there, not that somebody ran it.",
    ]
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--only", type=int, nargs="+", default=[], metavar="NETUID")
    parser.add_argument("--details", type=Path, help="the numbers of each repository, for yourself")
    parser.add_argument("--update", action="store_true", help="write demo-reports/census.json and .md")
    args = parser.parse_args()
    found = subnets(patient(node("finney")), args.only)
    named: dict[str, list[Subnet]] = {}
    for subnet in found:
        with contextlib.suppress(AuditError):
            named.setdefault(repository_of(subnet), []).append(subnet)
    say(f"{len(found)} subnets, {len(named)} repositories")
    rows = []
    with ThreadPoolExecutor(AT_ONCE) as pool:
        for row in pool.map(lambda item: one_repository(*item), named.items()):
            rows.append(row)
            say(f"{len(rows)} of {len(named)}")
            if args.details:
                args.details.write_text(json.dumps(rows, indent=1) + "\n", encoding="utf-8")
    report = {
        "schema": SCHEMA,
        "date": datetime.now(timezone.utc).date().isoformat(),
        "block": found[0].block,
        "runtime": found[0].runtime,
        "totals": totals(found, rows),
    }
    if args.update:
        REPORT.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        REPORT.with_suffix(".md").write_text(to_markdown(report), encoding="utf-8")
    print(to_markdown(report))
    return 1 if report["totals"]["tool_failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
