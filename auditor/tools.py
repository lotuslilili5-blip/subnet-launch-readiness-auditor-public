"""What an AI coding tool can ask for: the tools that ``mcp.py`` offers, with what they take and answer.

Each does what a command of this tool does, and answers with that command's report: cut to what a
conversation can hold, and naming tools and arguments where the report names commands and options.
"""

from __future__ import annotations

import math
import os
import posixpath
import re
import textwrap
import traceback
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path

from auditor import join as joining
from auditor import newcomers, rulebook, scores, why
from auditor.audit import run_audit
from auditor.chain import ChainError, node
from auditor.files import existing_folder
from auditor.invocation import started_as
from auditor.launch import join, look, repository_of
from auditor.launch import to_markdown as board_to_markdown
from auditor.migrate.apply import ApplyResult, apply_repo
from auditor.migrate.lookup import Lookup, look_up
from auditor.migrate.report import (
    apply_to_markdown,
    findings_to_markdown,
    patch_lines,
    tasks_to_markdown,
    to_markdown,
    verify_to_markdown,
)
from auditor.migrate.rules import RULES
from auditor.migrate.scan import load_sdk, scan_repo, scan_source
from auditor.migrate.sdkindex import SdkIndexError
from auditor.migrate.tasks import PHASES, build_tasks
from auditor.migrate.verify import verify_repo
from auditor.model import PASS_MARK, AuditError
from auditor.remote import cloned_repo, is_url
from auditor.report import to_markdown as audit_to_markdown
from auditor.update import receipt, show, timeline, watch
from auditor.update.command import compare
from auditor.update.memory import usual

LONGEST = 30_000  # characters of an answer, about 9,000 tokens: some clients complain about more than 10,000
INSTRUCTIONS = (
    "For repositories of Bittensor subnets: moves code from bittensor 10 to bittensor 11.3, and audits what a subnet "
    "needs before its launch. bittensor 11 is newer than what most models learned from, so do not guess its names: ask "
    "`lookup_bittensor_name`, and give code that you wrote to `check_bittensor_code`. To migrate a repository, start "
    "with `scan_migration`: it shows what breaks. Then there are two ways. To keep the code as it is, `plan_migration` "
    "shows and `apply_migration` makes the change of its imports, with a file that carries bittensor 10's names over to "
    "11.3. To rewrite it for 11's own API, `list_migration_tasks` gives the work in steps. `verify_migration` checks "
    "the result. `audit_launch_readiness` is about documentation, structure, tests and security, and `check_launch` "
    "holds a subnet's code against the live settings of its number on the chain; `check_validators` tells whose scores "
    "decide what its miners are paid, and `show_subnet_rules` its settings beside those of all others. For whoever runs "
    "a miner or a validator, `explain_update` tells what a new version of a repository changes, `explain_miner_pay` "
    "why a miner gets more or less than before, and `check_miner_rewards` who gets a subnet's rewards and which part is "
    "burned or recycled; `show_subnet_timeline` puts months of that beside the commits of its repository. For whoever "
    "thinks of mining on a subnet, `check_before_joining` tells what a place costs and how many earned that back, and "
    "`show_newcomers` what became of those who came last. Everything is read and "
    "nothing of the repository is run, so run its tests afterwards. Only `apply_migration` writes, and only where git "
    "can undo it."
)

_ROOM = LONGEST - 1_000  # for a report; the rest is for what is said before and after it
_LIMITS = (50, 20, 10, 5, 3, 1)
_MODES = {
    "adapter": {"adapter": True},
    "package": {"adapter": True, "package": True},
    "scaffold": {"scaffold": True},
    "automatic": {},
}


