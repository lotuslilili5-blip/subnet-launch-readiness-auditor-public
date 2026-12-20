#!/usr/bin/env python3
"""Replay the migration of the example bittensor 10 subnet, offline.

    python3 examples/v10-subnet-demo/run_demo.py             replay, compare with output/
    python3 examples/v10-subnet-demo/run_demo.py --update    replay, rewrite output/
    python3 examples/v10-subnet-demo/run_demo.py --keep DIR --until tasks
                                                             stop before the AI step, keep DIR
    python3 examples/v10-subnet-demo/run_demo.py --target DIR --report-dir OUT
                                                             scan, apply and list tasks for another tree

The example (examples/v10-subnet) is copied to ``before/`` (the code before the
migration) and ``work/`` (a git repository the migration changes, one commit
per step). Each step runs ``python3 -m auditor migrate ...`` from the directory
that holds both, so the reports name ``work`` and ``before``:

1. ``scan work``                                         expect 1
2. ``apply work --write --scaffold``                     expect 1
3. ``tasks work --baseline before --out MIGRATION_TASKS.md``   expect 1
4. the AI step: ``git apply ai-step.patch`` (the change an AI coding tool made
   from MIGRATION_TASKS.md, recorded once)
5. ``apply work --write`` (pins bittensor now that nothing else is left)   expect 0
6. ``verify work --baseline before``                     expect 0
7. ``tasks work --baseline before``                      expect 0

Nothing here imports or runs the subnet's code, installs a package or touches
a network: git and the auditor are the only programs run.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
EXAMPLE = REPO / "examples" / "v10-subnet"
OUTPUT = HERE / "output"
PATCH = HERE / "ai-step.patch"
IGNORE = shutil.ignore_patterns(".git", "__pycache__", "*.pyc")
GIT_ENV = {
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": "demo",
    "GIT_AUTHOR_EMAIL": "demo@example.invalid",
    "GIT_COMMITTER_NAME": "demo",
    "GIT_COMMITTER_EMAIL": "demo@example.invalid",
    "GIT_AUTHOR_DATE": "2026-01-01T00:00:00+00:00",
    "GIT_COMMITTER_DATE": "2026-01-01T00:00:00+00:00",
}


class Demo:
    def __init__(self, base: Path) -> None:
        self.base = base
        self.work = base / "work"
        self.env = {**os.environ, **GIT_ENV, "PYTHONPATH": str(REPO)}
        self.results: list[tuple[str, int | None, int | None, bool]] = []  # (step, exit, expected, ok)
        self.outputs: dict[str, str] = {}

    def prepare(self, source: Path) -> None:
        shutil.copytree(source, self.base / "before", ignore=IGNORE)
        shutil.copytree(source, self.work, ignore=IGNORE)
        self.git("init", "-q", "-b", "main")
        self.commit("bittensor 10 code")

    def git(self, *args: str) -> None:
        subprocess.run(["git", *args], cwd=self.work, env=self.env, check=True, capture_output=True)

    def commit(self, message: str) -> None:
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", message)

    def auditor(self, title: str, args: list[str], expected: int | None, output: str | None = None) -> int:
        done = subprocess.run(
            [sys.executable, "-m", "auditor", "migrate", *args], cwd=self.base, env=self.env,
            capture_output=True, text=True, timeout=600,
        )
        if done.stderr:
            sys.stderr.write(done.stderr)
        if output is not None:
            self.outputs[output] = done.stdout
        self.results.append((title, done.returncode, expected, expected is None or done.returncode == expected))
        return done.returncode

    def ai_step(self) -> None:
        done = subprocess.run(["git", "apply", str(PATCH)], cwd=self.work, env=self.env, capture_output=True, text=True)
        if done.stderr:
            sys.stderr.write(done.stderr)
        self.results.append(("AI step: git apply ai-step.patch", done.returncode, 0, done.returncode == 0))
        if done.returncode == 0:
            self.commit("AI step: the tasks of MIGRATION_TASKS.md")

    def collect(self, *names: str) -> None:
        for name in names:
            path = self.base / name
            if path.is_file():
                self.outputs[name] = path.read_text(encoding="utf-8")


def normalised(text: str, base: Path) -> str:
    text = text.replace(str(base), "<demo>")
    return re.sub(r"Python 3\.\d+", "Python 3.x", text)


def run_demo(base: Path, *, until: str | None) -> Demo:
    demo = Demo(base)
    demo.prepare(EXAMPLE)
    demo.auditor("scan work", ["scan", "work"], 1, "1-scan.md")
    demo.auditor("apply work --write --scaffold", ["apply", "work", "--write", "--scaffold"], 1, "2-apply.md")
    demo.commit("migrate apply --write --scaffold")
    demo.auditor(
        "tasks work --baseline before --out MIGRATION_TASKS.md",
        ["tasks", "work", "--baseline", "before", "--out", "MIGRATION_TASKS.md"], 1,
    )
    demo.collect("MIGRATION_TASKS.md", "migration_tasks.json")
    if until == "tasks":
        return demo
    demo.ai_step()
    demo.auditor("apply work --write (the bittensor pin)", ["apply", "work", "--write"], 0, "4-apply-pin.md")
    demo.commit("migrate apply --write: the bittensor pin")
    demo.auditor("verify work --baseline before", ["verify", "work", "--baseline", "before"], 0, "5-verify.md")
    demo.auditor("tasks work --baseline before", ["tasks", "work", "--baseline", "before"], 0, "6-tasks-after.md")
    return demo


def run_target(target: Path, base: Path, report_dir: Path) -> Demo:
    """Scan, apply --write --scaffold and tasks for a copy of ``target`` (its .git left out); no AI step."""
    demo = Demo(base)
    demo.prepare(target)
    demo.auditor("scan work", ["scan", "work"], None, "1-scan.md")
    demo.auditor("apply work --write --scaffold", ["apply", "work", "--write", "--scaffold"], None, "2-apply.md")
    demo.commit("migrate apply --write --scaffold")
    demo.auditor(
        "tasks work --baseline before --out MIGRATION_TASKS.md",
        ["tasks", "work", "--baseline", "before", "--out", "MIGRATION_TASKS.md"], None,
    )
    demo.collect("MIGRATION_TASKS.md", "migration_tasks.json")
    report_dir.mkdir(parents=True, exist_ok=True)
    for name, text in demo.outputs.items():
        (report_dir / name).write_text(normalised(text, base), encoding="utf-8")
    return demo


def compare(demo: Demo, base: Path) -> list[str]:
    """The outputs that differ from output/ (each produced output must be there and equal)."""
    differ = []
    for name, text in sorted(demo.outputs.items()):
        expected = OUTPUT / name
        if not expected.is_file() or expected.read_text(encoding="utf-8") != normalised(text, base):
            differ.append(name)
    return differ


def report(demo: Demo, differ: list[str]) -> bool:
    ok = True
    for number, (title, code, expected, matched) in enumerate(demo.results, start=1):
        wanted = "" if expected is None else f" (expected {expected})"
        print(f"{number}. {title}: exit {code}{wanted} {'ok' if matched else 'UNEXPECTED'}")
        ok = ok and matched
    for name in differ:
        print(f"output differs from output/{name}")
    ok = ok and not differ
    steps = len(demo.results)
    print(f"All {steps} steps as expected." if ok else "The demo did not replay as recorded.")
    return ok


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Replay the example subnet's bittensor 10 -> 11 migration offline.")
    parser.add_argument("--keep", metavar="DIR", help="run in DIR (new or empty) and keep it")
    parser.add_argument("--until", choices=["tasks"], help="stop after the task list, before the AI step")
    parser.add_argument("--update", action="store_true", help="rewrite output/ with this run's outputs")
    parser.add_argument("--target", metavar="DIR", help="run scan, apply and tasks on a copy of DIR instead")
    parser.add_argument("--report-dir", metavar="OUT", help="with --target: where the reports go")
    args = parser.parse_args(argv)
    if shutil.which("git") is None:
        print("error: git is not installed", file=sys.stderr)
        return 3
    if (args.target is None) != (args.report_dir is None):
        parser.error("--target and --report-dir go together")
    if args.update and (args.until or args.target):
        parser.error("--update records the whole demo: not with --until or --target")
    if args.keep:
        base = Path(args.keep).resolve()
        if base.exists() and any(base.iterdir()):
            parser.error(f"{args.keep} is not empty")
        base.mkdir(parents=True, exist_ok=True)
    else:
        base = Path(tempfile.mkdtemp(prefix="slra-demo-"))
    try:
        if args.target is not None:
            demo = run_target(Path(args.target).resolve(), base, Path(args.report_dir).resolve())
            return 0 if report(demo, []) else 1
        demo = run_demo(base, until=args.until)
        if args.update and not all(matched for *_, matched in demo.results):
            print("output/ not updated: a step did not exit as expected")
            differ = []
        elif args.update:
            OUTPUT.mkdir(exist_ok=True)
            for name, text in demo.outputs.items():
                (OUTPUT / name).write_text(normalised(text, base), encoding="utf-8")
            print(f"output/ updated ({len(demo.outputs)} files)")
            differ = []
        else:
            differ = compare(demo, base)
        if args.keep:
            print(f"kept in {base}")
        return 0 if report(demo, differ) else 1
    finally:
        if not args.keep:
            shutil.rmtree(base, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
