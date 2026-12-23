"""``python3 -m auditor migrate scan|apply|verify|prove|tasks PATH|URL ...`` and ``migrate ai PATH ...``.

``scan PATH|URL [--json] [--output FILE]`` lists the migration work.
``apply PATH|URL [--adapter | --scaffold] [--keep-pins] [--write] [--force] [--json]
[--output FILE] [--diff FILE]`` rewrites the automatic tier: a dry run that prints
the diff unless ``--write``. With ``--adapter`` only imports change: a file added to
the repository keeps bittensor 10's names working on 10 and on 11.3.
``--scaffold`` also generates the bittensor 11.3 replacement of each served
Synapse as new files (never overwriting one).
``verify PATH|URL [--baseline DIR] [--json] [--output FILE]`` checks a migrated
tree: what is left, and against the code before what the migration introduced.
``prove [PATH|URL] --netuid N [--network NAME|ADDRESS] [--block N] [--client blocking|async|both]
[--no-chain] [--all] [--v10-python PYTHON] [--v11-python PYTHON] [--cache DIR] [--timeout S]
[--answers DIR] [--json] [--output FILE]`` asks one chain the same questions with bittensor 10.5.0
and with the adapter on 11.3 and compares the answers. It reads only, needs no wallet and runs no
code of the repository; with PATH the report also says which of the answers that code uses.
``tasks PATH|URL [--baseline DIR] [--json | --out FILE]`` lists what is left as
tasks an AI coding tool can execute; ``--out`` writes the Markdown to FILE and
``migration_tasks.json`` beside it. Nothing is written into the target.
``ai PATH --baseline DIR --api anthropic|openai --model M [--base-url URL]
[--api-key-env NAME] [--task ID]... [--phase NAME]... [--max-tries N] [--max-calls N]
[--max-tokens N] [--timeout S] [--write] [--force] [--json] [--output FILE] [--diff FILE]``
sends the tasks, one at a time, to a model and keeps each change ``verify``
accepts; a dry run that prints the diff unless ``--write``. The key is read from
an environment variable, never from the command line.

Exit codes: 0 nothing (left) to migrate, 1 migration work found or left (for
``verify --baseline``, also scaffold files missing), 2 verification failed
(verify only: the migration introduced findings or broke files, a scaffold file
fails the integrity check, a file replaces ``bittensor.http_auth`` or, with a
baseline, adds a copy of bittensor or imports a module the migration deleted, or
without a baseline a file that mentions bittensor does not compile), 3 tool or
input error. ``prove`` exits 0 when every question got the same answer (known
differences aside), 1 when one did not or could not be compared, 3 on an input or
tool error. ``tasks`` exits 0 with no task and 1 with tasks: a verification
failure is a task there, not exit 2. ``ai`` exits 0 with no task left, 1 with
tasks left, and 3 on an input or tool error or when the endpoint stopped the run
(the report is still printed then).
"""

from __future__ import annotations

import argparse
import dataclasses
import os
import sys
from pathlib import Path

from auditor.invocation import started_as
from auditor.model import AuditError
from auditor.remote import cloned_repo, is_url

