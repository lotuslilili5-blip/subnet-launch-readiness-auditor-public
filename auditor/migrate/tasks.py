"""``migrate tasks``: what is left of a migration, as tasks an AI coding tool can execute.

The list is what ``migrate verify`` reports (remaining findings, verification
failures, missing logging setup) plus the work around the generated scaffold:
porting each handler, blacklist and dendrite call to it, checking its models,
wiring the axon and dendrite to it, retiring the Synapse classes and every
import of their module, and declaring the packages it imports. Each task has its
place and code, the 11.3 target with its signature (from the committed 11.3
index, or from the generated scaffold file, on disk or offered), what changes,
what to do, the rules every task keeps and the command that accepts the result.
Nothing in the target is imported, run or written.
"""

from __future__ import annotations

import ast
import posixpath
import re
import warnings
from dataclasses import dataclass, replace
from pathlib import Path

from auditor.files import MAX_BYTES, Repo, load_repo
from auditor.invocation import quoted, started_as
from auditor.model import Evidence
from auditor.secrets import safe_snippet

from .adapted import Copies, own_code
from .deps import find_pins, pin_file_kind
from .rewrite import CODE_RULES, EARLY_USE, LOGGER_TAKEN, LOGGING_TAKEN, STAR_IMPORT, plan_file
from .rules import RULES
from .scaffold import ScaffoldResult, ScaffoldTask, output_paths, plan_scaffold, route_names, select_synapses
from .scan import DEP_TARGET, Finding, Sdk, _in_tests, _signature_text, load_sdk
from .synapses import Protocol, find_protocol
from .verify import VerifyResult, _import_candidates, _modules, _suffixes, verify_repo

PHASES: tuple[tuple[str, str], ...] = (
    ("fix", "Fix what verify rejects"),
    ("models", "Check the generated request and response models"),
    ("server", "Serve requests with the generated server"),
    ("client", "Send requests with the generated client"),
    ("chain", "Chain client, metagraph and wallet"),
    ("config", "Command-line configuration"),
    ("logging", "Logging"),
    ("retire", "Retire the bittensor 10 protocol"),
    ("tests", "Tests"),
    ("check", "Check by hand"),
    ("dependencies", "Dependencies"),
)
_PHASE_INDEX = {phase: index for index, (phase, _heading) in enumerate(PHASES)}

PROHIBITIONS: tuple[tuple[str, str], ...] = (
    (
        "keep-functionality",
        "Do not delete functionality: everything the bittensor 10 code did (each request it answered, each "
        "check, retry, metric and command-line flag) keeps a bittensor 11 equivalent, unless the task says "
        "there is none.",
    ),
    (
        "no-hidden-errors",
        "Do not swallow errors with try/except: no bare except or except Exception that hides a failure. "
        "Where a bittensor 11 call now raises (ChainError, AuthError) instead of returning a failure, handle "
        "it where the old return value was checked.",
    ),
    ("no-v10-calls", "Leave no bittensor 10 call behind: `migrate verify` must not list any."),
    (
        "only-v11-names",
        "Use only names bittensor 11.3 has: the targets below come from its index, and `migrate verify` "
        "rejects names and keyword arguments it lacks.",
    ),
    (
        "keep-scaffold",
        "Keep each generated route as generated: it reads the raw body, verifies it with "
        "bittensor.http_auth.verify, checks the caller, and only then parses the body and calls your "
        "handler. `migrate verify` fails a route that changes this.",
    ),
)

_PHASE_BY_RULE = {
    **dict.fromkeys(("A-LOG-CALL", "A-LOG-LEVEL", "A-LOG-IMPORT", "B-LOG-ARGS", "B-LOG-CONFIG", "B-LOG-SETUP"), "logging"),
    **dict.fromkeys(
        ("A-BLOCK", "B-ASYNC", "B-SUBTENSOR", "B-METAGRAPH", "B-SIGNATURE", "B-MOVED", "B-WALLET", "B-MODULE",
         "B-UNKNOWN"),
        "chain",
    ),
    **dict.fromkeys(("A-DEP-PIN", "B-DEP-OPEN", "B-DEP-SUPERSEDED", "B-DEP-LOCK",
                     "B-DEP-INSTALL", "B-DEP-IMAGE"), "dependencies"),
    "C-NEURON": "server",
    "C-CONFIG": "config",
    "C-MOCK": "tests",
    "U-DYNAMIC": "check",
}
_AUTOMATIC_CODE = frozenset({"A-LOG-CALL", "A-LOG-LEVEL", "A-LOG-IMPORT", "A-BLOCK"})
_CALLABLE = frozenset({"class", "function", "method"})

_MODEL_KINDS = frozenset({"deserialize", "method", "hash-fields", "dropped", "unresolved-name", "bittensor-type",
                          "field-side"})