@dataclass(frozen=True)
class Tool:
    name: str
    title: str
    description: str
    schema: dict
    function: Callable[..., str]
    writes: bool = False
    near: bool = False  # it never asks another computer

    def described(self) -> dict:
        hints = {"readOnlyHint": not self.writes, "openWorldHint": not self.near}
        if self.writes:
            hints |= {"destructiveHint": True, "idempotentHint": True}
        return {
            "name": self.name,
            "title": self.title,
            "description": self.description,
            "inputSchema": self.schema,
            "annotations": hints,
        }

    def call(self, arguments: dict) -> tuple[str, bool]:
        """The answer, and whether it says why there is none."""
        given = {name: value for name, value in arguments.items() if value is not None}
        wrong = _misfits(self.schema, given)
        if wrong:
            return ". ".join(wrong) + ".", True
        try:
            text, failed = self.function(**given), False
        except (AuditError, SdkIndexError) as why:
            text, failed = _in_tools(str(why)), True
        except (OSError, ValueError):
            text, failed = "This cannot be read or processed.", True
        except Exception as why:
            traceback.print_exc()
            text, failed = f"This tool failed ({type(why).__name__}). The log of the server says where.", True
        return _cut(text.encode("utf-8", "replace").decode("utf-8")), failed


# --------------------------------------------------------------------------
# the tools
# --------------------------------------------------------------------------


def lookup_bittensor_name(names: list[str]) -> str:
    return Lookup(tuple(look_up(load_sdk(), name) for name in names)).to_text()


def check_bittensor_code(code: str) -> str:
    sdk = load_sdk()
    scan = scan_source(sdk, "code.py", textwrap.dedent(code))
    if scan.problem is not None:
        raise AuditError(f"line {scan.problem.line}: {scan.problem.message}")
    if not scan.imports_sdk and scan.adapter is None and not scan.findings:
        return "This code does not import bittensor, so nothing in it was recognised. Give it with its import lines."
    version, count = sdk.v11.version, len(scan.findings) + len(scan.problems)
    if count:
        lines = [
            f"{count} place{'s' * (count > 1)} in this code break{'s' * (count == 1)} with bittensor {version}:"
        ]
    else:
        lines = [
            f"Nothing in this code breaks with bittensor {version}, as far as its names and arguments show."
        ]
    for one in scan.findings:
        lines += ["", f"Line {one.line}: {one.rule} `{one.code}`", f"- {one.message}"]
        if one.suggestion and one.suggestion not in one.message:
            lines.append(f"- Instead: {one.suggestion}")
        target = look_up(sdk, one.v11_ref).in_11 if one.v11_ref else None
        if target:
            lines.append(f"- In {version} that is: {target}")
    for problem in scan.problems:
        lines += ["", f"Line {problem.line}: {problem.message}"]
    for note in scan.notes:
        lines += ["", f"Note, line {note.line}: {note.message}"]
    return "\n".join(lines) + "\n"


def scan_migration(path: str, file: str = ".", rule: str | None = None) -> str:
    if rule is not None and rule not in RULES:
        raise AuditError(f"There is no rule {rule}. The rules are {', '.join(RULES)}")
    with _repository(path) as root:
        result, part = replace(scan_repo(root), target=path), _inside(root, file)
        there = (root / part).exists()
    if part == "." and rule is None:
        return _fitting(
            lambda limit: to_markdown(result, per_rule_limit=limit), "ask for one `file` or `rule`"
        )
    if not there:
        raise AuditError(f"There is no {part} in this repository")
    found = [one for one in result.findings if _within(one.path, part) and rule in (None, one.rule)]
    notes = [one for one in result.notes if _within(one.path, part) and rule is None]
    what = [*([rule] if rule else []), *([f"in `{part}`"] if part != "." else [])]
    count = f"{len(found)} of {len(result.findings)} findings {'is' if len(found) == 1 else 'are'}"
    lines = [f"{count} {' '.join(what)}."]
    lines += [
        f"Not checked: `{one.path}:{one.line}` {one.message}"
        for one in result.unparseable
        if _within(one.path, part)
    ]
    text = _fitting(
        lambda limit: findings_to_markdown(found, notes, limit=limit), "ask for one `file` and `rule`"
    )
    return "\n".join([*lines, "", text])


