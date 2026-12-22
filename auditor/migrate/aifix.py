"""``migrate ai``: the task list worked through by a model, one task at a time, each change verified.

Everything happens in a copy of the target. For each selected task the model gets
the task, the file it is in and up to three generated scaffold files to read, and
answers with exact text edits to that one file. An answer is kept only if every
edit matches exactly once, no statement is removed with nothing in its place and
the task's 11.1.0 name stays (outside the retire phase), ``migrate verify`` finds
nothing new, the task is gone from its line and no task was added; otherwise the
file goes back as it was and the model is told why. These checks catch the plain
ways of deleting or stubbing out code, not every wrong change: the diff is for a
person to review. The target is written at the end, and only with ``write``. A
file with key-shaped text is never sent.
"""

from __future__ import annotations

import ast
import difflib
import json
import re
import shutil
import tempfile
import textwrap
import warnings
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from pathlib import Path

from auditor.files import SKIP_DIRS
from auditor.model import AuditError
from auditor.secrets import has_key_material

from .apply import _replace, _require_clean, _require_tracked, _tracked
from .edits import Source, unified_diff
from .llm import Endpoint, ProviderError, Reply, complete
from .tasks import PHASES, Task, TaskList, build_tasks
from .verify import VerifyResult, verify_repo

MAX_CHARS = 200_000  # a larger file is not sent
MAX_REFERENCES = 3
_SUMMARY = 300
_DEFAULT_LEFT_OUT = frozenset({"check"})  # tasks a person decides; taken only when asked for
_VERIFY_KINDS = frozenset({"introduced", "broken", "integrity", "deleted-import"})  # reported as verify failures
_GENERATED = frozenset({"server", "client"})  # scaffold files migrate ai never edits
_OWN_LINE_GOES = frozenset({"B-DEP-SUPERSEDED"})  # tasks done by deleting the line they point at

SYSTEM_PROMPT = """\
You migrate a Bittensor subnet's Python code from bittensor 10 to bittensor 11.1.0, one task at a time. \
Each message gives one task, the file it is in, and sometimes generated files to read.

Answer with one JSON object and nothing else:
{"edits": [{"old": "text copied from the file", "new": "the text that replaces it"}], "summary": "one sentence on what you changed"}

- Copy each "old" exactly from the file, indentation included. It must occur exactly once in the file: \
add neighbouring lines when a shorter piece repeats. Edits apply in order, each to the file as the edits \
before it left it.
- Change only the task's file. Files given for reference are there to read; do not change them.
- Make the smallest change that does the task, in the file's own style.
- Keep every function and class and everything the code did: port it, do not delete it.
- If the task cannot be done in this file, answer {"edits": [], "summary": "why not"}.
- Keep the rules given with the task.
"""


class AnswerError(ValueError):
    """The model's answer is not the JSON object asked for."""


@dataclass(frozen=True)
class Call:
    task: str
    attempt: int
    status: int
    stopped: str
    outcome: str  # "accepted", "rejected", "declined", "no-edits" or "provider-error"
    request_sha256: str
    sent_bytes: int
    received_bytes: int
    seconds: float


@dataclass(frozen=True)
class TaskOutcome:
    id: str
    phase: str
    kind: str
    path: str
    line: int
    outcome: str  # "done", "done-earlier", "failed", "skipped" or "not-attempted"
    reason: str
    attempts: int
    summary: str


@dataclass(frozen=True)
class AiResult:
    target: str
    baseline: str
    api: str
    host: str
    model: str
    written: bool
    outcomes: tuple[TaskOutcome, ...]
    calls: tuple[Call, ...]
    changed: tuple[tuple[str, bytes, bytes], ...]  # (path, before, after), in path order
    left: TaskList  # the tasks left once the changes are made
    stopped: str | None  # why the endpoint stopped the run
    write_error: str | None = None  # why nothing was written although write was asked for

    @property
    def exit_code(self) -> int:
        if self.stopped is not None or self.write_error is not None:
            return 3
        return 1 if self.left.tasks else 0

    def diff(self) -> str:
        return "".join(
            unified_diff(path, Source.from_bytes(before).text, Source.from_bytes(after).text)
            for path, before, after in self.changed
        )


