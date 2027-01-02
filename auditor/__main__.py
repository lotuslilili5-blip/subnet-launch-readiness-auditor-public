"""CLI: python3 -m auditor <path|https://github.com/owner/repo> [options]; `subnet-auditor` when installed."""
from __future__ import annotations
import argparse, codecs, dataclasses, io, json, signal, sys
from pathlib import Path
from auditor import __version__
from auditor.audit import run_audit
from auditor.invocation import INSTALLED, started_as
from auditor.model import PASS_MARK, AuditError
from auditor.remote import cloned_repo, is_url
from auditor.report import to_json, to_lines, to_markdown
from auditor.sarif import audit_to_sarif, in_repository

# The commands beside the audit: how each is given, and what it tells.
COMMANDS = (
    ("update PATH", "what a new version of a repository changes, before you install it"),
    ("watch", "which subnets hold back their miners' rewards, and since when"),
    ("timeline N", "the last 90 days of a subnet beside its commits"),
    ("validators N", "whose scores decide what the miners are paid"),
    ("rules N", "a subnet's rules, how the others set them, and what was changed"),
    ("why N UID", "why the pay of a miner changed, whose scores did it, and if its place is in danger"),
    ("join N", "before you mine there: what a place costs, and how many earned that back"),
    ("newcomers N", "what became of the miners who came: who was paid, who was pushed out"),
    ("migrate scan PATH", "what bittensor 11 breaks in code for 10; migrate --help has the steps after that"),
)


def _listed(rows: tuple[tuple[str, str], ...]) -> str:
    return "\n".join(f"  {usage:<19}{tells}" for usage, tells in rows)


def _overview() -> str:
    """What can be asked, for who types the name of the tool and nothing else."""
    audit = (("PATH", "is the code of a subnet ready: a folder, or its address on GitHub"),
             ("--netuid N", "the same, held against subnet N on the chain: GO, LOOK FIRST or NO-GO"))
    return (f"\nWhat do you want to know?\n{_listed(audit + COMMANDS)}\n\n"
            f"Each has --help. A first try, about half a minute: {started_as()} validators 67")


def _bare(name: str) -> str | None:
    """What is wrong if the name of a command stands alone and no folder has that name."""
    usage = next((usage for usage, _ in COMMANDS if usage.split()[0] == name), None)
    if usage is None or Path(name).exists():
        return None
    return (f"{name} needs more than its name: {started_as()} {usage}\n"
            f"All its options: {started_as()} {name} --help")


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        # argparse normally exits 2, which is reserved for an audited hard fail.
        raise AuditError("invalid arguments (see --help)")


def _escaped(error: UnicodeError) -> tuple[str, int]:
    # The JSON spelling, so that a JSON report stays JSON.
    if not isinstance(error, UnicodeEncodeError):
        raise error
    return json.dumps(error.object[error.start:error.end])[1:-1], error.end


