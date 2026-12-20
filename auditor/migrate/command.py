"""``python3 -m auditor migrate scan|apply|verify|tasks PATH|URL ...``.

``scan PATH|URL [--json] [--output FILE]`` lists the migration work.
``apply PATH|URL [--write] [--force] [--scaffold] [--json] [--output FILE] [--diff FILE]``
rewrites the automatic tier: a dry run that prints the diff unless ``--write``.
``--scaffold`` also generates the bittensor 11.1.0 replacement of each served
Synapse as new files (never overwriting one).
``verify PATH|URL [--baseline DIR] [--json] [--output FILE]`` checks a migrated
tree: what is left, and against the code before what the migration introduced.
``tasks PATH|URL [--baseline DIR] [--json | --out FILE]`` lists what is left as
tasks an AI coding tool can execute; ``--out`` writes the Markdown to FILE and
``migration_tasks.json`` beside it. Nothing is written into the target.

Exit codes: 0 nothing (left) to migrate, 1 migration work found or left (for
``verify --baseline``, also scaffold files missing), 2 verification failed
(verify only: the migration introduced findings or broke files, a scaffold file
fails the integrity check, a file replaces ``bittensor.http_auth`` or, with a
baseline, adds a copy of bittensor or imports a module the migration deleted, or
without a baseline a file that mentions bittensor does not compile), 3 tool or
input error. ``tasks`` exits 0 with no task and 1 with tasks: a verification
failure is a task there, not exit 2.
"""

from __future__ import annotations

import argparse
import dataclasses
import sys
from pathlib import Path

from auditor.model import AuditError
from auditor.remote import cloned_repo, is_url

from .apply import ApplyResult, apply_repo
from .report import (
    apply_to_json,
    apply_to_markdown,
    tasks_to_json,
    tasks_to_markdown,
    to_json,
    to_markdown,
    verify_to_json,
    verify_to_markdown,
)
from .scan import ScanResult, scan_repo
from .sdkindex import SdkIndexError
from .tasks import TaskList, build_tasks
from .verify import VerifyResult, verify_repo

SUBCOMMANDS = ("scan", "apply", "verify", "tasks")
TASKS_JSON = "migration_tasks.json"
_TARGET_HELP = "local repository path, or https://github.com/<owner>/<repo> (shallow-cloned to a temp dir)"


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        # argparse exits 2 on a usage error; 3 is this tool's input error.
        raise AuditError("invalid arguments (see --help)")


def _parser() -> _Parser:
    parser = _Parser(
        prog="auditor migrate",
        description="Bittensor 10 → 11 migration assistant. Static: it never imports or "
        "runs the target's code or bittensor.",
    )
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")
    scan = commands.add_parser(
        "scan",
        help="list the bittensor 10.5.0 usage a repository must change for 11.1.0",
        description="List the bittensor 10.5.0 usage a repository must change for 11.1.0, "
        "tiered A (automatic rewrite), B (task with an exact 11.1.0 target), "
        "C (structural) and U (uncertain).",
    )
    scan.add_argument("path", help=_TARGET_HELP)
    scan.add_argument("--json", action="store_true", help="emit JSON instead of Markdown")
    scan.add_argument("--output", help="also write the report to this file")
    apply = commands.add_parser(
        "apply",
        help="rewrite the automatic tier (a dry run that prints the diff unless --write)",
        description="Rewrite the tier-A findings: bt.logging calls to a module logger, "
        "get_current_block() to .block on a Subtensor the file constructs, and, once nothing "
        "else is left, the bittensor pin. Each file's rewrite must compile and rescan to its "
        "old findings minus the rewritten ones, or the file is left as it is.",
    )
    apply.add_argument("path", help=_TARGET_HELP)
    apply.add_argument(
        "--write", action="store_true",
        help="write the rewritten files (a local git work tree with nothing uncommitted)",
    )
    apply.add_argument(
        "--force", action="store_true", help="with --write: write even outside a clean git work tree"
    )
    apply.add_argument(
        "--scaffold", action="store_true",
        help="also generate bittensor 11.1.0 replacements for the Synapse protocol: request/response "
        "models, a FastAPI router that verifies every request first, and a signing httpx client, as new "
        "files beside each protocol module (an existing file is never overwritten)",
    )
    apply.add_argument("--json", action="store_true", help="emit JSON instead of Markdown")
    apply.add_argument("--output", help="also write the report to this file")
    apply.add_argument(
        "--diff", help="write the exact patch to this file (the printed diff hides key-shaped lines)"
    )
    verify = commands.add_parser(
        "verify",
        help="check a migrated tree: what is left, and with --baseline what the migration "
        "introduced or broke",
        description="Rescan a migrated tree and compile its Python files (never run them). With "
        "--baseline, a copy of the code before the migration, also report findings the migration "
        "added, files that compiled before and no longer do, and, when the old code logged through "
        "bt.logging, whether standard logging is configured where the program starts. Files "
        "apply --scaffold generated are checked to still be the generated server (each route verifies "
        "the request first) and to sign what they send; with --baseline, also that none is missing "
        "and that no file imports a module the migration deleted. "
        "Exit 0 passed, 1 work remains, 2 failed, 3 tool or input error.",
    )
    verify.add_argument("path", help=_TARGET_HELP)
    verify.add_argument("--baseline", metavar="DIR", help="local copy of the code before the migration")
    verify.add_argument("--json", action="store_true", help="emit JSON instead of Markdown")
    verify.add_argument("--output", help="also write the report to this file")
    tasks = commands.add_parser(
        "tasks",
        help="list what is left as tasks an AI coding tool can execute",
        description="List what is left of a migration as tasks an AI coding tool can execute: what verify "
        "reports, plus porting each handler and dendrite call to the generated scaffold, wiring the axon and "
        "dendrite to it, retiring the Synapse classes and their imports. Each task gives its place and code, the "
        "11.1.0 target and its signature, what changes, what to do, the rules every task keeps and the command "
        "that accepts the result. Nothing is written into the target. Exit 0 no task, 1 tasks, 3 tool or input "
        "error.",
    )
    tasks.add_argument("path", help=_TARGET_HELP)
    tasks.add_argument("--baseline", metavar="DIR", help="local copy of the code before the migration")
    shown = tasks.add_mutually_exclusive_group()
    shown.add_argument("--json", action="store_true", help="print JSON instead of Markdown")
    shown.add_argument(
        "--out", metavar="FILE",
        help=f"write the Markdown to FILE and {TASKS_JSON} in FILE's directory (made if missing), and print "
        "a short summary",
    )
    return parser