from .aifix import AiResult, run_ai
from .apply import TOGETHER, ApplyResult, apply_repo
from .llm import APIS, DEFAULT_KEY_ENV, endpoint_from
from .prove import CLIENTS, ProveResult, prove_repo
from .report import (
    ai_to_json,
    ai_to_markdown,
    apply_to_json,
    apply_to_markdown,
    prove_to_json,
    prove_to_markdown,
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

SUBCOMMANDS = ("scan", "apply", "verify", "prove", "tasks", "ai")
TASKS_JSON = "migration_tasks.json"
_TARGET_HELP = "local repository path, or https://github.com/<owner>/<repo> (shallow-cloned to a temp dir)"


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        # argparse exits 2 on a usage error; 3 is this tool's input error.
        raise AuditError("invalid arguments (see --help)")


def _parser() -> _Parser:
    parser = _Parser(
        prog=f"{started_as()} migrate",
        description="Bittensor 10 → 11 migration assistant. It never imports or runs the target's code. "
        "Only prove runs bittensor itself: both official SDKs, each in an environment of its own.",
    )
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")
    scan = commands.add_parser(
        "scan",
        help="list the bittensor 10.5.0 usage a repository must change for 11.3",
        description="List the bittensor 10.5.0 usage a repository must change for 11.3, "
        "tiered A (automatic rewrite), B (task with an exact 11.3 target), "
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
        "else is left, the bittensor pin, with the packages the code needs that 11.3 no longer brings. "
        "Each file's rewrite must compile and rescan to its old findings minus the rewritten ones, or the "
        "file is left as it is.",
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
        help="also generate bittensor 11.3 replacements for the Synapse protocol: request/response "
        "models, a FastAPI router that verifies every request first, and a signing httpx client, as new "
        "files beside each protocol module (an existing file is never overwritten)",
    )
    apply.add_argument(
        "--adapter", action="store_true",
        help="change only imports: add bittensor_v10.py to the repository, which keeps bittensor 10's names, "
        "arguments and results on bittensor 10 and on 11.3, and let the code take them from there",
    )
    apply.add_argument(
        "--keep-pins", action="store_true",
        help="leave the dependency files as they are, to change the code first and the version later",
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
        "and that no file imports a module the migration deleted. Copies of the bittensor_v10 adapter "
        "are checked to be unchanged and to be found by the files that import them. "
        "Exit 0 passed, 1 work remains, 2 failed, 3 tool or input error.",
    )
    verify.add_argument("path", help=_TARGET_HELP)
    verify.add_argument("--baseline", metavar="DIR", help="local copy of the code before the migration")
    verify.add_argument("--json", action="store_true", help="emit JSON instead of Markdown")
    verify.add_argument("--output", help="also write the report to this file")
    prove = commands.add_parser(
        "prove",
        help="ask one chain the same questions with both SDKs and compare the answers",
        description="Ask one chain, at one block, the same questions with bittensor 10.5.0 and with the "
        "bittensor_v10 adapter on 11.3, and compare every answer: reads, metagraphs, amounts, keys, logging and "
        "the messages between miners and validators. It reads only, opens no wallet, needs none, and runs no code "
        "of the repository. Each SDK runs in an environment of its own, installed from PyPI into a cache folder "
        "the first time, or in the interpreter you name. With a repository the report also lists the names of "
        "bittensor 10 its code uses and whether they were compared. "
        "Exit 0 the same answers, 1 a difference or something not compared, 3 tool or input error.",
    )
    prove.add_argument("path", nargs="?", help=f"optional: {_TARGET_HELP}")
    prove.add_argument("--netuid", type=int, metavar="N", help="the subnet to ask about (needed unless --no-chain)")
    prove.add_argument("--network", default="finney", metavar="NAME",
                       help="finney (default), test, archive, local, or a ws:// or wss:// address")
    prove.add_argument("--block", type=int, metavar="N", help="the block to ask about (default: a very recent one)")
    prove.add_argument("--client", choices=(*CLIENTS, "both"),
                       help="Subtensor, AsyncSubtensor or both (default: what the repository uses, else Subtensor)")
    prove.add_argument("--no-chain", action="store_true", help="only the questions that need no chain")
    prove.add_argument("--all", action="store_true", help="also the slow questions")
    prove.add_argument("--v10-python", metavar="PYTHON", help="an interpreter that has bittensor 10.5.0")
    prove.add_argument("--v11-python", metavar="PYTHON",
                       help="an interpreter that has bittensor 11.3 and what the adapter imports")
    prove.add_argument("--cache", metavar="DIR", help="where the environments are kept (default ~/.cache/slra)")
    prove.add_argument("--timeout", type=float, default=900.0, metavar="SECONDS",
                       help="longest time for one side's answers (default 900)")
    prove.add_argument("--answers", metavar="DIR", help="keep every answer of both sides in this folder")
    prove.add_argument("--json", action="store_true", help="emit JSON instead of Markdown")
    prove.add_argument("--output", help="also write the report to this file")
    tasks = commands.add_parser(
        "tasks",
        help="list what is left as tasks an AI coding tool can execute",
        description="List what is left of a migration as tasks an AI coding tool can execute: what verify "
        "reports, plus porting each handler and dendrite call to the generated scaffold, wiring the axon and "
        "dendrite to it, retiring the Synapse classes and their imports. Each task gives its place and code, the "
        "11.3 target and its signature, what changes, what to do, the rules every task keeps and the command "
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
    keys = " or ".join(DEFAULT_KEY_ENV[api] for api in APIS)
    ai = commands.add_parser(
        "ai",
        help="send the tasks to a model one at a time and keep each change verify accepts (optional; needs a key)",
        description="Work through the task list with a model, one task at a time: the model gets the task and "
        "the file it names and answers with exact edits to that file. A change is kept only if every edit matches "
        "once, no statement is removed with nothing in its place, the task's 11.3 name stays, `migrate verify` "
        "against the baseline finds nothing new and the task is gone; otherwise the model is told why and tries "
        "again. These checks do not prove a change right: review the diff. Files with key-shaped text are never "
        "sent. Everything happens in a copy: a dry run that prints the diff unless --write. The API key is read "
        f"from an environment variable ({keys}, or the one --api-key-env names), never from the command line. "
        "Exit 0 no task left, 1 tasks left, 3 input or tool error, the endpoint stopped the run or nothing could "
        "be written.",
    )
    ai.add_argument("path", help="local repository path (after `migrate apply --write --scaffold`)")
    ai.add_argument("--baseline", metavar="DIR", required=True, help="local copy of the code before the migration")
    ai.add_argument("--api", choices=APIS, required=True,
                    help="anthropic (Messages API) or openai (any OpenAI-compatible chat completions endpoint)")
    ai.add_argument("--model", required=True, help="the model name the endpoint expects")
    ai.add_argument("--base-url", metavar="URL",
                    help="the endpoint's base URL (default: the provider's); plain http only for localhost")
    ai.add_argument("--api-key-env", metavar="NAME",
                    help=f"environment variable holding the key (default {keys}); a server on this machine "
                    "gets a key only when this names one")
    ai.add_argument("--task", action="append", metavar="ID", help="a task id to do (repeatable)")
    ai.add_argument("--phase", action="append", metavar="NAME",
                    help="a phase to do (repeatable); with neither --task nor --phase, every phase but check")
    ai.add_argument("--max-tries", type=int, default=3, metavar="N", help="answers per task, 1 to 10 (default 3)")
    ai.add_argument("--max-calls", type=int, default=40, metavar="N", help="calls in all (default 40)")
    ai.add_argument("--max-tokens", type=int, metavar="N", help="longest answer, in tokens")
    ai.add_argument("--timeout", type=float, default=600.0, metavar="SECONDS",
                    help="seconds to wait for one answer (default 600)")
    ai.add_argument("--write", action="store_true",
                    help="write the accepted changes (a local git work tree with nothing uncommitted)")
    ai.add_argument("--force", action="store_true", help="with --write: write even outside a clean git work tree")
    ai.add_argument("--json", action="store_true", help="emit JSON instead of Markdown")
    ai.add_argument("--output", help="also write the report to this file")
    ai.add_argument("--diff", help="write the exact patch to this file (the printed diff hides key-shaped lines)")
    return parser


def main(argv: list[str]) -> int:
    """Run ``migrate`` with the arguments that follow it on the command line."""
    try:
        args = _parser().parse_args(argv)
        result: ScanResult | ApplyResult | VerifyResult | ProveResult | TaskList | AiResult
        if args.command == "ai":
            result = _ai(args)
            if args.diff:
                Path(args.diff).write_bytes(result.diff().encode("utf-8"))
            text = ai_to_json(result) if args.json else ai_to_markdown(result, diff_file=args.diff)
        elif args.command == "apply":
            result = _apply(args)
            if args.diff:
                Path(args.diff).write_bytes(result.diff().encode("utf-8"))
            text = apply_to_json(result) if args.json else apply_to_markdown(result, diff_file=args.diff)
        elif args.command == "verify":
            result = _verify(args)
            text = verify_to_json(result) if args.json else verify_to_markdown(result)
        elif args.command == "prove":
            result = _prove(args)
            text = prove_to_json(result) if args.json else prove_to_markdown(result)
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
    if isinstance(result, AiResult) and result.stopped is not None:
        print(f"error: the endpoint stopped the run: {result.stopped}", file=sys.stderr)
    if isinstance(result, AiResult) and result.write_error is not None:
        print(f"error: {result.write_error}", file=sys.stderr)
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
    if args.adapter and args.scaffold:
        raise AuditError(TOGETHER)
    how = {"scaffold": args.scaffold, "adapter": args.adapter, "keep_pins": args.keep_pins}
    if is_url(args.path):
        if args.write:
            raise AuditError(
                "--write needs a local path: a URL is cloned to a temporary directory that is "
                "deleted afterwards, so nothing would be kept"
            )
        with cloned_repo(args.path) as dest:
            result = apply_repo(dest, **how)
    else:
        result = apply_repo(_local(args.path), write=args.write, force=args.force, **how)
    return dataclasses.replace(result, target=args.path)


def _ai(args: argparse.Namespace) -> AiResult:
    # every check comes before anything is copied or sent
    if args.force and not args.write:
        raise AuditError("--force only applies with --write")
    if is_url(args.path):
        raise AuditError("ai needs a local path: it reads and, with --write, changes your working copy")
    root = _local(args.path)
    baseline = Path(args.baseline)
    if not baseline.is_dir():
        raise AuditError(f"baseline is not a local directory: {args.baseline}")
    if not 1 <= args.max_tries <= 10:
        raise AuditError("--max-tries must be between 1 and 10")
    if args.max_calls < 1:
        raise AuditError("--max-calls must be at least 1")
    endpoint = endpoint_from(args.api, args.model, base_url=args.base_url, key_env=args.api_key_env,
                             environ=os.environ, timeout=args.timeout, max_tokens=args.max_tokens)
    return run_ai(root, baseline, endpoint, tasks=args.task or (), phases=args.phase or (), write=args.write,
                  force=args.force, max_tries=args.max_tries, max_calls=args.max_calls, target=args.path,
                  baseline_label=args.baseline)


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


def _prove(args: argparse.Namespace) -> ProveResult:
    how = {
        "netuid": args.netuid, "network": args.network, "block": args.block, "client": args.client,
        "chain": not args.no_chain, "everything": args.all, "v10_python": args.v10_python,
        "v11_python": args.v11_python, "cache": Path(args.cache) if args.cache else None,
        "timeout": args.timeout, "answers": Path(args.answers) if args.answers else None,
    }
    if args.path is None:
        return prove_repo(None, **how)
    if not is_url(args.path):
        return dataclasses.replace(prove_repo(_local(args.path), **how), target=args.path)
    with cloned_repo(args.path) as dest:
        result = prove_repo(dest, **how)
    return dataclasses.replace(result, target=args.path)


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