def _board(a: argparse.Namespace) -> int:
    from auditor import launch
    from auditor.chain import node
    if a.lines:
        raise AuditError("--lines lists the audit's places: use it without --netuid")
    subnet = launch.look(node(a.network), a.netuid, a.network)
    path = a.path if a.path is not None else launch.repository_of(subnet)
    options = {"threshold": a.threshold, "archived": a.archived, "entrypoint": a.entrypoint,
               "miner_entrypoint": a.miner_entrypoint, "validator_entrypoint": a.validator_entrypoint}
    folder = ""
    if is_url(path):
        with cloned_repo(path) as dest:
            board = launch.join(dest, subnet, target=path, **options)
    else:
        board = launch.join(path, subnet, **options)
        folder = in_repository(Path(path))
    text = (launch.to_json if a.json else launch.to_markdown)(board)
    if a.output:
        Path(a.output).write_text(text, encoding="utf-8")
    if a.sarif:
        Path(a.sarif).write_text(audit_to_sarif(board.audit, folder), encoding="utf-8")
    print(text, end="" if text.endswith("\n") else "\n")
    return board.exit_code


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else list(argv)
    if isinstance(sys.stdout, io.TextIOWrapper):
        # A file or terminal that is not UTF-8 gets the characters it lacks as \u escapes.
        codecs.register_error("slra-escaped", _escaped)
        sys.stdout.reconfigure(errors="slra-escaped")
    if len(args) >= 2 and args[0] == "migrate":
        # `migrate scan ...` and `migrate --help` go to the migration assistant;
        # anything else (e.g. a target directory named "migrate") is audited.
        from auditor.migrate import command
        if args[1] in command.SUBCOMMANDS or args[1] in ("-h", "--help"):
            return command.main(args[1:])
    if len(args) >= 2 and args[0] in ("join", "newcomers", "rules", "validators", "why"):
        from auditor import join, newcomers, rulebook, scores, why
        if argv is None:  # they only read, for a minute or more: who stops that has the terminal back at once
            signal.signal(signal.SIGINT, signal.SIG_DFL)
        try:
            return {"join": join, "newcomers": newcomers, "rules": rulebook, "validators": scores,
                    "why": why}[args[0]].main(args[1:])
        except AuditError as e:
            print(f"error: {e}", file=sys.stderr); return 3
    if args and args[0] in ("update", "watch", "timeline") and (len(args) >= 2 or args[0] == "watch" and not Path("watch").exists()):
        # a folder of that name is audited with its path alone, or as ./update
        from auditor.update import command, timeline, watch
        try:
            return {"update": command, "watch": watch, "timeline": timeline}[args[0]].main(args[1:])
        except AuditError as e:
            print(f"error: {e}", file=sys.stderr); return 3
    p = _Parser(prog=started_as(),
                description="Subnet launch readiness auditor (static; offline for local paths).",
                formatter_class=argparse.RawDescriptionHelpFormatter,
                epilog="Other commands, each with --help:\n" + _listed(COMMANDS))
    p.add_argument("--version", action="version", version=f"{INSTALLED} {__version__}")
    p.add_argument("path", nargs="?",
                   help="local repository path, or https://github.com/<owner>/<repo> (shallow-cloned to a temp dir); "
                        "with --netuid it can be left out: then it is the repository that the chain names")
    form = p.add_mutually_exclusive_group()
    form.add_argument("--json", action="store_true", help="emit JSON instead of Markdown")
    form.add_argument("--lines", action="store_true",
                      help="one line for each place of a check that did not pass, as linters print them")
    p.add_argument("--threshold", type=float, default=PASS_MARK,
                   help=f"minimum percent (default {PASS_MARK:g})")
    p.add_argument("--netuid", type=int, metavar="N",
                   help="hold the code against the live settings of subnet N: GO, LOOK FIRST or NO-GO (reads the "
                        "chain, needs no keys, sends nothing)")
    p.add_argument("--network", default="finney", metavar="NAME",
                   help="with --netuid: finney, test, local, or the address of a node (default finney)")
    p.add_argument("--archived", action="store_true",
                   help="caller-supplied metadata: repository is archived on its host; "
                        "adds a maintenance-risk banner (offline audit cannot detect this)")
    p.add_argument("--output", help="also write report to this file")
    p.add_argument("--sarif", metavar="FILE",
                   help="also write what did not pass to this file, for code scanning on GitHub")
    p.add_argument("--entrypoint",
                   help="shared entrypoint path inside the target repo "
                        "(e.g. scripts/cli.py) when layout detection cannot "
                        "see it; both roles must dispatch from it")
    p.add_argument("--miner-entrypoint", metavar="PATH[:FUNC]",
                   help="miner entry file inside the target repo, optionally "
                        "with the entry function (e.g. miners/cli.py:cli), "
                        "when the miner and validator start from separate files; "
                        "'none' if this repository holds no miner program by design "
                        "(a warning instead of a hard fail)")
    p.add_argument("--validator-entrypoint", metavar="PATH[:FUNC]",
                   help="validator entry file inside the target repo, "
                        "optionally with the entry function; or 'none'")
    try:
        a = p.parse_args(args)
        folder = ""
        if a.netuid is not None:
            return _board(a)
        if a.path is None:
            raise AuditError("a repository is missing: give its path or address, or --netuid N"
                             + ("" if args else "\n" + _overview()))
        if len(args) == 1 and (wrong := _bare(a.path)) is not None:
            raise AuditError(wrong)
        if is_url(a.path):
            with cloned_repo(a.path) as dest:
                report = run_audit(dest, a.threshold, archived=a.archived, entrypoint=a.entrypoint,
                                   miner_entrypoint=a.miner_entrypoint,
                                   validator_entrypoint=a.validator_entrypoint)
            report = dataclasses.replace(report, target=a.path)
        else:
            report = run_audit(a.path, a.threshold, archived=a.archived, entrypoint=a.entrypoint,
                               miner_entrypoint=a.miner_entrypoint,
                               validator_entrypoint=a.validator_entrypoint)
            folder = in_repository(Path(a.path))
        text = (to_json if a.json else to_lines if a.lines else to_markdown)(report)
        if a.output:
            Path(a.output).write_text(text, encoding="utf-8")
        if a.sarif:
            Path(a.sarif).write_text(audit_to_sarif(report, folder), encoding="utf-8")
    except (OSError, ValueError):
        print("error: cannot process input or write report", file=sys.stderr)
        return 3
    except AuditError as e:
        # Exit 3 = tool/input error (no report produced), distinct from
        # exit 2 = audited hard fail and exit 1 = below threshold.
        # Compatibility: hard-fail/below-threshold codes are unchanged;
        # only invalid input moved 2 -> 3 so CI cannot confuse the two.
        print(f"error: {e}", file=sys.stderr); return 3
    print(text, end="" if text.endswith("\n") else "\n")
    return report.exit_code

if __name__ == "__main__":
    raise SystemExit(main())