def plan_migration(path: str, mode: str = "adapter", file: str = ".", keep_pins: bool = False) -> str:
    with _repository(path) as root:
        result = replace(apply_repo(root, **_MODES[mode], keep_pins=keep_pins), target=path)
        part = _inside(root, file)
        there = (root / part).exists()
    patches = result.patches()
    if part == ".":
        text = _applied(result)
        if not patches:
            return f"{text}\nThere is nothing to change in this way.\n"
        lines = ["Nothing was written. `plan_migration` with `file` shows the patch of one file or folder."]
        if is_url(path):
            lines.append(
                "To make the change, clone the repository and call `apply_migration` with the folder."
            )
        else:
            lines.append(f"`apply_migration` with mode `{mode}` makes the change.")
        return "\n".join([text, *lines]) + "\n"
    wanted = "".join(text for name, text in patches.items() if _within(name, part))
    if not wanted:
        if not there:
            raise AuditError(f"There is no {part} in this repository")
        return f"With mode `{mode}` nothing changes in `{part}`.\n"
    shown = wanted if len(wanted) <= _ROOM else wanted[:_ROOM].rpartition("\n")[0] + "\n"
    lines = [f"What mode `{mode}` changes in `{part}`. Nothing was written.", "", *patch_lines(shown)]
    if shown != wanted:
        total = wanted.count("\n")
        lines += ["", f"The patch is cut here, after {shown.count(chr(10)):,} of {total:,} lines."]
    return "\n".join(lines) + "\n"


def apply_migration(path: str, mode: str = "adapter", keep_pins: bool = False) -> str:
    if is_url(path):
        raise AuditError(
            "`path` must be a folder on this computer: the clone of an https address would be deleted right after "
            "the change"
        )
    root = existing_folder(os.path.expanduser(path))
    result = replace(apply_repo(root, write=True, **_MODES[mode], keep_pins=keep_pins), target=path)
    if not result.written:
        return f"{_applied(result)}\nThere was nothing to change in this way.\n"
    lines = [
        "The change is made and not committed: `git status` and `git diff` show it. `verify_migration` checks what "
        "is left, without running the code, so run the tests too, and start the miner and the validator once."
    ]
    return "\n".join([_applied(result), *lines]) + "\n"


def verify_migration(path: str, baseline: str | None = None) -> str:
    before = _baseline(baseline)
    with _repository(path) as root:
        result = replace(verify_repo(root, baseline=before), target=path, baseline=baseline)
    return _fitting(lambda limit: verify_to_markdown(result, limit=limit), "`scan_migration` has them all")