_FIELD_KINDS = frozenset({"unresolved-name", "bittensor-type", "field-side"})
_CLIENT_KINDS = frozenset({"call-site"})
_SCAFFOLD_CHANGE = {
    "forward": "bittensor 11.3 has no axon: the generated server calls Handlers.{route} with a verified "
    "{name}Request and the caller, and sends back the {name}Response it returns.",
    "blacklist": "bittensor 11.3 has no blacklist_fn: each generated route asks check_caller whether the "
    "verified caller may call.",
    "priority": "bittensor 11.3 has no priority_fn: the generated server does not rank requests.",
    "verify-fn": "bittensor 11.3 has no verify_fn: each generated route verifies the btauth/1 signature of the "
    "raw body itself.",
    "call-site": "bittensor 11.3 has no dendrite: query_{route} signs the request body for each receiving miner "
    "and posts it.",
    "streaming": "bittensor 11.3 has no StreamingSynapse and no streaming axon.",
    "not-attached": "bittensor 11.3 has no Synapse: the scaffold covers the Synapses an axon here serves.",
    "attach": "bittensor 11.3 has no axon.attach: each served Synapse becomes a route of the generated server.",
    "conflict": "bittensor 11.3 has no Synapse, and the scaffold for {source} was not generated.",
    "self-check": "bittensor 11.3 has no Synapse, and part of the scaffold for {source} was not generated.",
}
_MODELS_CHANGE = (
    "bittensor 11.3 has no Synapse: {name} becomes {name}Request (what the validator sends) and "
    "{name}Response (what the miner returns), plain pydantic models."
)
_DENDRITE_CHANGE = "bittensor 11.3 has no dendrite: each request body is signed for its receiving miner and posted over HTTP."
_SIGN = "bittensor.http_auth.sign"
_VERIFY = "bittensor.http_auth.verify"
_SERVE = "bittensor.ServeAxon"
_SCAFFOLD_PACKAGES = (
    ("fastapi", "the server"),
    ("httpx", "the client"),
    ("pydantic", "the models, server and client"),
)


@dataclass(frozen=True)
class Task:
    """One change to make. ``line`` is where it was when the list was made."""

    id: str
    phase: str
    kind: str  # the rule id for a finding, else what the task is about
    path: str
    line: int
    snippet: str  # the source line, redacted
    change: str  # what changes in bittensor 11.3
    action: str  # what to do
    target: str | None = None  # 11.3 dotted name, or "<file>:<symbol>" in a generated file
    signature: str | None = None
    tier: str | None = None
    in_tests: bool = False


@dataclass(frozen=True)
class TaskList:
    target: str
    baseline: str | None
    tasks: tuple[Task, ...]
    before: tuple[str, ...]  # steps to take before the tasks
    acceptance: str  # the command that accepts the result
    scaffold: bool  # scaffold files exist or are offered (adds the keep-scaffold rule)
    sdk_from: str
    sdk_to: str
    instead: str = ""  # the command that keeps the code, as long as neither way to 11 is taken

    @property
    def exit_code(self) -> int:
        return 1 if self.tasks else 0

    def files(self) -> list[str]:
        return sorted({task.path for task in self.tasks})

    def prohibitions(self) -> tuple[tuple[str, str], ...]:
        return PROHIBITIONS if self.scaffold else PROHIBITIONS[:-1]

    @property
    def relist(self) -> str:
        """The command that makes this list again (``acceptance`` with ``tasks`` for ``verify``)."""
        return self.acceptance.replace(" migrate verify ", " migrate tasks ", 1)


def build_tasks(
    root: Path,
    *,
    baseline: Path | None = None,
    target: str | None = None,
    baseline_label: str | None = None,
    verified: VerifyResult | None = None,
) -> TaskList:
    """The tasks left in ``root``; with ``baseline`` (the code before), also what verify compares.
    ``verified`` is ``verify_repo(root, baseline=baseline)`` when the caller has it already."""
    label = target if target is not None else str(root)
    base_label = None if baseline is None else (baseline_label if baseline_label is not None else str(baseline))
    sdk = load_sdk()
    result = verified if verified is not None else verify_repo(root, baseline=baseline)
    everything = load_repo(root)
    repo = own_code(everything)
    protocol = find_protocol(repo, sdk)
    plan = plan_scaffold(root, sdk, repo=repo, protocol=protocol)
    source = _Source(root)
    network = _Network(root, repo, sdk, protocol, plan, source)
    has_scaffold = bool(result.scaffold) or bool(plan.files)
    apply_cmd = f"{started_as()} migrate apply {quoted(label)} --write"
    offered_paths = {generated.path for generated in plan.files}
    tasks = [
        task for task in _verify_tasks(source, result, apply_cmd)
        if not (task.kind == "missing-scaffold" and task.path in offered_paths)
    ]
    declined = _declined(root, sdk, result.scan.findings, Copies.of(everything))
    introduced = set(result.introduced)
    for finding in result.scan.findings:
        if finding not in introduced:
            reason = declined.get(_key(finding))
            task = network.finding_task(_finding_task(sdk, finding, apply_cmd, source, reason), finding)
            if task is not None:
                tasks.append(task)
    tasks += _logging_tasks(result)
    tasks += network.tasks(has_scaffold)
    before: list[str] = []
    automatic = sum(
        1 for finding in result.scan.findings if finding.rule in _AUTOMATIC_CODE and _key(finding) not in declined
    )
    offered = [generated.path for generated in plan.files]
    if automatic or offered:
        does = []
        if automatic:
            does.append(f"makes the {automatic} change{'s' if automatic != 1 else ''} marked Automatic below")
        if offered:
            does.append(f"generates {', '.join(offered)}, the files the models, server and client tasks below name")
        command = apply_cmd + (" --scaffold" if offered else "")
        before.append(f"Run `{command}` first: it {' and '.join(does)}. Then make this list again; line numbers move.")
    if baseline is None:
        before.append(
            "Keep a copy of the code from before the migration and pass it with --baseline, here and to verify: "
            "without it the logging setup, the expected scaffold files and imports of deleted modules are not checked."
        )
    acceptance = f"{started_as()} migrate verify {quoted(label)}" + (
        f" --baseline {quoted(base_label)}" if base_label else ""
    )
    return TaskList(
        target=label,
        baseline=base_label,
        tasks=_numbered(tasks),
        before=tuple(before),
        acceptance=acceptance,
        scaffold=has_scaffold,
        sdk_from=result.scan.sdk_from,
        sdk_to=result.scan.sdk_to,
        instead=f"{started_as()} migrate apply {quoted(label)} --adapter"
        if result.scan.wants_adapter and not result.scaffold
        else "",
    )