def main(argv: list[str]) -> int:
    """Run ``migrate`` with the arguments that follow it on the command line."""
    try:
        args = _parser().parse_args(argv)
        result: ScanResult | ApplyResult | VerifyResult | TaskList
        if args.command == "apply":
            result = _apply(args)
            if args.diff:
                Path(args.diff).write_bytes(result.diff().encode("utf-8"))
            text = apply_to_json(result) if args.json else apply_to_markdown(result, diff_file=args.diff)
        elif args.command == "verify":
            result = _verify(args)
            text = verify_to_json(result) if args.json else verify_to_markdown(result)
        elif args.command == "tasks":
            result = _tasks(args)
            text = tasks_to_json(result) if args.json else tasks_to_markdown(result)
            if args.out:
                text = _write_tasks(result, text, Path(args.out))
        else:
            result = _scan(args.path)
            text = to_json(result) if args.json else to_markdown(result)
        if getattr(args, "output", None):
            Path(args.output).write_text(text, encoding="utf-8")
    except (OSError, ValueError):
        print("error: cannot process input or write report", file=sys.stderr)
        return 3
    except (AuditError, SdkIndexError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 3
    print(text, end="" if text.endswith("\n") else "\n")
    return result.exit_code


def _scan(target: str) -> ScanResult:
    if is_url(target):
        with cloned_repo(target) as dest:
            result = scan_repo(dest)
        return dataclasses.replace(result, target=target)
    return scan_repo(_local(target))


def _apply(args: argparse.Namespace) -> ApplyResult:
    # both checks come before any clone or scan
    if args.force and not args.write:
        raise AuditError("--force only applies with --write")
    if is_url(args.path):
        if args.write:
            raise AuditError(
                "--write needs a local path: a URL is cloned to a temporary directory that is "
                "deleted afterwards, so nothing would be kept"
            )
        with cloned_repo(args.path) as dest:
            result = apply_repo(dest, scaffold=args.scaffold)
        return dataclasses.replace(result, target=args.path)
    return dataclasses.replace(
        apply_repo(_local(args.path), write=args.write, force=args.force, scaffold=args.scaffold),
        target=args.path,
    )


def _verify(args: argparse.Namespace) -> VerifyResult:
    baseline = None
    if args.baseline is not None:  # checked before any clone
        baseline = Path(args.baseline)
        if not baseline.is_dir():
            raise AuditError(f"baseline is not a local directory: {args.baseline}")
    if is_url(args.path):
        with cloned_repo(args.path) as dest:
            result = verify_repo(dest, baseline=baseline)
    else:
        result = verify_repo(_local(args.path), baseline=baseline)
    return dataclasses.replace(result, target=args.path, baseline=args.baseline)


def _tasks(args: argparse.Namespace) -> TaskList:
    if args.out is not None and Path(args.out).name == TASKS_JSON:
        raise AuditError(f"--out names the Markdown file; {TASKS_JSON} is written beside it")
    baseline = None
    if args.baseline is not None:  # checked before any clone
        baseline = Path(args.baseline)
        if not baseline.is_dir():
            raise AuditError(f"baseline is not a local directory: {args.baseline}")
    if not is_url(args.path):
        return build_tasks(_local(args.path), baseline=baseline, target=args.path, baseline_label=args.baseline)
    with cloned_repo(args.path) as dest:
        result = build_tasks(dest, baseline=baseline, target=args.path, baseline_label=args.baseline)
    clone = (
        f"This list was made from a temporary clone of {args.path}, which is gone: clone the repository and make "
        "the list again from the local copy before changing anything (apply --write needs a local path)."
    )
    return dataclasses.replace(result, before=(clone, *result.before))


def _write_tasks(result: TaskList, markdown: str, out: Path) -> str:
    """Write the Markdown to ``out`` and the JSON beside it; the summary to print instead of the list."""
    beside = out.parent / TASKS_JSON
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(markdown, encoding="utf-8")
    beside.write_text(tasks_to_json(result), encoding="utf-8")
    count = len(result.tasks)
    head = (f"{count} migration task{'s' if count != 1 else ''} in {len(result.files())} "
            f"file{'s' if len(result.files()) != 1 else ''}" if count else "No migration tasks")
    return f"{head}: written to {out} and {beside}.\nAcceptance: {result.acceptance}\n"


def _local(target: str) -> Path:
    root = Path(target)
    if not root.exists():
        raise AuditError(f"path does not exist: {target}")
    if not root.is_dir():
        raise AuditError(f"path is not a directory: {target}")
    return root