def run_ai(
    root: Path,
    baseline: Path,
    endpoint: Endpoint,
    *,
    tasks: Sequence[str] = (),
    phases: Sequence[str] = (),
    write: bool = False,
    force: bool = False,
    max_tries: int = 3,
    max_calls: int = 40,
    ask: Callable[[Endpoint, str, str], Reply] = complete,
    target: str | None = None,
    baseline_label: str | None = None,
) -> AiResult:
    """Work through the selected tasks of ``root`` in a copy; with ``write``, write the accepted changes."""
    root, baseline = Path(root), Path(baseline)
    if max_tries < 1 or max_calls < 1:
        raise AuditError("the number of tries and of calls must each be at least 1")
    for name, path in (("target", root), ("baseline", baseline)):
        if not path.is_dir():
            raise AuditError(f"the {name} {path} is not a directory")
    known = [name for name, _heading in PHASES]
    unknown = [phase for phase in phases if phase not in known]
    if unknown:
        raise AuditError(f"there is no phase {unknown[0]!r}; the phases are {', '.join(known)}")
    if write and not force:
        _require_clean(root)
    with tempfile.TemporaryDirectory(prefix="slra-ai-") as tmp:
        work = Path(tmp) / "work"
        shutil.copytree(root, work, symlinks=True, ignore=shutil.ignore_patterns(*SKIP_DIRS))
        run = _Run(
            work, baseline, endpoint, ask, max_tries, max_calls,
            label=target if target is not None else str(root),
            base_label=baseline_label if baseline_label is not None else str(baseline),
        )
        selected = _select(run.listed, tasks, phases)
        if write and not force:
            tracked = _tracked(root)
            run.untracked = {task.path for task in selected if task.path not in tracked}
        run.work_through(selected)
        changed = run.changed()
        write_error = None
        if write and changed:
            try:
                _write(root, changed, force)
            except AuditError as error:
                write_error = str(error)
        return AiResult(
            target=run.label,
            baseline=run.base_label,
            api=endpoint.api,
            host=endpoint.host,
            model=endpoint.model,
            written=bool(write and changed and write_error is None),
            outcomes=tuple(run.outcomes),
            calls=tuple(run.calls),
            changed=changed,
            left=run.listed,
            stopped=run.stopped,
            write_error=write_error,
        )


def _select(listed: TaskList, ids: Sequence[str], phases: Sequence[str]) -> list[Task]:
    if listed.before:
        raise AuditError("migrate ai starts from a task list with nothing to do before it; first: "
                         + " ".join(listed.before))
    known = {task.id for task in listed.tasks}
    unknown = [task_id for task_id in ids if task_id not in known]
    if unknown:
        held = f"it has {listed.tasks[0].id} to {listed.tasks[-1].id}" if listed.tasks else "it is empty"
        raise AuditError(f"there is no task {unknown[0]} in the list ({held})")
    if not ids and not phases:
        return [task for task in listed.tasks if task.phase not in _DEFAULT_LEFT_OUT]
    return [task for task in listed.tasks if task.id in ids or task.phase in phases]


def _identity(task: Task) -> tuple[str, str, str]:
    return (task.kind, task.path, task.snippet)


