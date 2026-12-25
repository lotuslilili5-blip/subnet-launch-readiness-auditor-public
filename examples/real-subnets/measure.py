#!/usr/bin/env python3
"""Measure ``migrate`` on pinned public subnet repositories.

Usage::

    python3 examples/real-subnets/measure.py WORKDIR [--only NAME ...] [--update]

For each repository in ``subnets.json`` the script fetches the pinned commit
with git into ``WORKDIR/<name>/src`` (git and network access are needed) and
copies the files without ``.git`` to ``WORKDIR/<name>/before``, ``adapter`` and
``work``. ``COMMANDS`` below then runs on the copies: ``adapter`` is migrated with
the adapter, which keeps the code on the bittensor 10 API, and ``work`` to the
API of bittensor 11.

Nothing from the repositories is installed, imported or run: the numbers are
this tool's own static counts, not a sign that the migrated code runs on chain.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
from collections import Counter
from collections.abc import Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SUBNETS = Path(__file__).resolve().with_name("subnets.json")
REPORT_MD = ROOT / "demo-reports" / "real-subnets.md"
REPORT_JSON = ROOT / "demo-reports" / "real-subnets.json"
SCHEMA = "slra-real-subnets/2"  # 2: also measured with the adapter; `commands` are listed by copy
MARKER = ".slra-real-subnets"
STEP_TIMEOUT = 1800  # seconds per step
COMMANDS = {  # by the copy that they change
    "adapter": [
        "python3 -m auditor migrate apply adapter --adapter --write --force --json",
        "python3 -m auditor migrate verify adapter --baseline before --json",
        "python3 -m auditor migrate tasks adapter --baseline before --json",
    ],
    "work": [
        "python3 -m auditor migrate scan work --json",
        "python3 -m auditor migrate apply work --write --force --scaffold --json",
        "python3 -m auditor migrate verify work --baseline before --json",
        "python3 -m auditor migrate tasks work --baseline before --json",
    ],
}
AT_ONCE = 2  # repositories, each with two commands
_SHA = re.compile(r"[0-9a-f]{40}")
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
_STEPS = ("scan", "apply", "verify", "tasks")
_EXPECTED_EXIT = {"scan": (0, 1), "apply": (0, 1), "verify": (0, 1, 2), "tasks": (0, 1)}


def load_subnets(path: Path = SUBNETS) -> list[dict]:
    """Read and check the list of pinned repositories."""
    path = Path(path)
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError(f"{path.name}: expected a list of repositories")
    seen: set[str] = set()
    for number, entry in enumerate(data, 1):
        where = f"{path.name} entry {number}"
        if not isinstance(entry, dict) or set(entry) != {"name", "repo", "commit", "note"}:
            raise ValueError(f"{where}: needs exactly the keys name, repo, commit and note")
        if not all(isinstance(value, str) and value.strip() for value in entry.values()):
            raise ValueError(f"{where}: every value must be a non-empty string")
        if not _NAME.fullmatch(entry["name"]):
            raise ValueError(f"{where}: name {entry['name']!r} cannot be used as a folder name")
        if entry["name"].lower() in seen:
            raise ValueError(f"{where}: name {entry['name']!r} appears twice")
        seen.add(entry["name"].lower())
        if not _SHA.fullmatch(entry["commit"]):
            raise ValueError(f"{where}: commit must be a full 40-character lowercase SHA")
        if not entry["repo"].startswith("https://github.com/") or any(c.isspace() for c in entry["repo"]):
            raise ValueError(f"{where}: repo must be an https://github.com/ address")
    return data


def sanitize(text: str, roots: Sequence[Path]) -> str:
    """Remove local folder names from ``text``: ``root/x`` becomes ``x``, a bare ``root`` becomes ``.``."""
    names = {str(root) for root in roots} | {str(Path(root).resolve()) for root in roots}
    for name in sorted(names, key=len, reverse=True):
        text = text.replace(name + "/", "").replace(name, ".")
    return text


def _last_line(text: str) -> str:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return lines[-1] if lines else ""


def fetch(repo: str, commit: str, dest: Path) -> str:
    """Check out ``commit`` of ``repo`` in ``dest`` with a shallow fetch; return the checked-out SHA."""
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_LFS_SKIP_SMUDGE="1")
    steps = (
        ("init", ["git", "-c", "init.defaultBranch=main", "init", "-q"]),
        ("fetch", ["git", "fetch", "-q", "--depth", "1", "--", repo, commit]),
        ("checkout", ["git", "-c", "advice.detachedHead=false", "-c", "submodule.recurse=false",
                      "checkout", "-q", "FETCH_HEAD"]),
        ("rev-parse", ["git", "rev-parse", "HEAD"]),
    )
    for label, argv in steps:
        try:
            result = subprocess.run(argv, cwd=dest, capture_output=True, text=True, env=env)
        except OSError as exc:
            raise RuntimeError(sanitize(f"git {label}: {exc.strerror or exc}", [dest])) from exc
        if result.returncode != 0:
            raise RuntimeError(sanitize(_last_line(result.stderr) or f"git {label} failed", [dest]))
    return result.stdout.strip()


def _empty_row() -> dict:
    return {
        "findings": 0, "by_tier": {}, "files_scanned": 0, "files_with_findings": 0,
        "rewritten": 0, "rewritten_by_rule": {}, "files_changed": 0, "scaffold_files": 0,
        "introduced": 0, "broken": 0, "verify_exit": 0,
        "tasks": 0, "task_files": 0, "tasks_by_phase": {},
        "seconds": {step: 0.0 for step in (*_STEPS, "total")},
        "adapter": {"findings": 0, "files": 0, "lines": 0, "copies": 0, "introduced": 0, "broken": 0,
                    "verify_exit": 0, "tasks": 0, "seconds": 0.0},
        "error": None,
    }


def changed(before: Path, after: Path, paths: Iterable[str]) -> tuple[int, int]:
    """How many of these files changed, and in how many lines; files that are new do not count."""
    files = lines = 0
    for path in paths:
        if not (before / path).is_file():
            continue
        old, new = ((tree / path).read_bytes().splitlines() for tree in (before, after))
        steps = SequenceMatcher(None, old, new, autojunk=False).get_opcodes()
        count = sum(max(o2 - o1, n2 - n1) for kind, o1, o2, n1, n2 in steps if kind != "equal")
        files, lines = files + bool(count), lines + count
    return files, lines


def _fill_adapter(row: dict, step: str, report: dict, exit_code: int, base: Path) -> None:
    summary = report["summary"]
    if step == "apply":
        files, lines = changed(base / "before", base / "adapter", [entry["path"] for entry in report["files"]])
        copies = len((report["adapter"] or {}).get("files") or [])
        row.update(findings=summary["findings_after"], files=files, lines=lines, copies=copies)
    elif step == "verify":
        row.update(introduced=summary["introduced"], broken=summary["broken"], verify_exit=exit_code)
    else:
        row.update(tasks=summary["tasks"])


def _fill(row: dict, step: str, report: dict, exit_code: int) -> None:
    summary = report["summary"]
    if step == "scan":
        row.update(findings=summary["findings"], by_tier=summary["by_tier"],
                   files_scanned=summary["files_scanned"], files_with_findings=summary["files_with_findings"])
    elif step == "apply":
        scaffold = report.get("scaffold") or {}
        rules = Counter(item["rule"] for entry in report["files"] for item in entry["rewritten"])
        row.update(rewritten=summary["rewritten"], rewritten_by_rule=dict(sorted(rules.items())),
                   files_changed=summary["files_changed"], scaffold_files=len(scaffold.get("files") or []))
    elif step == "verify":
        row.update(introduced=summary["introduced"], broken=summary["broken"], verify_exit=exit_code)
    else:
        row.update(tasks=summary["tasks"], task_files=summary["files"], tasks_by_phase=summary["by_phase"])


def measure_tree(src: Path, base: Path, python: str = sys.executable) -> dict:
    """Copy ``src`` into ``base`` three times and run the commands on the copies."""
    src, base, row = Path(src), Path(base), _empty_row()
    for name in ("before", *COMMANDS):
        shutil.copytree(src, base / name, symlinks=True, ignore=shutil.ignore_patterns(".git"))
    with ThreadPoolExecutor(len(COMMANDS)) as pool:
        errors = list(pool.map(lambda name: _run(row, name, base, python), COMMANDS))
    row["seconds"]["total"] = round(sum(row["seconds"].values()), 1)
    row["error"] = next(filter(None, errors), None)
    return row


def _run(row: dict, name: str, base: Path, python: str) -> str | None:
    """Run the commands for the copy ``name`` and fill in its part of the row; return what went wrong."""
    roots = [base, ROOT]
    for command in COMMANDS[name]:
        words = command.split()
        step = words[4]
        argv = [python, *(str(base / word) if word in ("before", *COMMANDS) else word for word in words[1:])]
        start = time.perf_counter()
        try:
            result = subprocess.run(argv, cwd=ROOT, capture_output=True, text=True, timeout=STEP_TIMEOUT)
        except subprocess.TimeoutExpired:
            return f"{step}: no answer after {STEP_TIMEOUT} seconds"
        elapsed = time.perf_counter() - start
        if name == "adapter":
            row["adapter"]["seconds"] = round(row["adapter"]["seconds"] + elapsed, 1)
        else:
            row["seconds"][step] = round(elapsed, 1)
        if result.returncode not in _EXPECTED_EXIT[step]:
            detail = _last_line(result.stderr) or f"exit code {result.returncode}"
            return f"{step}: {sanitize(detail, roots)}"
        try:
            report = json.loads(result.stdout)
            if name == "adapter":
                _fill_adapter(row["adapter"], step, report, result.returncode, base)
            else:
                _fill(row, step, report, result.returncode)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            return f"{step}: unexpected output ({sanitize(str(exc), roots)})"
    return None


def _share(part: int, whole: int) -> str:
    return f"{part:,} ({100 * part / whole:.1f}%)" if whole else f"{part:,}"


def _totals(rows: list[dict]) -> dict:
    measured = [row for row in rows if not row.get("error")]
    totals = {key: sum(row[key] for row in measured)
              for key in ("findings", "rewritten", "scaffold_files", "introduced", "broken", "tasks")}
    totals["seconds"] = round(sum(row["seconds"]["total"] for row in measured), 1)
    totals["automatic_share"] = round(totals["rewritten"] / totals["findings"], 3) if totals["findings"] else 0.0
    rules = Counter()
    for row in measured:
        rules.update(row.get("rewritten_by_rule") or {})
    totals["rewritten_by_rule"] = dict(sorted(rules.items()))
    totals["logging_rewrites"] = sum(count for rule, count in rules.items() if rule.startswith("A-LOG-"))
    adapter = {key: sum(row["adapter"][key] for row in measured)
               for key in ("findings", "files", "lines", "copies", "introduced", "broken", "tasks", "seconds")}
    adapter["seconds"] = round(adapter["seconds"], 1)
    adapter["gone"] = totals["findings"] - adapter["findings"]
    adapter["gone_share"] = round(adapter["gone"] / totals["findings"], 3) if totals["findings"] else 0.0
    return {**totals, "adapter": adapter}


def _adapter_line(name: str, findings: int, row: dict) -> str:
    return (f"| {name} | {findings:,} | {_share(findings - row['findings'], findings)} | {row['files']:,} | "
            f"{row['lines']:,} | {row['copies']:,} | {row['introduced']:,} / {row['broken']:,} | "
            f"{row['tasks']:,} | {row['seconds']:.1f} |")


def render_markdown(rows: list[dict], meta: dict) -> str:
    """The Markdown report: one row per repository and a total over the measured ones."""
    totals = _totals(rows)
    machine = ", ".join(part for part in (
        f"Python {meta['python']}" if meta.get("python") else "",
        meta.get("platform") or "",
        f"{meta['cpus']} CPUs" if meta.get("cpus") else "",
    ) if part)
    lines = [
        "# The migration measured on pinned public subnet repositories",
        "",
        f"Measured on {meta.get('date', '?')}" + (f" ({machine})" if machine else "") + ".",
    ]
    if meta.get("auditor_tree"):
        lines.append(f"Tool: the `auditor` package with git tree `{meta['auditor_tree']}` "
                     "(check with `git rev-parse HEAD:auditor`).")
    commands = meta.get("commands", COMMANDS)
    lines += [
        "",
        "Each repository was fetched at the pinned commit and copied three times without `.git`. `before` "
        "stays as it is; `adapter` and `work` are migrated in the two ways that the tool offers.",
        "",
        "## With the adapter",
        "",
        "The code keeps using the API of bittensor 10. Its import lines are pointed at files that the tool adds "
        "to the repository, which carry that API over to bittensor 11.",
        "",
        "```",
        *commands["adapter"],
        "```",
        "",
        "| Repository | Findings | Gone | Files changed | Lines changed | Files added | Introduced / broken "
        "| Tasks left | Seconds |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in rows:
        if not row.get("error"):
            lines.append(_adapter_line(f"[{row['repo'].removeprefix('https://github.com/')}]({row['repo']})",
                                       row["findings"], row["adapter"]))
    lines += [
        _adapter_line("**Total**", totals["findings"], totals["adapter"]),
        "",
        "## To the API of bittensor 11",
        "",
        "```",
        *commands["work"],
        "```",
        "",
        "| Repository | Commit | Findings | Rewritten automatically | Network-layer files "
        "| Introduced / broken | Tasks left | Seconds |",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for row in rows:
        slug = row["repo"].removeprefix("https://github.com/")
        commit = f"[`{row['commit'][:7]}`]({row['repo']}/tree/{row['commit']})"
        if row.get("error"):
            lines.append(f"| [{slug}]({row['repo']}) | {commit} | not measured: {row['error']} | | | | | |")
            continue
        lines.append(
            f"| [{slug}]({row['repo']}) | {commit} | {row['findings']:,} | "
            f"{_share(row['rewritten'], row['findings'])} | {row['scaffold_files']:,} | "
            f"{row['introduced']:,} / {row['broken']:,} | {row['tasks']:,} | {row['seconds']['total']:.1f} |")
    lines.append(
        f"| **Total** | | {totals['findings']:,} | {_share(totals['rewritten'], totals['findings'])} | "
        f"{totals['scaffold_files']:,} | {totals['introduced']:,} / {totals['broken']:,} | "
        f"{totals['tasks']:,} | {totals['seconds']:.1f} |")
    notes = [f"- **{row['name']}**: {row['note']}" for row in rows if row.get("note")]
    if totals["rewritten"]:
        others = ", ".join(f"{rule} {count:,}" for rule, count in totals["rewritten_by_rule"].items()
                           if not rule.startswith("A-LOG-"))
        lines += [
            "",
            f"{totals['logging_rewrites']:,} of the {totals['rewritten']:,} automatic rewrites are `bt.logging` "
            "calls moved to Python's `logging` (rules A-LOG-CALL and A-LOG-LEVEL)"
            + (f"; the others: {others}." if others else ".")
            + " The network and chain changes are generated as scaffold or listed as tasks.",
        ]
    lines += [
        "",
        "What the columns mean:",
        "",
        "- **Findings**: places `migrate scan` flags as needing a change for Bittensor 11.",
        "- **Gone**: findings that are no longer there after `migrate apply --adapter --write --force`.",
        "- **Files changed**, **Lines changed**: in files that the repository had before: import lines, paths "
        "that tests patch, and the requirements.",
        "- **Files added**: the adapter, one file or two (the second is for Axon, Dendrite and Synapse), in each "
        "place that the code is known to import from.",
        "- **Rewritten automatically**: findings `migrate apply --write --force` rewrote by itself.",
        "- **Network-layer files**: files `--scaffold` generated to replace Synapse/Axon/Dendrite "
        "(models, server router, client).",
        "- **Introduced / broken**: from `migrate verify`. Introduced counts findings the rewrite "
        "added; broken counts Python files it changed or added that do not compile (changed files "
        "only if they compiled before). Both must be 0.",
        "- **Tasks left**: the worklist from `migrate tasks`, for a person or an AI assistant.",
        "- **Seconds**: wall time of the commands on this machine, up to four of them at the same time.",
        "",
        "Limits: these are this tool's own static counts. Nothing from these repositories was "
        "installed, imported or run, so the tables do not show that the migrated code runs "
        "on chain. Timings hold only for the machine above.",
    ]
    if notes:
        lines += ["", "The repositories:", "", *notes]
    lines += [
        "",
        "Reproduce (needs git and network access; the folder must be new or empty):",
        "",
        "```",
        "python3 examples/real-subnets/measure.py WORKDIR",
        "```",
        "",
    ]
    return "\n".join(lines)


def _git(*argv: str, cwd: Path) -> str | None:
    try:
        result = subprocess.run(["git", *argv], cwd=cwd, capture_output=True, text=True)
    except OSError:
        return None
    return result.stdout.strip() if result.returncode == 0 else None


def _head(src: Path) -> str | None:
    return _git("rev-parse", "HEAD", cwd=src) if (src / ".git").is_dir() else None


def _auditor_tree() -> str | None:
    """Git tree SHA of the ``auditor`` package, if its files match HEAD (``None`` otherwise)."""
    if _git("status", "--porcelain", "--", "auditor", cwd=ROOT) != "":
        return None
    return _git("rev-parse", "HEAD:auditor", cwd=ROOT)


def _prepare(workdir: Path) -> None:
    if workdir.exists() and not workdir.is_dir():
        raise OSError(f"{workdir.name} is not a folder")
    if workdir.is_dir() and any(workdir.iterdir()) and not (workdir / MARKER).is_file():
        raise OSError(f"{workdir.name} is not empty and was not made by measure.py; use a new folder")
    workdir.mkdir(parents=True, exist_ok=True)
    (workdir / MARKER).write_text("Made by examples/real-subnets/measure.py; safe to delete.\n", encoding="utf-8")


def _measure(entry: dict, workdir: Path) -> dict:
    """Fetch one repository, unless it is there already, and measure it."""
    run_dir = workdir / entry["name"]
    src = run_dir / "src"
    print(f"{entry['name']}: {entry['commit'][:7]} ...", file=sys.stderr, flush=True)
    try:
        head = _head(src)
        if head != entry["commit"]:
            head = fetch(entry["repo"], entry["commit"], src)
        if head != entry["commit"]:
            raise RuntimeError(f"checked out {str(head)[:7]}, expected {entry['commit'][:7]}")
    except RuntimeError as exc:
        row = _empty_row()
        row["error"] = f"fetch: {sanitize(str(exc), [workdir])}"
    else:
        for old in (run_dir / name for name in ("before", *COMMANDS)):
            if old.is_dir() and not old.is_symlink():
                shutil.rmtree(old)
        row = measure_tree(src, run_dir)
    status = row["error"] or (
        f"{row['findings']} findings; with the adapter {row['adapter']['findings']} left, "
        f"introduced {row['adapter']['introduced']}, broken {row['adapter']['broken']}; without it "
        f"{row['rewritten']} rewritten, introduced {row['introduced']}, broken {row['broken']}")
    print(f"{entry['name']}: {status}", file=sys.stderr, flush=True)
    return {"name": entry["name"], "repo": entry["repo"], "commit": entry["commit"], "note": entry["note"], **row}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="measure.py",
        description="Run migrate scan, apply, verify and tasks on pinned public subnet repositories "
                    "(listed in subnets.json) and report the counts.",
        epilog="Needs git and network access to fetch the repositories. Nothing from them is "
               "installed, imported or run; only this tool runs, on copies.",
    )
    parser.add_argument("workdir", type=Path,
                        help="a new or empty folder for the checkouts and copies (reused by later runs)")
    parser.add_argument("--only", action="append", metavar="NAME",
                        help="measure only this repository; repeat for more")
    parser.add_argument("--update", action="store_true",
                        help="write demo-reports/real-subnets.md and demo-reports/real-subnets.json")
    args = parser.parse_args(argv)
    try:
        subnets = load_subnets()
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 3
    if args.only:
        unknown = sorted(set(args.only) - {entry["name"] for entry in subnets})
        if unknown:
            print(f"error: not in subnets.json: {', '.join(unknown)}", file=sys.stderr)
            return 3
        if args.update:
            print("error: --update writes the report for every repository; leave out --only", file=sys.stderr)
            return 3
        subnets = [entry for entry in subnets if entry["name"] in args.only]
    workdir = args.workdir.resolve()
    try:
        _prepare(workdir)
    except OSError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 3
    with ThreadPoolExecutor(AT_ONCE) as pool:
        rows = list(pool.map(lambda entry: _measure(entry, workdir), subnets))
    meta = {
        "date": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "python": platform.python_version(),
        "platform": platform.platform(terse=True),
        "cpus": os.cpu_count(),
        "auditor_tree": _auditor_tree(),
        "commands": COMMANDS,
    }
    text = render_markdown(rows, meta)
    print(text)
    if args.update:
        report = {"schema": SCHEMA, "meta": meta, "rows": rows, "totals": _totals(rows)}
        REPORT_JSON.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        REPORT_MD.write_text(text, encoding="utf-8")
        print(f"wrote {REPORT_MD.relative_to(ROOT)} and {REPORT_JSON.relative_to(ROOT)}", file=sys.stderr)
    return 1 if any(row["error"] for row in rows) else 0


if __name__ == "__main__":
    sys.exit(main())