def signature_of(sdk: Sdk, ref: str) -> str | None:
    """How ``ref`` is called in 11.3: ``path(params)``, or the path and its kind."""
    symbol = sdk.r11(ref)
    if symbol is None:
        return None
    if symbol.kind in _CALLABLE and symbol.params is not None:
        return f"{ref}({_signature_text(symbol.params)})"
    if symbol.kind == "external":
        return f"{ref} (native extension: its members are not indexed)"
    return f"{ref} ({symbol.kind})"


# --------------------------------------------------------------------------
# findings
# --------------------------------------------------------------------------


def _key(finding: Finding) -> tuple[str, str, int, int]:
    return finding.rule, finding.path, finding.line, finding.col


def _declined(
    root: Path, sdk: Sdk, findings: tuple[Finding, ...], copies: Copies
) -> dict[tuple[str, str, int, int], str]:
    """The tier-A code findings `migrate apply` would leave as they are, with its reason for each."""
    declined: dict[tuple[str, str, int, int], str] = {}
    for rel in sorted({finding.path for finding in findings if finding.rule in CODE_RULES}):
        try:
            data = (root / rel).read_bytes()
        except OSError:
            continue
        for finding, reason in plan_file(sdk, rel, data, copies).declined:
            declined[_key(finding)] = reason
    return declined


def _finding_task(sdk: Sdk, finding: Finding, apply_cmd: str, source: _Source, declined: str | None = None) -> Task:
    phase = "tests" if finding.in_tests else _PHASE_BY_RULE.get(finding.rule, "check")
    action = _do(source, finding)
    if finding.rule == "A-DEP-PIN":
        action = (
            f"Last: once no other task is left, run `{apply_cmd}` again; it pins {DEP_TARGET} when nothing else "
            f"remains. Or change the pin to {DEP_TARGET} yourself."
        )
    elif finding.tier == "A":
        by_hand = action[0].lower() + action[1:] if action.startswith(_PHRASES) else action
        if declined is not None and finding.rule in _LOG_CALL_RULES:
            action = f"By hand: `{apply_cmd}` leaves this one ({declined}). {_log_by_hand(source, finding, declined, by_hand)}"
        elif declined is not None:
            action = f"By hand: `{apply_cmd}` leaves this one ({declined}). Then {by_hand}"
        else:
            action = f"Automatic: `{apply_cmd}` makes this change; if it reports it could not, make it by hand: {by_hand}"
            if finding.rule in _LOG_CALL_RULES:
                action += f" The module needs {_STD_LOGGER} after its imports, before the first log call."
    return Task(
        id="",
        phase=phase,
        kind=finding.rule,
        path=finding.path,
        line=finding.line,
        snippet=finding.code,
        change=finding.message,
        action=action,
        target=finding.v11_ref,
        signature=signature_of(sdk, finding.v11_ref) if finding.v11_ref else None,
        tier=finding.tier,
        in_tests=finding.in_tests,
    )


_PHRASES = ("Replace ", "Change ", "Import ")
_LOG_CALL_RULES = frozenset({"A-LOG-CALL", "A-LOG-LEVEL"})
_STD_LOGGER = "`import logging` and `logger = logging.getLogger(__name__)`"
_RENAMED_LOGGING = "`import logging as std_logging` and `logger = std_logging.getLogger(__name__)`"


def _log_by_hand(source: _Source, finding: Finding, reason: str, by_hand: str) -> str:
    """What to do by hand for a log call `apply` declined, fitted to its reason."""
    if reason == LOGGER_TAKEN:
        old, new = source.span(finding), finding.suggestion
        if old is not None and new.startswith("logger."):
            by_hand = f"replace {_code(old)} with {_code('log.' + new[len('logger.'):])}."
        else:
            by_hand = "call it in place of bt.logging, with the same message and level."
        return ("Log through a standard-library logger under a free name: add `import logging` and "
                f"`log = logging.getLogger(__name__)` after the imports (or another free name), then {by_hand}")
    if reason == LOGGING_TAKEN:
        return f"Import the standard module under another name: add {_RENAMED_LOGGING} after the imports, then {by_hand}"
    if reason == STAR_IMPORT:
        return f"Add {_RENAMED_LOGGING} after the star import, so it cannot rebind them, then {by_hand}"
    if reason == EARLY_USE:
        return f"Add {_STD_LOGGER} above the first log call, then {by_hand}"
    return f"Make sure the module defines {_STD_LOGGER} before its first log call, then {by_hand}"


def _do(source: _Source, finding: Finding) -> str:
    """What to do for ``finding``: its rule's advice, or the replacement the scan computed, as old -> new."""
    rule = RULES.get(finding.rule)
    generic = rule.suggestion if rule is not None else ""
    if finding.rule == "B-SIGNATURE":
        return generic  # its suggestion is the 11.3 signature, which the task carries as its signature
    text = finding.suggestion
    if not text or text == generic or text == "<redacted>" or not _is_code(text):
        return text
    if text.startswith(("import ", "from ")):
        return f"Import it with {_code(text)} instead."
    old = source.span(finding)
    if old is not None:
        text, note = _bind_client(old, text)
        return f"Replace {_code(old)} with {_code(text)}{note}."
    where = f"line {finding.line}" if finding.end_line == finding.line else f"lines {finding.line}-{finding.end_line}"
    return f"Change the flagged code ({where}) to {_code(text)}."


_CLIENT = re.compile(r"(?<![\w.])subtensor(?=\.)")