class _Run:
    def __init__(
        self, work: Path, baseline: Path, endpoint: Endpoint, ask: Callable[[Endpoint, str, str], Reply],
        max_tries: int, max_calls: int, *, label: str, base_label: str,
    ) -> None:
        self.work, self.baseline, self.endpoint, self.ask = work, baseline, endpoint, ask
        self.max_tries, self.max_calls = max_tries, max_calls
        self.label, self.base_label = label, base_label
        self.verified = verify_repo(work, baseline=baseline)
        self.listed = self._list(self.verified)
        self.paths = {task.id: task.path for task in self.listed.tasks}
        # the lines each task of the first list is on now: accepted changes move them
        self.anchors = {task.id: (task.line, task.line) for task in self.listed.tasks}
        self.originals: dict[str, bytes] = {}  # each changed file as it was at the start
        self.untracked: set[str] = set()  # files git does not track, which a run that writes leaves alone
        self.outcomes: list[TaskOutcome] = []
        self.calls: list[Call] = []
        self.stopped: str | None = None

    def _list(self, verified: VerifyResult) -> TaskList:
        return build_tasks(self.work, baseline=self.baseline, target=self.label, baseline_label=self.base_label,
                           verified=verified)

    def work_through(self, selected: list[Task]) -> None:
        for task in selected:
            if self.stopped is not None:
                self._outcome(task, "not-attempted", f"not attempted: the endpoint failed ({self.stopped})")
            elif len(self.calls) >= self.max_calls:
                self._outcome(task, "not-attempted", f"not attempted: the limit of {_calls(self.max_calls)} was reached")
            else:
                current = self._current(task)
                if current is None:
                    self._outcome(task, "done-earlier", "a change made for an earlier task did it")
                else:
                    self._attempt(task, current)

    def _current(self, task: Task) -> Task | None:
        """The task as the list has it now, on the lines its own line moved to, or None when it is gone."""
        low, high = self.anchors[task.id]
        here = [item for item in self.listed.tasks
                if (item.kind, item.path) == (task.kind, task.path) and low <= item.line <= high]
        same = [item for item in here if item.snippet == task.snippet]
        return (same or here or [None])[0]

    def _outcome(self, task: Task, outcome: str, reason: str, attempts: int = 0, summary: str = "") -> None:
        self.outcomes.append(TaskOutcome(task.id, task.phase, task.kind, task.path, task.line, outcome, reason,
                                         attempts, summary))

    def _call(self, task: Task, attempt: int, reply: Reply, outcome: str) -> None:
        self.calls.append(Call(task.id, attempt, reply.status, reply.stopped, outcome, reply.request_sha256,
                               reply.sent_bytes, reply.received_bytes, reply.seconds))

    def _attempt(self, task: Task, current: Task) -> None:
        current = replace(current, id=task.id)  # the list renumbers as tasks are done; keep the id selected
        path = current.path
        file = self.work / path
        reason = self._unsendable(current, file)
        if reason is None:
            data = file.read_bytes()
            text, crlf, reason = _readable(path, data)
        if reason is not None:
            self._outcome(task, "skipped", reason)
            return
        source = Source.from_bytes(data)
        references = self._references(path)
        rules = self.listed.prohibitions()
        previous: tuple[str, list[str]] | None = None
        reasons: list[str] = []
        for attempt in range(1, self.max_tries + 1):
            if len(self.calls) >= self.max_calls:
                self._outcome(task, "failed", f"the limit of {_calls(self.max_calls)} was reached; "
                              + "; ".join(reasons), attempt - 1)
                return
            prompt = build_prompt(current, rules, path, text, references, previous)
            try:
                reply = self.ask(self.endpoint, SYSTEM_PROMPT, prompt)
            except ProviderError as error:
                self.calls.append(Call(task.id, attempt, error.status or 0, "", "provider-error", "",
                                       len(prompt.encode("utf-8")), 0, 0.0))
                self.stopped = str(error)
                if attempt == 1:
                    self._outcome(task, "not-attempted", f"not attempted: the endpoint failed ({error})")
                else:
                    self._outcome(task, "failed", f"the endpoint failed ({error}); " + "; ".join(reasons), attempt - 1)
                return
            if reply.stopped == "refusal":
                self._call(task, attempt, reply, "declined")
                self._outcome(task, "failed", "the model declined the task", attempt)
                return
            try:
                edits, summary = parse_answer(reply.text)
            except AnswerError as error:
                reasons = (["the answer was cut off; answer with fewer, smaller edits"] if reply.stopped == "length"
                           else [f"the answer is not the JSON object asked for: {error}"])
                self._call(task, attempt, reply, "rejected")
                previous = (reply.text, reasons)
                continue
            if not edits:
                self._call(task, attempt, reply, "no-edits")
                self._outcome(task, "failed", f"the model made no edit: {summary or 'it gave no reason'}", attempt,
                              summary)
                return
            changed, reasons = _apply(path, text, edits)
            if not reasons and current.phase != "retire":
                reasons = _keeps_functionality(current, path, text, changed)
            if not reasons:
                updated = source.to_bytes(changed.replace("\n", "\r\n") if crlf else changed)
                reasons = self._try(current, file, updated, data, _line_moves(text, changed))
            if reasons:
                self._call(task, attempt, reply, "rejected")
                previous = (reply.text, reasons)
                continue
            self._call(task, attempt, reply, "accepted")
            self.originals.setdefault(path, data)
            self._outcome(task, "done", "", attempt, summary)
            return
        self._outcome(task, "failed", "; ".join(reasons), self.max_tries)

    def _unsendable(self, task: Task, file: Path) -> str | None:
        if task.tier == "A" and not task.action.startswith("By hand"):
            return f"migrate apply makes this change, not migrate ai. {task.action}"
        if task.path in ("", "."):
            return "the task is about the whole repository, not one file"
        if file.is_symlink() or not file.resolve().is_relative_to(self.work.resolve()):
            return f"{task.path} is a symbolic link or lies behind one, so it is not edited"
        if not file.is_file():
            return f"{task.path} is not a file in the repository"
        if task.path in self.untracked:
            return (f"{task.path} is not tracked by git, so a change to it could not be undone with git; add it to "
                    "git, or pass --force")
        kind = dict(self.verified.scaffold).get(task.path)
        if kind in _GENERATED:
            return (f"{task.path} is the generated {kind} file, which migrate ai does not edit; "
                    "change the code that uses it instead")
        return None

    def _references(self, path: str) -> list[tuple[str, str]]:
        """Generated scaffold files to read beside the task's file."""
        references = []
        for other, kind in self.verified.scaffold:
            if kind not in ("models", "server", "client") or other == path:
                continue
            file = self.work / other
            if file.is_symlink() or not file.is_file():
                continue
            text, _crlf, reason = _readable(other, file.read_bytes())
            if reason is None:
                references.append((other, text))
            if len(references) == MAX_REFERENCES:
                break
        return references

    def _try(self, task: Task, file: Path, updated: bytes, data: bytes, moves: list[_Move]) -> list[str]:
        """Write the change into the copy and keep it, or put the file back and say why not."""
        file.write_bytes(updated)
        verified = verify_repo(self.work, baseline=self.baseline)
        listed = self._list(verified)
        reasons = _new_failures(self.verified, verified) + _task_change(
            task, self.listed, listed, _moved(moves, (task.line, task.line)))
        if reasons:
            file.write_bytes(data)
            return reasons
        self.verified, self.listed = verified, listed
        for task_id, path in self.paths.items():
            if path == task.path:
                self.anchors[task_id] = _moved(moves, self.anchors[task_id])
        return []

    def changed(self) -> tuple[tuple[str, bytes, bytes], ...]:
        changed = []
        for path in sorted(self.originals):
            after = (self.work / path).read_bytes()
            if after != self.originals[path]:
                changed.append((path, self.originals[path], after))
        return tuple(changed)