def list_migration_tasks(
    path: str,
    file: str = ".",
    phase: str | None = None,
    task: str | None = None,
    baseline: str | None = None,
    offset: int = 0,
) -> str:
    before = _baseline(baseline)
    with _repository(path) as root:
        listed = build_tasks(root, baseline=before, target=path, baseline_label=baseline)
        part = _inside(root, file)
        there = (root / part).exists()
    if not listed.tasks:
        return _in_tools(tasks_to_markdown(listed))
    count = len(listed.tasks)
    chosen = [
        one
        for one in listed.tasks
        if _within(one.path, part) and phase in (None, one.phase) and task in (None, one.id)
    ]
    if not chosen:
        if task is not None:
            raise AuditError(
                f"There is no such task. They go from T1 to T{count}, and move when the code changes"
            )
        if not there:
            raise AuditError(f"There is no {part} in this repository")
        return f"None of the {count} tasks is there.\n"
    if offset >= len(chosen):
        raise AuditError(f"`offset` must be below {len(chosen)}, the number of these tasks")
    rest = chosen[offset:]
    size = len(rest)
    while True:  # as many as fit
        text = _in_tools(tasks_to_markdown(listed, rest[:size], rules=not offset))
        if len(text) <= _ROOM or size == 1:
            break
        size = max(1, min(size - 1, size * _ROOM // len(text)))
    if size == len(chosen):
        return text
    last = offset + size
    lines = [f"Tasks {offset + 1} to {last} of {len(chosen)}."]
    if last < len(chosen):
        lines.append(f"For the next ones, call this again with `offset` {last}.")
    return f"{text}\n{' '.join(lines)}\n"


def audit_launch_readiness(
    path: str,
    threshold: float = PASS_MARK,
    archived: bool = False,
    entrypoint: str | None = None,
    miner_entrypoint: str | None = None,
    validator_entrypoint: str | None = None,
) -> str:
    with _repository(path) as root:
        report = run_audit(
            root,
            threshold,
            archived=archived,
            entrypoint=entrypoint,
            miner_entrypoint=miner_entrypoint,
            validator_entrypoint=validator_entrypoint,
        )
    return _in_tools(audit_to_markdown(replace(report, target=path)))


def check_launch(netuid: int, path: str | None = None, network: str = "finney") -> str:
    subnet = look(node(network), netuid, network)
    where = path if path is not None else repository_of(subnet)
    with _repository(where) as root:
        board = join(root, subnet, target=where)
    said = _in_tools(board_to_markdown(board)).replace(
        "The audit alone shows", "`audit_launch_readiness` shows"
    )
    for command, tool in (("validators", "check_validators"), ("rules", "show_subnet_rules")):
        said = said.replace(f"`{command} {netuid}` shows", f"`{tool}` shows")
    return said


def check_validators(netuid: int, days: int = 7, network: str = "finney") -> str:
    ask = node(scores.HISTORY if network == "finney" else network)
    found = scores.read(ask, netuid, network)
    found = scores.with_days(ask, found, days) if days else found
    return scores.to_markdown(*scores.with_seats(ask, [found]))


def show_subnet_rules(netuid: int, days: int = 30, network: str = "finney") -> str:
    ask = node(scores.HISTORY if network == "finney" else network)
    return rulebook.to_markdown(rulebook.look(ask, netuid, network, days))


def show_newcomers(netuid: int, days: int = newcomers.DAYS, network: str = "finney") -> str:
    ask = node(scores.HISTORY if network == "finney" else network)
    return newcomers.to_markdown(newcomers.look(ask, netuid, network, days))


def check_before_joining(netuid: int, cost: float | None = None, network: str = "finney") -> str:
    ask = node(scores.HISTORY if network == "finney" else network)
    found = joining.look(ask, netuid, network)
    said = joining.to_markdown(found, cost).replace("TAO a day with `--cost`", "TAO a day as `cost`")
    more = f"`{started_as()} rules {netuid} --days {found.days}`"
    return said.replace(more, f"`show_subnet_rules` with `days` {found.days}")


def explain_miner_pay(netuid: int, miner: str, days: int = why.DAYS, network: str = "finney") -> str:
    ask = node(scores.HISTORY if network == "finney" else network)
    return why.to_markdown(why.look(ask, netuid, miner, network, days))


def explain_update(
    path: str, old: str | None = None, new: str = "HEAD", days: int | None = None, netuid: int | None = None
) -> str:
    if old and days:
        raise AuditError("give `old` or `days`, not both")
    where = path if is_url(path) else str(existing_folder(os.path.expanduser(path)))
    found, moment = compare(where, old, new, None if old else days or 7)
    said = show.to_markdown(found)
    if netuid is not None:
        try:
            paid = receipt.read(node(watch.HISTORY), netuid, moment)
        except ChainError:
            raise ChainError(receipt.unavailable(netuid) + "\n" + said) from None
        said += "\n" + receipt.to_markdown(paid)
    return said


def check_miner_rewards(netuids: list[int] | None = None) -> str:
    return watch.to_markdown(watch.read(node(watch.HISTORY), netuids or (), usual()), bool(netuids))


def show_subnet_timeline(netuid: int, days: int = timeline.DAYS) -> str:
    found = timeline.read(node(watch.HISTORY), netuid, days, memory=usual())
    return _in_tools(timeline.to_markdown(found, _explain))


def _explain(repository: str, old: str, new: str) -> str:
    return f"`explain_update` with `path` `{repository}`, `old` `{old}` and `new` `{new}`"


# --------------------------------------------------------------------------
# what they share
# --------------------------------------------------------------------------


@contextmanager
def _repository(path: str) -> Iterator[Path]:
    """The folder that is meant, or a clone of the repository on GitHub that is gone afterwards."""
    if is_url(path):
        with cloned_repo(path) as folder:
            yield folder
    else:
        yield existing_folder(os.path.expanduser(path))


def _baseline(folder: str | None) -> Path | None:
    if folder is None:
        return None
    before = Path(os.path.expanduser(folder))
    if not before.is_dir():
        raise AuditError(f"baseline is not a local directory: {folder}")
    return before


def _inside(root: Path, file: str) -> str:
    """The file or folder as reports name it: from the root of the repository, with slashes."""
    named = os.path.expanduser(file)
    if os.path.isabs(named):
        named = os.path.relpath(os.path.realpath(named), os.path.realpath(root))
    return posixpath.normpath(named.replace("\\", "/"))


def _within(path: str, part: str) -> bool:
    return part in (".", path) or path.startswith(f"{part}/")


def _applied(result: ApplyResult) -> str:
    return _fitting(
        lambda limit: apply_to_markdown(result, per_file_limit=limit, per_reason_limit=limit, diff=False),
        "`plan_migration` with `file` has them",
    )


def _fitting(write: Callable[[int], str], more: str) -> str:
    """The report with as many entries of each kind as an answer can hold; ``more`` says how to get the others."""
    for limit in _LIMITS:
        text = _in_tools(write(limit)).replace("(see --json)", f"({more})")
        if len(text) <= _ROOM:
            break
    return text


def _cut(text: str) -> str:
    if len(text) <= LONGEST:
        return text
    kept = text[: LONGEST - 200].rpartition("\n")[0]
    return f"{kept}\n\nThe answer is cut here, after {len(kept):,} of {len(text):,} characters: ask for a smaller part.\n"


_COMMAND = re.compile(
    r"`(?:(?:python3 -m auditor|subnet-auditor) )?migrate (scan|apply|verify|tasks)\b([^`\n]*)`"
)
_TOOL_FOR = {"scan": "scan_migration", "verify": "verify_migration", "tasks": "list_migration_tasks"}
_WORDS = (
    ("`apply` prints the diff and writes nothing. With `--write`, in", "`plan_migration` writes nothing. In"),
    ("it makes the change.", "`apply_migration` makes the change."),
    ("`apply --scaffold` generates", "`apply_migration` with mode `scaffold` generates"),
    ("--write checks", "`apply_migration` checks"),
    ("--keep-pins leaves", "`keep_pins` leaves"),
    ("with --baseline, here and to verify", "as `baseline`, here and to `verify_migration`"),
    ("Pass --baseline DIR", "Give `baseline`"),
    ("` exits 0 and `", "` says PASSED and `"),
    ("pass `--archived` when", "set `archived` when"),
    ("--miner-entrypoint", "`miner_entrypoint`"),
    ("--validator-entrypoint", "`validator_entrypoint`"),
)
_LEFT_OUT = re.compile(r"(?:;|, or) pass --force to write anyway| \(exit [0-3]\)")


def _in_tools(text: str) -> str:
    """What a report says for the command line, said for these tools."""
    text = _COMMAND.sub(_tool, text)
    for there, here in _WORDS:
        text = text.replace(there, here)
    return _LEFT_OUT.sub("", text)


def _tool(command: re.Match[str]) -> str:
    verb, options = command.groups()
    if verb != "apply":
        return f"`{_TOOL_FOR[verb]}`" + (" with this `baseline`" if "--baseline" in options else "")
    mode = next((mode for mode in ("package", "adapter", "scaffold") if f"--{mode}" in options), "automatic")
    return f"`{'apply' if '--write' in options else 'plan'}_migration` with mode `{mode}`"


# --------------------------------------------------------------------------
# what they take
# --------------------------------------------------------------------------

_TYPES = {
    "string": (str, "a string"),
    "array": (list, "a list"),
    "boolean": (bool, "true or false"),
    "integer": (int, "a whole number"),
    "number": ((int, float), "a number"),
}


def _misfits(schema: dict, arguments: dict) -> list[str]:
    """What is wrong with the arguments, said so that it can be put right."""
    fields = schema.get("properties", {})
    wrong = [f"`{name}` is not an argument" for name in arguments if name not in fields]
    if wrong and fields:
        wrong[-1] += f" (there is {', '.join(f'`{name}`' for name in fields)})"
    wrong += [f"`{name}` is missing" for name in schema.get("required", ()) if name not in arguments]
    for name, value in arguments.items():
        if name in fields:
            wrong += _misfit(name, fields[name], value)
    return wrong


def _misfit(name: str, field: dict, value: object) -> list[str]:
    kind, words = _TYPES[field["type"]]
    if (
        not isinstance(value, kind)
        or (isinstance(value, bool) and kind is not bool)
        or (isinstance(value, float) and not math.isfinite(value))
    ):
        return [f"`{name}` must be {words}"]
    if value not in field.get("enum", [value]):
        return [f"`{name}` must be one of {', '.join(field['enum'])}"]
    if isinstance(value, list):
        if len(value) < field.get("minItems", 0):
            return [f"`{name}` must have at least {field['minItems']}"]
        if len(value) > field.get("maxItems", len(value)):
            return [f"`{name}` must have at most {field['maxItems']}"]
        return [
            one for at, item in enumerate(value) for one in _misfit(f"{name}[{at}]", field["items"], item)
        ]
    if isinstance(value, (int, float)):
        if value < field.get("minimum", value):
            return [f"`{name}` must be at least {field['minimum']}"]
        if value > field.get("maximum", value):
            return [f"`{name}` must be at most {field['maximum']}"]
    return []


def _takes(required: tuple[str, ...], **fields: dict) -> dict:
    return {"type": "object", "properties": fields, "required": list(required), "additionalProperties": False}


def _text(description: str, **more: object) -> dict:
    return {"type": "string", "description": description, **more}


_ANYWHERE = _text("The repository's folder, best as a whole path, or https://github.com/OWNER/REPO.")
_FOLDER = _text("The repository's folder, best as a whole path.")
_FILE = _text("Only this file or folder.")
_BEFORE = _text(
    "A folder with the code before the migration (`git worktree add FOLDER REVISION`): tells what the migration itself broke."
)
_MODE = _text(
    "adapter (default) changes only import lines, paths that tests patch, and requirements, and adds a file with "
    "bittensor 10's names. package: one requirement line in place of the file; needs bittensor 11.3 from then on. "
    "scaffold: the automatic rewrites to 11's own API, and a server and a client in place of Axon and Dendrite. "
    "automatic: only the rewrites.",
    enum=list(_MODES),
)
_NETWORK = _text("finney (default), test, local or a node's address.")
_SUBNET = {"type": "integer", "description": "The subnet's number."}  # its range is checked where it is used
_KEEP_PINS = {"type": "boolean", "description": "Leave the required version of bittensor as it is."}

TOOLS = {
    tool.name: tool
    for tool in (
        Tool(
            "lookup_bittensor_name",
            "Look up bittensor names",
            "What a class, function, method or attribute of the bittensor SDK is in 10.5.0 and in 11.3.16, with its "
            "arguments, and what took the place of a name that 11 does not have. Use it before you write a name of "
            "bittensor that you are not sure of, and with the error message when code fails on bittensor 11.",
            _takes(
                ("names",),
                names={
                    "type": "array",
                    "items": {"type": "string"},
                    "minItems": 1,
                    "maxItems": 20,
                    "description": "Names as in code: bt.SetWeights, subtensor.get_current_block; or whole error messages.",
                },
            ),
            lookup_bittensor_name,
            near=True,
        ),
        Tool(
            "check_bittensor_code",
            "Check code against bittensor 11",
            "Checks Python code that uses bittensor, such as code you just wrote, against bittensor 11.3.16: names "
            "and arguments that it does not have, and values that differ from bittensor 10's. The code is read, not run.",
            _takes(("code",), code=_text("Python code, with the import lines of bittensor that it uses.")),
            check_bittensor_code,
            near=True,
        ),
        Tool(
            "scan_migration",
            "Scan for what breaks with bittensor 11",
            "Everything in a repository that breaks with bittensor 11.3: by rule, each place with its line, what "
            "takes its place, and what to check besides. Without `file` and `rule`, an overview.",
            _takes(
                ("path",),
                path=_ANYWHERE,
                file=_FILE,
                rule=_text("Only this rule, such as B-SIGNATURE."),
            ),
            scan_migration,
        ),
        Tool(
            "plan_migration",
            "Show what the migration would change",
            "What `apply_migration` would change, without changing it: the files, what stays and why, and with `file` "
            "the patch.",
            _takes(("path",), path=_ANYWHERE, mode=_MODE, file=_FILE, keep_pins=_KEEP_PINS),
            plan_migration,
        ),
        Tool(
            "apply_migration",
            "Make the change",
            "Makes the change that `plan_migration` shows with the same `mode`, in the files of the folder. It needs "
            "a git work tree without uncommitted changes, and does not commit.",
            _takes(
                ("path",),
                path=_FOLDER,
                mode=_text("As in `plan_migration` (default adapter).", enum=list(_MODES)),
                keep_pins=_KEEP_PINS,
            ),
            apply_migration,
            writes=True,
            near=True,
        ),
        Tool(
            "verify_migration",
            "Verify a migrated repository",
            "Checks a repository after its migration: what still breaks with bittensor 11.3, files that do not "
            "compile, generated files that were changed, and with `baseline` what the migration itself introduced. "
            "The code is read and compiled, not run.",
            _takes(("path",), path=_ANYWHERE, baseline=_BEFORE),
            verify_migration,
        ),
        Tool(
            "list_migration_tasks",
            "List the migration work, step by step",
            "The work that is left to move a repository to bittensor 11's own API, as tasks in the order to do them: "
            "the code, what to do, and the call in 11.3 with its arguments. Call it again after each phase.",
            _takes(
                ("path",),
                path=_ANYWHERE,
                file=_FILE,
                phase=_text("Only this phase.", enum=[phase for phase, _heading in PHASES]),
                task=_text("Only this task, such as T12."),
                baseline=_text("As in `verify_migration`."),
                offset={
                    "type": "integer",
                    "minimum": 0,
                    "description": "Tasks to skip: the last answer says how many.",
                },
            ),
            list_migration_tasks,
        ),
        Tool(
            "audit_launch_readiness",
            "Audit a subnet's launch readiness",
            "Whether a subnet's repository has what a launch needs: 20 checks of documentation, structure, "
            "tests and security, with a score of 100 and the evidence for each.",
            _takes(
                ("path",),
                path=_ANYWHERE,
                threshold={
                    "type": "number",
                    "minimum": 0,
                    "maximum": 100,
                    "description": f"The score that passes (default {PASS_MARK:g}).",
                },
                archived={"type": "boolean", "description": "It is archived on its host."},
                entrypoint=_text("The file that starts both miner and validator, if it is not found."),
                miner_entrypoint=_text(
                    "PATH or PATH:FUNCTION that starts the miner, if it is not found; none if there is none by design."
                ),
                validator_entrypoint=_text("The same for the validator."),
            ),
            audit_launch_readiness,
        ),
        Tool(
            "check_launch",
            "A subnet's code against the live chain",
            "GO, LOOK FIRST or NO-GO for one subnet: what its code does, held against what the chain asks of it now. "
            "It finds, for example, a version key too low for the validator's weights to count.",
            _takes(
                ("netuid",),
                netuid=_SUBNET,
                path=_text(_ANYWHERE["description"] + " Without it, the repository that the chain names."),
                network=_NETWORK,
            ),
            check_launch,
        ),
        Tool(
            "explain_update",
            "What an update changes",
            "What a new version of a repository does to whoever runs it, before it is installed: what the authors say, "
            "which changed code may touch rewards, rules or the program's powers, and what the authors do not name. "
            "It judges by names in the code, so read the lines it points to.",
            _takes(
                ("path",),
                path=_ANYWHERE,
                old=_text("The version that runs now: a commit, tag or branch."),
                new=_text("The version that is offered (default HEAD)."),
                days={
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 3650,
                    "description": "Without `old`: from the version of so many days ago (default 7).",
                },
                netuid={
                    "type": "integer",
                    "description": "Its subnet: adds how the rewards moved after the update.",
                },
            ),
            explain_update,
        ),
        Tool(
            "check_miner_rewards",
            "Miners' rewards that are held back",
            "Which part of the miners' rewards a subnet burns or recycles, by weights or by its owner's split; what "
            "miners, validators and the owner get of all; and the block of a change in the last week.",
            _takes(
                (),
                netuids={
                    "type": "array",
                    "items": {"type": "integer"},
                    "maxItems": 20,
                    "description": "Subnet numbers. Without them, all subnets where it changed.",
                },
            ),
            check_miner_rewards,
        ),
        Tool(
            "check_validators",
            "Who decides the miners' pay",
            "Whose scores decide what a subnet's miners are paid, what the others would pay, what somebody "
            "new needs, and who could take it over.",
            _takes(
                ("netuid",),
                netuid=_SUBNET,
                days={
                    "type": "integer",
                    "minimum": 0,
                    "maximum": 30,
                    "description": "Days before to look at too (default 7).",
                },
                network=_NETWORK,
            ),
            check_validators,
        ),
        Tool(
            "show_subnet_rules",
            "A subnet's rules and their changes",
            "A subnet's settings in plain words, what most others have, and what was changed in which block.",
            _takes(
                ("netuid",),
                netuid=_SUBNET,
                days={
                    "type": "integer",
                    "minimum": 0,
                    "maximum": 90,
                    "description": "Days back (default 30).",
                },
                network=_NETWORK,
            ),
            show_subnet_rules,
        ),
        Tool(
            "explain_miner_pay",
            "Why a miner's pay changed",
            "A miner's last payout beside an earlier one: what all get, its part, whose scores moved it, which rules "
            "changed, and who loses a place first.",
            _takes(
                ("netuid", "miner"),
                netuid=_SUBNET,
                miner={"type": "string", "description": "Its UID, or the address of its hotkey."},
                days={
                    "type": "integer",
                    "minimum": 1,
                    "maximum": why.MOST_DAYS,
                    "description": "Days back (default 1).",
                },
                network=_NETWORK,
            ),
            explain_miner_pay,
        ),
        Tool(
            "check_before_joining",
            "Before a miner joins a subnet",
            "What a place on a subnet costs, how many of the last who came earned that back or lost it, what places "
            "get today, who decides, and which rules changed.",
            _takes(
                ("netuid",),
                netuid=_SUBNET,
                cost={
                    "type": "number",
                    "minimum": 0,
                    "maximum": joining.MOST_TAO,
                    "description": "Machine cost in TAO a day.",
                },
                network=_NETWORK,
            ),
            check_before_joining,
        ),
        Tool(
            "show_newcomers",
            "What became of new miners",
            "How many miners took a place on a subnet, how many were paid and how soon, and how many "
            "pushed out unpaid.",
            _takes(
                ("netuid",),
                netuid=_SUBNET,
                days={
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 90,
                    "description": "Days back (default 30).",
                },
                network=_NETWORK,
            ),
            show_newcomers,
        ),
        Tool(
            "show_subnet_timeline",
            "One subnet over months",
            "When a subnet began or stopped to hold back its miners' rewards, the block of each step, changes of its "
            "owner's split, and what was committed to its main branch in the week before.",
            _takes(
                ("netuid",),
                netuid=_SUBNET,
                days={
                    "type": "integer",
                    "minimum": 14,
                    "maximum": 365,
                    "description": "How far back (default 90).",
                },
            ),
            show_subnet_timeline,
        ),
    )
}