def _bind_client(old: str, new: str) -> tuple[str, str]:
    """``new`` with its bare `subtensor` (the rules' name for the bittensor 11 client) bound: to the old call's
    ``subtensor=`` argument when it has one, else explained in the returned note; unchanged when the old code
    already uses that name."""
    def names(text: str) -> tuple[set[str], ast.AST | None]:
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                tree = ast.parse(text.strip())
        except (SyntaxError, ValueError):
            return set(), None
        return {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}, tree

    new_names, _ = names(new)
    old_names, old_tree = names(old)
    if "subtensor" not in new_names or "subtensor" in old_names:
        return new, ""
    if old_tree is not None:
        for node in ast.walk(old_tree):
            if isinstance(node, ast.Call):
                for keyword in node.keywords:
                    client = ast.get_source_segment(old.strip(), keyword.value) if keyword.arg == "subtensor" else None
                    if client and "\n" not in client:
                        return _CLIENT.sub(lambda _m: client, new), ""
    return new, ", where `subtensor` is your bittensor 11 client (a bittensor.Subtensor)"


def _is_code(text: str) -> bool:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            ast.parse(text)
    except (SyntaxError, ValueError):
        return False
    return True


def _code(text: str) -> str:
    """``text`` as inline Markdown code, whatever backticks it holds."""
    if "`" not in text:
        return f"`{text}`"
    fence = "`" * (max(len(run) for run in re.findall(r"`+", text)) + 1)
    return f"{fence} {text} {fence}"


# --------------------------------------------------------------------------
# verification failures and logging
# --------------------------------------------------------------------------


def _verify_tasks(source: _Source, result: VerifyResult, apply_cmd: str) -> list[Task]:
    sdk = load_sdk()
    tasks = [
        replace(
            _finding_task(sdk, finding, apply_cmd, source),
            phase="fix",
            kind="introduced",
            change=f"The migration introduced this ({finding.rule}): {finding.message}",
        )
        for finding in result.introduced
    ]
    compiled = "It compiled before the migration." if result.baseline is not None else ""
    for item in result.broken:
        tasks.append(_place_task(
            source, item, "broken",
            change=f"{item.path} does not compile: {item.message}",
            action=f"Fix it so it compiles again. {compiled}".strip(),
        ))
    for problem in result.integrity:
        tasks.append(_place_task(
            source, problem, "integrity",
            change=problem.message,
            action="Undo this change: restore the code `migrate apply --scaffold` generated in a scaffold file, "
            "or remove the change anywhere else.",
        ))
    for path in result.missing:
        tasks.append(Task(
            id="", phase="fix", kind="missing-scaffold", path=path, line=1, snippet="",
            change="The code before the migration serves Synapses that `migrate apply --scaffold` generates this "
            "file for, and it is gone.",
            action=f"Restore it from version control. While the bittensor 10 protocol module still exists, "
            f"`{apply_cmd} --scaffold` creates it again (it never overwrites).",
        ))
    for item in result.deleted_imports:
        tasks.append(_place_task(
            source, item, "deleted-import",
            change=f"This {item.message}: the import raises when the program runs.",
            action="Import the replacement instead (for the retired protocol module: the generated models and "
            "query functions), or remove the import.",
        ))
    for item in result.scan.adapter.problems if result.scan.adapter is not None else ():
        tasks.append(_place_task(
            source, item, "adapter",
            change=item.message,
            action=f"Run `{apply_cmd} --adapter`, which writes the adapter's files where the imports find them, "
            "or correct the import by hand. Never edit the adapter's own files.",
        ))
    return tasks


def _logging_tasks(result: VerifyResult) -> list[Task]:
    if not result.logging_missing:
        return []
    entries = list(result.logging.entries) if result.logging is not None else []
    change = (
        "The code before the migration logged through bt.logging, which showed INFO and DEBUG once switched on. "
        "The standard library shows nothing below WARNING until logging is configured where the program starts."
    )
    return [
        Task(
            id="", phase="logging", kind="logging-setup", path=path, line=1, snippet="",
            change=change, action=RULES["B-LOG-SETUP"].suggestion,
        )
        for path in entries or ["."]
    ]


def _place_task(source: _Source, item: Evidence, kind: str, *, change: str, action: str) -> Task:
    return Task(
        id="", phase="fix", kind=kind, path=item.path, line=item.line,
        snippet=source.line(item.path, item.line), change=change, action=action,
    )