def _calls(count: int) -> str:
    return f"{count} call{'s' if count != 1 else ''}"


def _readable(path: str, data: bytes) -> tuple[str, bool, str | None]:
    """The text to send (line breaks as \\n), whether the file uses \\r\\n, and why it cannot be sent."""
    try:
        text = Source.from_bytes(data).text
    except UnicodeDecodeError:
        return "", False, f"{path} is not UTF-8 text, so it is not sent"
    crlf = "\r" in text
    if crlf:
        rest = text.replace("\r\n", "")
        if "\r" in rest or "\n" in rest:
            return "", False, f"{path} mixes line breaks (a lone \\r, or \\r\\n beside \\n), which edits could not keep"
        text = text.replace("\r\n", "\n")
    if len(text) > MAX_CHARS:
        return "", False, f"{path} is over {MAX_CHARS} characters, so it is not sent"
    if has_key_material(text):
        return "", False, (f"{path} holds key-shaped text (a private key, seed phrase, token, password or a run of "
                           "64 or more hex digits), so it is not sent")
    return text, crlf, None


def _apply(path: str, text: str, edits: list[tuple[str, str]]) -> tuple[str, list[str]]:
    for number, (old, new) in enumerate(edits, 1):
        old, new = old.replace("\r\n", "\n"), new.replace("\r\n", "\n")
        if not old:
            return text, [f'edit {number} has an empty "old"; copy the text it replaces from the file']
        count = _occurrences(text, old)
        if count != 1:
            left = " as the edits before it left it" if number > 1 else ""
            return text, [f'edit {number}: its "old" occurs {count} times in {path}{left}; it must occur exactly once: '
                          "copy it exactly, indentation included, and add neighbouring lines if it repeats"]
        text = text.replace(old, new, 1)
    return text, []