class _Source:
    """The target's files as text, each read once per task list."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self._lines: dict[str, list[str]] = {}

    def lines(self, rel: str) -> list[str]:
        if rel not in self._lines:
            path = self.root / rel
            try:
                if not path.is_file() or path.stat().st_size > MAX_BYTES:
                    self._lines[rel] = []
                else:
                    self._lines[rel] = path.read_bytes().decode("utf-8", errors="replace").splitlines()
            except OSError:
                self._lines[rel] = []
        return self._lines[rel]

    def line(self, rel: str, number: int) -> str:
        """The redacted text of ``rel`` at line ``number`` (1-based), or ""."""
        lines = self.lines(rel)
        return safe_snippet(lines[number - 1]) if 1 <= number <= len(lines) else ""

    def span(self, finding: Finding) -> str | None:
        """The code a one-line finding flags (its columns are UTF-8 byte offsets), or None."""
        lines = self.lines(finding.path)
        if finding.end_line != finding.line or not 1 <= finding.line <= len(lines):
            return None
        data = lines[finding.line - 1].encode("utf-8")
        piece = data[finding.col:finding.end_col].decode("utf-8", errors="replace").strip()
        if not piece or len(piece) > 120 or safe_snippet(piece, limit=len(piece) + 1) == "<redacted>":
            return None
        return piece


def _numbered(tasks: list[Task]) -> tuple[Task, ...]:
    ordered = sorted(tasks, key=lambda t: (_PHASE_INDEX[t.phase], t.path, t.line, t.kind))
    return tuple(replace(task, id=f"T{number}") for number, task in enumerate(ordered, start=1))


# --------------------------------------------------------------------------
# the network layer: the scaffold, the axon and dendrite, retiring the protocol
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class _Scaffold:
    """The generated files of one protocol module: path and parsed text (None when neither on disk nor offered)."""

    models: tuple[str, ast.Module | None]
    server: tuple[str, ast.Module | None]
    client: tuple[str, ast.Module | None]
    routes: tuple[tuple[str, str], ...]  # (Synapse name, route)


class _Network:
    def __init__(
        self, root: Path, repo: Repo, sdk: Sdk, protocol: Protocol, plan: ScaffoldResult, source: _Source
    ) -> None:
        self.root = root
        self.source = source
        self.repo = repo
        self.sdk = sdk
        self.plan = plan
        self.synapses = [s for s in protocol.synapses if not s.in_tests]
        groups, _tasks = select_synapses(protocol)
        offered = {generated.path: generated.text for generated in plan.files}
        self.scaffolds: dict[str, _Scaffold] = {}
        self.served: set[tuple[str, str]] = set()
        for source in sorted(groups):
            paths = output_paths(source)
            routes = tuple((synapse.name, route) for synapse, route in route_names(groups[source]))
            self.served |= {(source, name) for name, _route in routes}
            self.scaffolds[source] = _Scaffold(
                *(self._generated(paths[kind], offered) for kind in ("models", "server", "client")), routes=routes
            )
        self.modules = {_module_of(s.path): s.path for s in self.synapses}  # protocol module -> its file
        self._owner_map: dict[str, set[str]] | None = None
        self.spans = self._class_spans()

    # -- reading the generated files -------------------------------------------

    def _generated(self, path: str, offered: dict[str, str]) -> tuple[str, ast.Module | None]:
        text = offered.get(path)
        if text is None and (self.root / path).is_file():
            text = self.repo.text(Path(path))
        return path, (_parse(text) if text is not None else None)

    def _available(self, kind: str) -> list[tuple[str, ast.Module, tuple[tuple[str, str], ...]]]:
        found = []
        for scaffold in self.scaffolds.values():
            path, tree = getattr(scaffold, kind)
            if tree is not None:
                found.append((path, tree, scaffold.routes))
        return found

    # -- findings ------------------------------------------------------------

    def finding_task(self, task: Task, finding: Finding) -> Task | None:
        """``task`` for ``finding``, rewritten when it is part of the network layer; None when another task covers it."""
        if finding.rule != "C-NEURON":
            return task
        if any(start <= finding.line < end for start, end in self.spans.get(finding.path, ())):
            return None  # the retire-class task of that Synapse covers its class header
        phase = "tests" if finding.in_tests else None
        if finding.v11_ref == _SERVE:
            return replace(task, kind="wire-server", phase=phase or "server", **self._wire_server(finding.path))
        if finding.v11_ref == _SIGN:
            return replace(task, kind="wire-client", phase=phase or "client", **self._wire_client(finding.path))
        return replace(task, phase=phase or "retire")

    def _sources_used(self, path: str) -> set[str]:
        """The protocol files ``path`` uses: it defines, handles or sends their Synapses, or imports them."""
        used = {
            s.path for s in self.synapses
            if s.path == path or any(h.path == path for h in s.handlers) or any(c.path == path for c in s.call_sites)
        }
        if self.modules:
            tree = _parse(self.repo.text(Path(path)))
            if tree is not None:
                used |= {self.modules[module] for _line, _written, module in self._protocol_loads(tree, Path(path), self._owners())}
        return used

    def _for_file(self, kind: str, path: str) -> tuple[list[tuple[str, ast.Module, tuple[tuple[str, str], ...]]], str]:
        """The generated ``kind`` files for the protocols ``path`` uses (all of them when it names none), and
        the words that name those protocols' Synapses when none was generated."""
        used = self._sources_used(path)
        if not used:
            return self._available(kind), "here"
        found = []
        for source in sorted(used):
            scaffold = self.scaffolds.get(source)
            if scaffold is not None:
                generated, tree = getattr(scaffold, kind)
                if tree is not None:
                    found.append((generated, tree, scaffold.routes))
        names = sorted({s.name for s in self.synapses if s.path in used})
        return found, f"for {', '.join(names)}" if names else "here"

    def _wire_server(self, path: str) -> dict[str, str | None]:
        servers, which = self._for_file("server", path)
        if not servers:
            return {
                "target": _SERVE,
                "signature": signature_of(self.sdk, _SERVE),
                "action": f"No server was generated {which}: serve each request from your own HTTP route (for example "
                "FastAPI) that reads the raw body and calls bittensor.http_auth.verify on it before anything else, "
                "run the app with an ASGI server such as uvicorn, and publish ip:port on chain with "
                "`await client.execute(bittensor.ServeAxon(netuid=..., ip=..., port=...), wallet)` "
                "(replaces axon.serve).",
            }
        path, tree, _routes = servers[0]
        headers = [_header(_find(tree, name)) for name in ("create_app", "create_router", "publish_endpoint")]
        names = ", ".join(p for p, _tree, _r in servers)
        return {
            "target": f"{path}:create_app",
            "signature": "\n".join(h for h in headers if h) or None,
            "action": f"Replace the axon (its construction and its attach, serve, start and add_args calls) with the "
            f"generated server in {names}: build the app with create_app(...), which passes its keyword arguments "
            "to create_router: your hotkey, a function that returns the synced metagraph and your Handlers "
            "implementation; run it with an ASGI server such as "
            "uvicorn (`await uvicorn.Server(uvicorn.Config(app, host=..., port=...)).serve()` inside your event "
            "loop); and publish ip:port on chain with publish_endpoint(...), which replaces axon.serve.",
        }

    def _wire_client(self, path: str) -> dict[str, str | None]:
        clients, which = self._for_file("client", path)
        if not clients:
            return {
                "target": _SIGN,
                "signature": signature_of(self.sdk, _SIGN),
                "action": f"No client was generated {which}: sign each JSON request body with bittensor.http_auth.sign "
                "(receiver_ss58 = the receiving miner's hotkey) and POST it to the endpoint the miner published "
                "(MetagraphNeuron.axon); treat a failed or invalid answer as no answer.",
            }
        headers = [
            _header(_find(tree, f"query_{route}")) for _path, tree, routes in clients for _name, route in routes
        ]
        path, _tree, routes = clients[0]
        names = ", ".join(p for p, _tree, _r in clients)
        return {
            "target": f"{path}:query_{routes[0][1]}" if routes else path,
            "signature": "\n".join(h for h in headers if h) or None,
            "action": f"Drop the dendrite: send each request with the query_* functions in {names}. Each signs the "
            "body for its receiving miner with bittensor.http_auth.sign and posts it to the endpoint the miner "
            "published; pass them the wallet the dendrite was built with.",
        }

    # -- the tasks of the network layer -------------------------------------

    def tasks(self, has_scaffold: bool) -> list[Task]:
        tasks = [self._scaffold_task(item) for item in self.plan.tasks]
        tasks += self._unserved_calls()
        tasks += self._retire_classes()
        tasks += self._import_tasks()
        if has_scaffold:
            tasks += self._dependency_tasks()
        return tasks

    def _scaffold_task(self, item: ScaffoldTask) -> Task:
        if item.kind in _MODEL_KINDS:
            phase, change = "models", _MODELS_CHANGE
        else:
            phase = "client" if item.kind in _CLIENT_KINDS else "server"
            change = _SCAFFOLD_CHANGE.get(item.kind, "bittensor 11.3 has no Synapse, axon or dendrite.")
        in_tests = _in_tests(item.path)
        target, signature = self._scaffold_target(item)
        if item.kind == "streaming":
            target, signature = _VERIFY, signature_of(self.sdk, _VERIFY)
        return Task(
            id="", phase="tests" if in_tests else phase, kind=item.kind, path=item.path, line=item.line,
            snippet=self.source.line(item.path, item.line),
            change=change.format(name=item.synapse or "", route=item.route or "", source=item.source or ""),
            action=item.message, target=target, signature=signature, in_tests=in_tests,
        )

    def _scaffold_target(self, item: ScaffoldTask) -> tuple[str | None, str | None]:
        scaffold = self.scaffolds.get(item.source or "")
        if scaffold is None:
            return None, None
        if item.kind == "forward":
            (path, tree), symbol = scaffold.server, f"Handlers.{item.route}"
        elif item.kind in ("blacklist", "verify-fn"):
            (path, tree), symbol = scaffold.server, "check_caller"
        elif item.kind == "call-site":
            (path, tree), symbol = scaffold.client, f"query_{item.route}"
        elif item.kind in _MODEL_KINDS:
            return self._model_target(item, scaffold)
        else:
            return None, None
        if tree is None:
            return None, None
        return f"{path}:{symbol}", _header(_find(tree, symbol))

    def _model_target(self, item: ScaffoldTask, scaffold: _Scaffold) -> tuple[str | None, str | None]:
        path, tree = scaffold.models
        if tree is None or item.synapse is None:
            return None, None
        request, response = _find(tree, f"{item.synapse}Request"), _find(tree, f"{item.synapse}Response")
        model = f"{item.synapse}Response" if item.kind == "deserialize" else f"{item.synapse}Request"
        if item.kind in _FIELD_KINDS:
            field = self._field_name(item)
            if field is not None and field in _model_fields(response) and field not in _model_fields(request):
                model = f"{item.synapse}Response"
        lines = [_model_text(node) for node in (request, response) if isinstance(node, ast.ClassDef)]
        return f"{path}:{model}", "\n".join(lines) or None

    def _field_name(self, item: ScaffoldTask) -> str | None:
        for synapse in self.synapses:
            if synapse.path == item.source and synapse.name == item.synapse:
                return next((f.name for f in synapse.fields if (f.path, f.line) == (item.path, item.line)), None)
        return None

    def _unserved_calls(self) -> list[Task]:
        """Call sites of Synapses with no generated client function (Minor 16: sent but not served here)."""
        tasks = []
        for synapse in self.synapses:
            if (synapse.path, synapse.name) in self.served:
                continue
            why = "it is a StreamingSynapse" if synapse.streaming else "no axon in this repository serves it"
            for call in synapse.call_sites:
                in_tests = _in_tests(call.path)
                tasks.append(Task(
                    id="", phase="tests" if in_tests else "client", kind="call-site", path=call.path,
                    line=call.line, snippet=self.source.line(call.path, call.line), change=_DENDRITE_CHANGE,
                    action=f"No client function was generated for {synapse.name}: {why}. Sign the JSON request body "
                    "with bittensor.http_auth.sign (receiver_ss58 = the receiving miner's hotkey) and POST it to the "
                    "endpoint the miner published (MetagraphNeuron.axon), as the generated query_* functions do; "
                    "treat a failed or invalid answer as no answer.",
                    target=_SIGN, signature=signature_of(self.sdk, _SIGN), in_tests=in_tests,
                ))
        return tasks

    def _retire_classes(self) -> list[Task]:
        tasks = []
        for synapse in self.synapses:
            scaffold = self.scaffolds.get(synapse.path) if (synapse.path, synapse.name) in self.served else None
            models, models_tree = scaffold.models if scaffold is not None else (None, None)
            target = signature = None
            if scaffold is not None and models_tree is not None:
                route = dict(scaffold.routes)[synapse.name]
                target = f"{models}:{synapse.name}Request"
                nodes = [_find(models_tree, f"{synapse.name}{side}") for side in ("Request", "Response")]
                signature = "\n".join(_model_text(n) for n in nodes if isinstance(n, ast.ClassDef)) or None
                action = (
                    f"Delete class {synapse.name} once {synapse.name}Request and {synapse.name}Response in {models}, "
                    f"Handlers.{route} in {scaffold.server[0]} and query_{route} in {scaffold.client[0]} replace "
                    "it and nothing imports it any more (the retire-import tasks). Delete the module when nothing "
                    "in it is still used."
                )
            elif synapse.streaming:
                action = (f"Delete class {synapse.name} once your own streaming route replaces it (its streaming "
                          "task) and nothing imports it any more.")
            elif (synapse.path, synapse.name) in self.served:
                action = (f"Delete class {synapse.name} once the scaffold its conflict or self-check task asks for "
                          "replaces it and nothing imports it any more.")
            elif synapse.is_base:
                action = (f"Delete class {synapse.name} once nothing extends or uses it: the generated models of "
                          "the Synapses that extend it carry its fields.")
            else:
                action = (f"Delete class {synapse.name} once nothing uses it: no axon here serves it, so it has no "
                          "generated replacement (its not-attached task). If it is still sent, port its call sites "
                          "(their call-site tasks).")
            tasks.append(Task(
                id="", phase="retire", kind="retire-class", path=synapse.path, line=synapse.line,
                snippet=self.source.line(synapse.path, synapse.line),
                change=f"bittensor 11.3 has no Synapse: class {synapse.name} fails as soon as its module is "
                "imported.",
                action=action, target=target, signature=signature,
            ))
        return tasks

    def _class_spans(self) -> dict[str, list[tuple[int, int]]]:
        """Per protocol file, the lines of each Synapse class header (a C-NEURON finding there is the class itself)."""
        lines = {(s.path, s.line) for s in self.synapses}
        spans: dict[str, list[tuple[int, int]]] = {}
        for path in sorted({s.path for s in self.synapses}):
            tree = _parse(self.repo.text(Path(path)))
            if tree is None:
                continue
            for node in ast.walk(tree):
                if isinstance(node, ast.ClassDef) and (path, node.lineno) in lines:
                    end = max(node.lineno + 1, node.body[0].lineno) if node.body else node.lineno + 1
                    spans.setdefault(path, []).append((node.lineno, end))
        return spans

    def _import_tasks(self) -> list[Task]:
        """retire-import and package-import: every place that loads a protocol module."""
        if not self.modules:
            return []
        owners = self._owners()
        skip = set(self.modules.values()) | {
            path for scaffold in self.scaffolds.values() for path, _tree in (scaffold.models, scaffold.server, scaffold.client)
        }
        tasks = []
        for rel in self.repo.py_files():
            path = rel.as_posix()
            if path in skip:
                continue
            tree = _parse(self.repo.text(rel))
            if tree is None:
                continue
            hits: dict[str, tuple[str, list[int]]] = {}
            for line, written, module in self._protocol_loads(tree, rel, owners):
                hits.setdefault(module, (written, []))[1].append(line)
            for module, (written, found) in sorted(hits.items()):
                tasks.append(self._import_task(path, module, written, sorted(set(found))))
        return tasks

    def _owners(self) -> dict[str, set[str]]:
        """Each module path suffix -> the modules of the repository whose path ends with it (built once)."""
        if self._owner_map is None:
            self._owner_map = {}
            for module in _modules(self.repo):
                for suffix in _suffixes(module):
                    self._owner_map.setdefault(suffix, set()).add(module)
        return self._owner_map

    def _protocol_loads(self, tree: ast.Module, rel: Path, owners: dict[str, set[str]]):
        """(line, as written, protocol module) for each import of a protocol module and each use of one as an attribute."""
        bound: dict[str, list[str]] = {}
        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                for line, candidates in _import_candidates(node, rel):
                    hit = self._hit(candidates, owners, rel)
                    if hit is not None:
                        yield line, *hit
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        parts = alias.name.split(".")
                        bound[alias.asname or parts[0]] = parts if alias.asname else parts[:1]
        if not bound:
            return
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute):
                parts = _dotted(node)
                if parts is None or parts[0] not in bound:
                    continue
                names = bound[parts[0]] + parts[1:]
                candidates = [(".".join(names[:size]), "/".join(names[:size]), False) for size in range(len(names), 0, -1)]
                hit = self._hit(candidates, owners, rel)
                if hit is not None:
                    yield node.lineno, *hit

    def _hit(
        self, candidates: list[tuple[str, str, bool]], owners: dict[str, set[str]], rel: Path
    ) -> tuple[str, str] | None:
        """The protocol module an import loads: exact for relative imports; for absolute ones, a module whose
        path ends with it (the one beside the importing file first, as a script finds it) when every module
        that matches is a protocol module."""
        here = rel.parent.as_posix()
        for written, path, exact in candidates:
            if exact:
                if path in self.modules:
                    return written, path
                continue
            found = owners.get(path, set())
            if found and all(module in self.modules for module in found):
                beside = path if here in ("", ".") else f"{here}/{path}"
                return written, beside if beside in found else sorted(found)[0]
        return None

    def _import_task(self, path: str, module: str, written: str, lines: list[int]) -> Task:
        source = self.modules[module]
        names = ", ".join(sorted({s.name for s in self.synapses if s.path == source}))
        scaffold = self.scaffolds.get(source)
        generated = [] if scaffold is None else [p for p, tree in (scaffold.models, scaffold.server, scaffold.client) if tree is not None]
        at = f"line {lines[0]}" if len(lines) == 1 else f"lines {', '.join(map(str, lines))}"
        package = posixpath.dirname(path)
        if posixpath.basename(path) == "__init__.py" and (package == "" or module.startswith(package + "/")):
            files = f", {', '.join(generated)} included" if generated else ""
            return Task(
                id="", phase="retire", kind="package-import", path=path, line=lines[0],
                snippet=self.source.line(path, lines[0]),
                change=f"bittensor 11.3 has no Synapse, so {source} (which defines {names}) fails when it is "
                f"imported; this package imports it ({at}).",
                action=f"Remove this import of {written}: Python runs {path} before any module of the package"
                f"{files}, so while it imports {source} nothing in the package imports under bittensor 11. Where "
                "other code reads the Synapse classes from the package, import the generated models there instead.",
                target=f"{scaffold.models[0]}:{scaffold.routes[0][0]}Request" if generated and scaffold.routes else None,
            )
        in_tests = _in_tests(path)
        if generated and scaffold is not None:
            replacements = (
                f"Use the generated replacements: the {', '.join(n + 'Request/' + n + 'Response' for n, _r in scaffold.routes)} "
                f"models from {scaffold.models[0]}, "
                f"{', '.join('query_' + r for _n, r in scaffold.routes)} from {scaffold.client[0]}, and Handlers and "
                f"check_caller from {scaffold.server[0]}."
            )
            target = f"{scaffold.models[0]}:{scaffold.routes[0][0]}Request" if scaffold.routes else None
        else:
            replacements = "Its Synapses have no generated replacement: port what this file uses from them by hand."
            target = None
        return Task(
            id="", phase="tests" if in_tests else "retire", kind="retire-import", path=path, line=lines[0],
            snippet=self.source.line(path, lines[0]),
            change=f"bittensor 11.3 has no Synapse, so {source} (which defines {names}) fails when it is "
            f"imported; this file loads it ({at}).",
            action=f"Stop loading {written} here. {replacements} Move anything else this file takes from {source} "
            "into a module that stays.",
            target=target, in_tests=in_tests,
        )

    def _dependency_tasks(self) -> list[Task]:
        missing = [(name, user) for name, user in _SCAFFOLD_PACKAGES if not find_pins(self.repo, name)]
        if not missing:
            return []
        pins = find_pins(self.repo)
        if pins:
            path, line = pins[0].path, pins[0].line
        else:
            files = sorted(rel.as_posix() for rel in self.repo.files if pin_file_kind(rel) is not None)
            path, line = (files[0] if files else "requirements.txt"), 1
        listed = ", ".join(f"{name} ({user})" for name, user in missing)
        return [Task(
            id="", phase="dependencies", kind="scaffold-deps", path=path, line=line,
            snippet=self.source.line(path, line),
            change="The generated scaffold imports packages bittensor 11.3 does not install: the server is a "
            "FastAPI app, the client sends with httpx, the models are pydantic models.",
            action=f"Declare {listed} in {path}, and an ASGI server to run the app, such as uvicorn.",
        )]


def _module_of(path: str) -> str:
    """``pkg/protocol.py`` -> ``pkg/protocol``; ``pkg/protocol/__init__.py`` -> ``pkg/protocol``."""
    return posixpath.dirname(path) if posixpath.basename(path) == "__init__.py" else path[: -len(".py")]


def _parse(text: str | None) -> ast.Module | None:
    if text is None:
        return None
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            return ast.parse(text.lstrip("\ufeff"))
    except (SyntaxError, ValueError):
        return None


def _find(tree: ast.Module, dotted: str) -> ast.AST | None:
    """The top-level class or function ``dotted`` names (``Handlers.dummy``: a method), or None."""
    node: ast.AST | None = None
    body: list[ast.stmt] = tree.body
    for part in dotted.split("."):
        node = next((n for n in body if isinstance(n, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
                     and n.name == part), None)
        if node is None:
            return None
        body = node.body if isinstance(node, ast.ClassDef) else []
    return node


def _header(node: ast.AST | None) -> str | None:
    """The ``def`` line of a function as written: ``async def name(args) -> returns``."""
    if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return None
    prefix = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
    returns = f" -> {ast.unparse(node.returns)}" if node.returns is not None else ""
    return f"{prefix} {node.name}({ast.unparse(node.args)}){returns}"


def _model_fields(node: ast.AST | None) -> list[str]:
    if not isinstance(node, ast.ClassDef):
        return []
    return [stmt.target.id for stmt in node.body if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name)]


def _model_text(node: ast.ClassDef) -> str:
    """``Name(field: type = default, ...)`` for a generated model."""
    fields = []
    for stmt in node.body:
        if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
            text = f"{stmt.target.id}: {ast.unparse(stmt.annotation)}"
            fields.append(text + (f" = {ast.unparse(stmt.value)}" if stmt.value is not None else ""))
    return f"{node.name}({', '.join(fields)})"


def _dotted(node: ast.AST) -> list[str] | None:
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return None
    return [node.id, *reversed(parts)]