def _occurrences(text: str, part: str, limit: int = 100) -> int:
    count, start = 0, 0
    while count < limit:
        found = text.find(part, start)
        if found < 0:
            break
        count, start = count + 1, found + 1
    return count


def _keeps_functionality(task: Task, path: str, before: str, after: str) -> list[str]:
    """Why the change looks like deleting or stubbing out code rather than porting it."""
    reasons = _removed(task, path, before, after)
    if path.endswith(".py"):
        names_before, names_after = _definitions(before), _definitions(after)
        if names_before is not None and names_after is not None:
            gone = sorted(names_before - names_after)
            if gone:
                listed = ", ".join(f"`{name}`" for name in gone[:5])
                reasons.append(f"{listed} {'is' if len(gone) == 1 else 'are'} gone (keep-functionality): keep every "
                               "function and class, under its name")
        reasons += _stubbed(task, before, after)
    return reasons


def _removed(task: Task, path: str, before: str, after: str) -> list[str]:
    """Whole statements (lines, outside Python) the change removes with no code put in their place."""
    old, new = before.split("\n"), after.split("\n")
    python = path.endswith(".py")
    spans = _statement_spans(before) if python else None
    reasons = []
    matcher = difflib.SequenceMatcher(None, old, new, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag not in ("delete", "replace") or _content(python, new[j1:j2]):
            continue
        if spans is not None:
            line = next((start for start, end in spans if i1 < start and end <= i2), None)
        elif python:
            line = i1 + 1 if _has_code("\n".join(old[i1:i2])) else None
        else:
            line = next((number for number in range(i1 + 1, i2 + 1)
                         if _content(False, [old[number - 1]])
                         and not (task.kind in _OWN_LINE_GOES and number == task.line)), None)
        if line is not None:
            reasons.append(f"{path}:{line} is removed and nothing takes its place (keep-functionality): port what it "
                           "did to bittensor 11.1.0 instead of deleting it")
    return reasons


def _content(python: bool, lines: list[str]) -> bool:
    if python:
        return _has_code("\n".join(lines))
    return any(line.strip() and not line.lstrip().startswith(("#", ";")) for line in lines)


def _statement_spans(text: str) -> list[tuple[int, int]] | None:
    """The first and last line of each statement that does something, or None if the file does not parse."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None
    return sorted(
        (node.lineno, node.end_lineno or node.lineno)
        for node in ast.walk(tree)
        if isinstance(node, ast.stmt)
        and not isinstance(node, (ast.Import, ast.ImportFrom, ast.Pass))
        and not (isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant))
    )


def _stubbed(task: Task, before: str, after: str) -> list[str]:
    """Why the change drops the bittensor 11.1.0 name the task is to use (a constant or stub in its place)."""
    parts = (task.target or "").split(".")
    while parts and parts[-1].startswith("__"):
        parts.pop()
    if len(parts) < 2 or parts[0] != "bittensor" or not parts[-1].isidentifier():
        return []
    name = parts[-1]
    word = re.compile(rf"\b{re.escape(name)}\b")
    count_before, count_after = len(word.findall(before)), len(word.findall(after))
    if count_after < count_before or (task.tier == "B" and count_after == 0):
        return [f"the change leaves the file without the `{name}` it needs (keep-functionality): use {task.target} in "
                "place of what it replaces; a constant or a stub is not a port"]
    return []


def _has_code(text: str) -> bool:
    """Whether ``text`` holds code other than comments, imports, ``pass`` and bare constants."""
    lines = [line for line in text.splitlines() if line.strip() and not line.lstrip().startswith("#")]
    if not lines:
        return False
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            tree = ast.parse(textwrap.dedent("\n".join(lines)))
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return True  # a piece of a statement
    return not all(
        isinstance(node, (ast.Import, ast.ImportFrom, ast.Pass))
        or (isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant))
        for node in tree.body
    )


_BLOCKS = (ast.If, ast.Try, ast.With, ast.AsyncWith, getattr(ast, "TryStar", ast.Try))


def _definitions(text: str) -> set[str] | None:
    """Qualified names of the functions and classes at module and class level, or None if it does not parse."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None
    names: set[str] = set()

    def walk(body: list[ast.stmt], prefix: str) -> None:
        for node in body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                names.add(prefix + node.name)
            elif isinstance(node, ast.ClassDef):
                names.add(prefix + node.name)
                walk(node.body, f"{prefix}{node.name}.")
            elif isinstance(node, _BLOCKS):
                for block in (node.body, getattr(node, "orelse", []), getattr(node, "finalbody", []),
                              *(handler.body for handler in getattr(node, "handlers", []))):
                    walk(block, prefix)

    walk(tree.body, "")
    return names


def _failures(result: VerifyResult) -> list[tuple[tuple[str, ...], str]]:
    entries: list[tuple[tuple[str, ...], str]] = [
        (("introduced", finding.path, finding.rule, finding.message), f"{finding.path}:{finding.line} {finding.message}")
        for finding in result.introduced
    ]
    for kind, items in (("broken", result.broken), ("integrity", result.integrity),
                        ("deleted-import", result.deleted_imports)):
        entries += [((kind, item.path, item.message), f"{item.path}:{item.line} {item.message}") for item in items]
    return entries


def _new_failures(before: VerifyResult, after: VerifyResult) -> list[str]:
    """What migrate verify rejects after the change and did not before it."""
    old, new = _failures(before), _failures(after)
    surplus = Counter(key for key, _text in new) - Counter(key for key, _text in old)
    seen = Counter(text for _key, text in old)
    reasons = []
    for prefer_new in (True, False):
        for key, text in new:
            if surplus[key] > 0 and (not prefer_new or seen[text] == 0) and f"migrate verify: {text}" not in reasons:
                reasons.append(f"migrate verify: {text}")
                surplus[key] -= 1
    return reasons


_Move = tuple[str, int, int, int, int]


def _line_moves(before: str, after: str) -> list[_Move]:
    """How the lines of ``before`` map to those of ``after`` (difflib opcodes)."""
    return difflib.SequenceMatcher(None, before.split("\n"), after.split("\n"), autojunk=False).get_opcodes()


def _moved(moves: list[_Move], lines: tuple[int, int]) -> tuple[int, int]:
    """Where lines ``low`` to ``high`` are after the change: a changed line becomes the lines that replace it
    (none when it was deleted, which leaves ``low > high``)."""
    low, high = lines
    if low > high:
        return lines

    def where(line: int, first: bool) -> int:
        index = line - 1
        for tag, i1, i2, j1, j2 in moves:
            if i1 <= index < i2:
                return j1 + (index - i1) + 1 if tag == "equal" else (j1 + 1 if first else j2)
        return line

    return where(low, True), where(high, False)


def _task_change(task: Task, before: TaskList, after: TaskList, lines: tuple[int, int]) -> list[str]:
    """Why the change does not do ``task``, or adds tasks; ``lines`` are where the task's line is after it."""
    kinds_before = Counter((item.kind, item.path) for item in before.tasks)
    kinds_after = Counter((item.kind, item.path) for item in after.tasks)
    ids_before = Counter(_identity(item) for item in before.tasks)
    ids_after = Counter(_identity(item) for item in after.tasks)
    reasons = []
    key = (task.kind, task.path)
    low, high = lines
    here_before = sum((item.kind, item.path) == key and item.line == task.line for item in before.tasks)
    here_after = sum((item.kind, item.path) == key and low <= item.line <= high for item in after.tasks)
    if not (here_after < here_before and kinds_after[key] < kinds_before[key]):
        reasons.append(f"the task is still listed ({task.kind}): {task.snippet or task.path}")
    added = set()
    for item in after.tasks:
        identity = _identity(item)
        if (kinds_after[(item.kind, item.path)] > kinds_before[(item.kind, item.path)]
                and item.kind not in _VERIFY_KINDS and ids_after[identity] > ids_before[identity]
                and identity not in added):
            added.add(identity)
            reasons.append(f"the change adds tasks: {item.kind} at {item.path}:{item.line}")
    return reasons


def _write(root: Path, changed: tuple[tuple[str, bytes, bytes], ...], force: bool) -> None:
    if not force:
        _require_tracked(root, [path for path, _before, _after in changed])
    for path, before, _after in changed:
        file = root / path
        try:
            now = None if file.is_symlink() else file.read_bytes()
        except OSError:
            now = None
        if now != before:
            raise AuditError(f"{path} changed while migrate ai ran, so nothing was written; run it again")
    for path, _before, after in changed:
        _replace(root / path, after)


# --------------------------------------------------------------------------
# prompt and answer
# --------------------------------------------------------------------------


def build_prompt(
    task: Task,
    rules: Sequence[tuple[str, str]],
    path: str,
    text: str,
    references: Sequence[tuple[str, str]],
    previous: tuple[str, list[str]] | None,
) -> str:
    heading = dict(PHASES).get(task.phase, task.phase)
    lines = [f"Task {task.id}: {heading} (phase {task.phase})", f"Kind: {task.kind}",
             f"Place: {path} line {task.line}"]
    if task.snippet:
        lines.append(f"Code: {task.snippet}")
    lines.append(f"Do: {task.action}")
    if task.target:
        lines.append(f"bittensor 11.1.0 target: {task.target}"
                     + (f"; signature: {task.signature}" if task.signature else ""))
    lines.append(f"What changes: {task.change}")
    parts = ["\n".join(lines)]
    if rules:
        parts.append("Rules:\n" + "\n".join(f"{number}. {name}: {rule}"
                                            for number, (name, rule) in enumerate(rules, 1)))
    language = "python" if path.endswith(".py") else ""
    parts.append(f"The file {path}:\n{_fence(text, language)}")
    for other, other_text in references:
        parts.append(f"For reference, do not change: {other}\n{_fence(other_text, 'python')}")
    if previous is not None:
        answer, reasons = previous
        why = "\n".join(f"{number}. {reason}" for number, reason in enumerate(reasons, 1))
        parts.append(f"Your previous answer was rejected:\n{_fence(answer, '')}\nWhy:\n{why}\n"
                     "Answer again with the whole JSON object, for the file as shown above.")
    return "\n\n".join(parts) + "\n"


def _fence(text: str, language: str) -> str:
    fence = "`" * max([3] + [len(run) + 1 for run in re.findall(r"`{3,}", text)])
    return f"{fence}{language}\n{text}{'' if text.endswith(chr(10)) else chr(10)}{fence}"


_MISSING = object()
_FENCED = re.compile(r"```[A-Za-z]*[ \t]*\n(.*?)\n?```", re.S)


def parse_answer(text: str) -> tuple[list[tuple[str, str]], str]:
    """The edits as ``(old, new)`` and the summary from the model's answer."""
    stripped = text.strip()
    candidates = [stripped, *(match.group(1) for match in _FENCED.finditer(stripped))]
    first, last = stripped.find("{"), stripped.rfind("}")
    if 0 <= first < last:
        candidates.append(stripped[first: last + 1])
    found = _MISSING
    for candidate in candidates:
        try:
            found = json.loads(candidate)
        except ValueError:
            continue
        break
    if found is _MISSING:
        raise AnswerError("it holds no JSON object")
    if not isinstance(found, dict):
        raise AnswerError("it is not a JSON object")
    edits = found.get("edits")
    if not isinstance(edits, list):
        raise AnswerError('its "edits" is not a list')
    pairs = []
    for number, edit in enumerate(edits, 1):
        if not (isinstance(edit, dict) and isinstance(edit.get("old"), str) and isinstance(edit.get("new"), str)):
            raise AnswerError(f'edit {number} is not an object with a string "old" and a string "new"')
        pairs.append((edit["old"], edit["new"]))
    summary = found.get("summary")
    return pairs, " ".join(summary.split())[:_SUMMARY] if isinstance(summary, str) else ""
