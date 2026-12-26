"""Render a migration scan, an automatic rewrite, a verification, a comparison, a task list or an AI run.

Each as JSON or as Markdown.
"""

from __future__ import annotations

import dataclasses
import json
import re
from collections import Counter
from collections.abc import Collection, Iterable
from typing import TYPE_CHECKING

from auditor.invocation import quoted, started_as
from auditor.secrets import safe_snippet

from . import adapter
from .adapted import ADAPTER, AdapterUse
from .notes import UNDECLARED, UNREAD, Note
from .prove import (
    DIFFERENT,
    GONE,
    GROUPS,
    KNOWN,
    LOST,
    SAME,
    STATUSES,
    WORDS,
    ProveResult,
    Row,
    Side,
    first_difference,
)
from .rules import RULES
from .scan import Finding, ScanResult
from .sdkindex import PINNED

if TYPE_CHECKING:
    from .adopt import Adoption
    from .aifix import AiResult
    from .apply import ApplyResult
    from .tasks import Task, TaskList
    from .verify import VerifyResult

SCHEMA = "slra-migrate-scan/1"
APPLY_SCHEMA = "slra-migrate-apply/1"
VERIFY_SCHEMA = "slra-migrate-verify/1"
PROVE_SCHEMA = "slra-migrate-prove/1"
TASKS_SCHEMA = "slra-migrate-tasks/1"
AI_SCHEMA = "slra-migrate-ai/1"
_WEAK = frozenset({"folder", "script"})  # evidence of placement.Home that a start of the program should confirm
VERIFY_NOTICE = (
    "Static check: the code was scanned and compiled, never imported or run, so a pass "
    "says the code matches bittensor 11.3's API as written, not that the program works."
)
NOTICE = (
    "Mappings come from the bittensor 10.5.0 and 11.3.16 sources and were checked "
    "against the official migration guide (docs/migration.mdx in RaoFoundation/subtensor "
    "at commit a6f6ac7f, 2026-12-21); where the two disagree, findings follow "
    "the source. A finding that says \"The migration guide maps it to\" repeats the "
    "guide's target, which 11.3.16 has, without comparing its arguments or result "
    "with 10.x."
)
TIERS = (
    ("A", "automatic rewrite"),
    ("B", "task with an exact v11 target"),
    ("C", "structural: scaffold and tasks"),
    ("U", "uncertain: dynamic access"),
)


def to_dict(result: ScanResult) -> dict:
    by_tier = {tier: result.count(tier) for tier, _meaning in TIERS}
    actionable = by_tier["A"] + by_tier["B"] + by_tier["C"]
    return {
        "schema": SCHEMA,
        "target": result.target,
        "sdk_from": result.sdk_from,
        "sdk_to": result.sdk_to,
        "index_sha256": {"from": _sha256(result.sdk_from), "to": _sha256(result.sdk_to)},
        "notice": NOTICE,
        "summary": {
            "files_scanned": result.files_scanned,
            "files_with_findings": result.files_with_findings(),
            "findings": len(result.findings),
            "by_tier": by_tier,
            "automatic_share": round(by_tier["A"] / actionable, 4) if actionable else 0.0,
        },
        "dependencies": [dataclasses.asdict(pin) for pin in result.dependencies],
        "findings": [dataclasses.asdict(finding) for finding in result.findings],
        "notes": [dataclasses.asdict(note) for note in result.notes],
        "adapter": _adapter_to_dict(result.adapter),
        "unparseable": [dataclasses.asdict(item) for item in result.unparseable],
        "skipped": list(result.skipped),
        "exit_code": result.exit_code,
    }


def to_json(result: ScanResult) -> str:
    return json.dumps(to_dict(result), indent=2, sort_keys=True) + "\n"


def to_markdown(result: ScanResult, *, per_rule_limit: int = 20) -> str:
    summary = to_dict(result)["summary"]
    lines = [f"# Bittensor 11 migration scan: {result.target}", ""]
    scanned = f"{result.files_scanned} Python files scanned"
    if result.unparseable:
        scanned += f", {len(result.unparseable)} not analysed"
    overview = (
        f"bittensor {result.sdk_from} → {result.sdk_to} · {summary['findings']} findings in "
        f"{summary['files_with_findings']} files ({scanned})"
    )
    if result.findings:
        overview += f" · {summary['automatic_share']:.0%} of A–C findings are automatic rewrites"
    lines += [overview, "", f"> {NOTICE}", ""]
    outside = " outside the adapter" if result.adapter is not None else ""
    if result.findings:
        lines += _tier_table(result)
    elif result.unparseable:
        missed = len(result.unparseable)
        lines += [
            f"No Bittensor 10-only usage found{outside} in the files that could be analysed; "
            f"{missed} Python file{'' if missed == 1 else 's'} could not be analysed (listed below).",
            "",
        ]
    else:
        lines += [f"No Bittensor 10-only usage found{outside}.", ""]
    lines += _adapter_lines(result.adapter)
    lines += _dependencies(result)
    lines += _by_rule(result.findings, per_rule_limit)
    lines += _note_lines(result.notes)
    if result.unparseable:
        lines += ["## Files not analysed", ""]
        lines += [f"- `{item.path}:{item.line}` {item.message}" for item in result.unparseable]
        lines.append("")
    if result.skipped:
        lines += ["## Skipped", ""]
        lines += [f"- `{path}` — a vendored copy of the bittensor SDK" for path in result.skipped]
        lines.append("")
    lines += _what_next(result)
    return "\n".join(lines).rstrip("\n") + "\n"


def to_lines(result: ScanResult) -> str:
    """One line for each finding, as linters print them, and what they are together."""
    problems = () if result.adapter is None else result.adapter.problems
    lines = [f"{one.path}:{one.line}:{one.col + 1}: {one.rule} {one.message}" for one in result.findings]
    lines += [f"{one.path}:{max(one.line, 1)}:1: ADAPTER {one.message}" for one in problems]
    lines += [f"{one.path}:{max(one.line, 1)}:1: NOT-READ {one.message}" for one in result.unparseable]
    line_of_11 = result.sdk_to.rpartition(".")[0]
    if not result.findings and not problems:
        return "\n".join([*lines, f"Nothing here breaks with bittensor {line_of_11}."]) + "\n"
    places = [one.path for one in (*result.findings, *problems)]
    count = len(places)
    last = f"{_plural(count, 'place')} in {_plural(len(set(places)), 'file')} break{'s' if count == 1 else ''} "
    last += f"with bittensor {line_of_11}."
    if result.wants_adapter:
        last += f" Next: {started_as()} migrate apply {quoted(result.target)} --adapter"
    return "\n".join([*lines, last]) + "\n"


def _what_next(result: ScanResult) -> list[str]:
    """The commands that go on from the scan: both ways to 11 as long as neither is taken."""
    if not result.findings:
        return []
    target = quoted(result.target)
    apply, tasks = (f"{started_as()} migrate {command} {target}" for command in ("apply", "tasks"))
    lines = ["## What next", ""]
    if all("-DEP-" in finding.rule for finding in result.findings):
        lines.append(f"{_code(apply)} moves the pin; {_code(tasks)} lists what it leaves.")
    elif not result.wants_adapter:
        left = f"{_code(tasks)} lists the work that is left, for a person or an AI coding tool."
        if result.for_11:
            automatic = any(finding.tier == "A" for finding in result.findings)
            left = f"{_code(apply)} makes the automatic rewrites. {left}" if automatic else left
            left = f"This code is written for bittensor 11 already. {left}"
        lines.append(left)
    else:
        return [
            *lines,
            f"- **Keep the code:** {_code(f'{apply} --adapter')} changes only import lines, paths that tests "
            "patch, and requirements. The files it adds carry bittensor 10's API over to "
            f"{result.sdk_to.rpartition('.')[0]}.",
            f"- **Move to the API of 11:** {_code(f'{apply} --scaffold')} makes the automatic rewrites and generates "
            f"the server and the client that sign and check requests; {_code(tasks)} lists what is left, for a person "
            "or an AI coding tool.",
            "",
            "`apply` prints the diff and writes nothing. With `--write`, in a clean git work tree, it makes the change.",
        ]
    return lines


def _adapter_to_dict(use: AdapterUse | None) -> dict | None:
    if use is None:
        return None
    problems = [dataclasses.asdict(item) for item in use.problems]
    return {"files": list(use.files), "importers": list(use.importers), "problems": problems}


def _adapter_lines(use: AdapterUse | None, *, limit: int = 50) -> list[str]:
    """Where the adapter is, who uses it, and what is wrong with it."""
    if use is None:
        return []
    count = len(use.importers)
    where = f" ({', '.join(_code(path) for path in use.files)})" if use.files else ""
    lines = [
        "## Adapter",
        "",
        f"{_plural(count, 'file')} {'imports' if count == 1 else 'import'} `{ADAPTER}`{where}, which keeps "
        "bittensor 10's names working on the installed bittensor 11.3. There only what it does not carry is a "
        "finding.",
        "",
    ]
    if use.problems:
        lines += [f"**It does not work as it is ({_plural(len(use.problems), 'problem')}):**", ""]
        lines += [f"- {_code(f'{item.path}:{item.line}')} {item.message}" for item in use.problems[:limit]]
        lines += _more(len(use.problems), limit)
    return lines


def _note_lines(notes: tuple[Note, ...], *, places: int = 5) -> list[str]:
    """Each kind of note once, with where it applies."""
    if not notes:
        return []
    lines = [
        "## Also check",
        "",
        "No finding, and not counted: this code runs under 11.3, but a value may differ from what 10.x "
        "gave, a package it needs may no longer be installed or was not read, or a test may replace a name that "
        "the code no longer uses.",
        "",
    ]
    where: dict[str, list[str]] = {}
    for note in notes:
        where.setdefault(note.message, []).append(f"`{note.path}:{note.line}`")
    for message, found in where.items():
        more = f" and {len(found) - places} more (see --json)" if len(found) > places else ""
        lines += [f"- {', '.join(found[:places])}{more}", f"  {message}"]
    return [*lines, ""]


def findings_to_markdown(findings: Iterable[Finding], notes: Iterable[Note] = (), *, limit: int) -> str:
    """Findings and notes alone, without what is said of the repository as a whole."""
    lines = [*_by_rule(findings, limit), *_note_lines(tuple(notes))]
    return "\n".join(lines).rstrip("\n") + "\n"


def _tier_table(result: ScanResult) -> list[str]:
    lines = ["| Tier | Meaning | Findings | Files |", "|---|---|---:|---:|"]
    for tier, meaning in TIERS:
        files = len({finding.path for finding in result.findings if finding.tier == tier})
        lines.append(f"| {tier} | {meaning} | {result.count(tier)} | {files} |")
    return [*lines, ""]


def _dependencies(result: ScanResult) -> list[str]:
    lines = ["## Dependencies", ""]
    if not result.dependencies:
        return [*lines, "No bittensor requirement found.", ""]
    for pin in result.dependencies:
        verdicts = ", ".join(
            f"{_admits(admits)} {version}"
            for admits, version in ((pin.admits_v10, result.sdk_from), (pin.admits_v11, result.sdk_to))
        )
        lines.append(f"- `{pin.path}:{pin.line}` {_code(pin.raw)} — {verdicts}")
    return [*lines, ""]


def _by_rule(findings: Iterable[Finding], limit: int) -> list[str]:
    lines: list[str] = []
    findings = list(findings)
    for rule_id, rule in RULES.items():
        items = [finding for finding in findings if finding.rule == rule_id]
        if items:
            lines += [f"### {rule_id} — {rule.title} ({len(items)})", "", rule.suggestion, ""]
            lines += _entries(items, rule.suggestion, limit)
    return lines


def _entries(items: list[Finding], generic: str, limit: int) -> list[str]:
    lines: list[str] = []
    last_message = None
    for finding in items[:limit]:
        entry = f"- `{finding.path}:{finding.line}`"
        if finding.code:
            entry += f" {_code(finding.code)}"
        if finding.suggestion and finding.suggestion != generic:
            entry += f" → {_code(finding.suggestion)}"
        notes = [
            note
            for note, applies in (
                ("matched by name", finding.confidence == "name"),
                ("test file", finding.in_tests),
            )
            if applies
        ]
        if notes:
            entry += f" ({', '.join(notes)})"
        lines.append(entry)
        if finding.message != last_message:
            lines.append(f"  {finding.message}")
            last_message = finding.message
    if len(items) > limit:
        lines.append(f"- … and {len(items) - limit} more (see --json)")
    return [*lines, ""]


def _admits(value: bool | None) -> str:
    return {True: "admits", False: "excludes", None: "unknown for"}[value]


def _code(text: str) -> str:
    """Inline code that survives backticks inside ``text``."""
    if "`" not in text:
        return f"`{text}`"
    fence = "`" * (max(len(run) for run in re.findall(r"`+", text)) + 1)
    return f"{fence} {text} {fence}"


def _sha256(version: str) -> str | None:
    pinned = PINNED.get(version)
    return None if pinned is None else pinned[0]


# --------------------------------------------------------------------------
# migrate apply
# --------------------------------------------------------------------------


def apply_to_dict(result: ApplyResult) -> dict:
    """The rewrite as data. Code passes through safe_snippet; the diff is not included."""
    return {
        "schema": APPLY_SCHEMA,
        "target": result.target,
        "written": result.written,
        "sdk_from": result.before.sdk_from,
        "sdk_to": result.before.sdk_to,
        "summary": _apply_summary(result),
        "files": [
            {
                "path": plan.path,
                "changed": plan.updated is not None,
                "rewritten": [
                    {"rule": change.rule, "line": change.line, "old": safe_snippet(change.old),
                     "new": safe_snippet(change.new), "note": change.note}
                    for change in plan.changes
                ],
                "added": list(plan.added),
                "not_rewritten": [
                    {"rule": finding.rule, "line": finding.line, "code": finding.code, "reason": reason}
                    for finding, reason in plan.declined
                ],
            }
            for plan in result.plans
        ],
        "remaining": [dataclasses.asdict(finding) for finding in result.remaining],
        "follow_up": [dataclasses.asdict(finding) for finding in result.follow_up],
        "requirements_by_hand": [
            {"path": item.path, "reason": item.reason,
             "requirements": [{"requirement": need.requirement, "why": need.why} for need in item.needs]}
            for item in result.by_hand
        ],
        "scaffold": _scaffold_dict(result),
        "adapter": _adoption_dict(result),
        "exit_code": result.exit_code,
    }


def _adoption_dict(result: ApplyResult) -> dict | None:
    """Where the adapter goes and which files take names from it; its text is in the diff."""
    adoption = result.adapter
    if adoption is None:
        return None
    return {
        "files": [
            {"path": copy.path, "restored": copy.restored, "lines": copy.text.count("\n"),
             "sha256": adapter.sha256(copy.name)}
            for copy in adoption.copies
        ],
        "users": [
            {"path": path, "module": home.module, "evidence": home.evidence, "because": home.because}
            for path, home in sorted(adoption.homes.items())
        ],
        "left": [{"path": path, "reason": reason} for path, reason in adoption.left.items()],
        "problems": [dataclasses.asdict(item) for item in result.problems],
        "notes": [dataclasses.asdict(note) for note in _adoption_notes(adoption)],
    }


def _adoption_notes(adoption: Adoption) -> tuple[Note, ...]:
    """What to check in the changed repository; the packages it needs are in its requirements."""
    declared = bool(adoption.after.dependencies)  # where bittensor is, what the adapter needs is written too
    return tuple(note for note in adoption.after.notes if note.kind != UNDECLARED or not declared)


def _scaffold_dict(result: ApplyResult) -> dict | None:
    """The scaffold as data: paths and tasks, not the generated text (that is in the diff)."""
    if result.scaffold is None:
        return None
    return {
        "files": [{"path": f.path, "kind": f.kind, "source": f.source} for f in result.scaffold.files],
        "tasks": [{"kind": t.kind, "path": t.path, "line": t.line, "message": _redact(t.message)}
                  for t in result.scaffold.tasks],
        "existing": list(result.scaffold.existing),
        "withheld": [{"path": path, "reason": _redact(reason)} for path, reason in result.scaffold.withheld],
    }


def apply_to_json(result: ApplyResult) -> str:
    return json.dumps(apply_to_dict(result), indent=2, sort_keys=True) + "\n"


def apply_to_markdown(
    result: ApplyResult, *, diff_file: str | None = None, per_file_limit: int = 20, per_reason_limit: int = 10,
    diff: bool = True,
) -> str:
    """The rewrite for a person: what changed, what did not and why, what is left, the diff unless it is not wanted.

    The printed diff hides secret-shaped lines; with ``diff_file`` it is replaced by
    a pointer to that file, which holds the exact patch.
    """
    summary = _apply_summary(result)
    mode = "written" if result.written else "planned, nothing written"
    adoption = result.adapter
    lines = [
        "# Bittensor 11 migration: automatic rewrite",
        "",
        f"{_code(result.target)} · bittensor {result.before.sdk_from} -> {result.before.sdk_to} · {mode}",
        "",
    ]
    if adoption is None:
        lines += [
            "| Findings before | Rewritten | Not rewritten | Left for tasks | Files changed |",
            "|---:|---:|---:|---:|---:|",
            f"| {summary['findings_before']} | {summary['rewritten']} | {summary['not_rewritten']} "
            f"| {summary['left_for_tasks']} | {summary['files_changed']} |",
            "",
        ]
    else:
        new = sum(not copy.restored for copy in adoption.copies)
        lines += [
            "| Findings before | Findings after | Files changed | Files added |",
            "|---:|---:|---:|---:|",
            f"| {summary['findings_before']} | {summary['findings_after']} | {summary['files_changed']} | {new} |",
            "",
            *_adoption_lines(result, limit=per_file_limit),
        ]
    changed = result.changed
    rewritten = [plan for plan in changed if plan.changes or plan.added]
    if rewritten:
        lines += ["## Rewritten", ""]
        for plan in rewritten:
            lines += [f"### {_code(plan.path)} ({len(plan.changes)})", ""]
            for change in plan.changes[:per_file_limit]:
                old = _code(safe_snippet(_one_line(change.old)))
                if not change.new:
                    lines.append(f"- L{change.line} {old} removed")
                    continue
                new = _code(safe_snippet(_one_line(change.new)))
                entry = f"- L{change.line} {old} -> {new}" if change.old else f"- L{change.line} added {new}"
                lines.append(f"{entry} ({change.note})" if change.note else entry)
            if len(plan.changes) > per_file_limit:
                lines.append(f"- ... and {len(plan.changes) - per_file_limit} more (see --json)")
            if plan.added:
                lines.append("- added: " + ", ".join(_code(line) for line in plan.added))
            if adoption is not None and plan.path in adoption.homes:
                lines.append(f"- found there because {_redact(adoption.homes[plan.path].because)}")
            lines.append("")
    if result.by_hand:
        lines += ["## Requirements to add by hand", ""]
        for item in result.by_hand:
            lines += [f"### {_code(item.path)}: {item.reason}", ""]
            lines += [f"- {_code(need.requirement)} ({need.why})" for need in item.needs]
            lines.append("")
    declined: dict[str, list[Finding]] = {}
    for plan in result.plans:
        for finding, reason in plan.declined:
            declined.setdefault(reason, []).append(finding)
    if declined:
        lines += ["## Not rewritten", ""]
        for reason, findings in declined.items():
            lines += [f"### {reason} ({len(findings)})", ""]
            for finding in findings[:per_reason_limit]:
                entry = f"- `{finding.path}:{finding.line}` {finding.rule}"
                lines.append(f"{entry} {_code(finding.code)}" if finding.code else entry)
            if len(findings) > per_reason_limit:
                lines.append(f"- ... and {len(findings) - per_reason_limit} more (see --json)")
            lines.append("")
    if result.follow_up:
        lines += ["## Follow-up", ""]
        for finding in result.follow_up:
            lines += [f"- **{finding.rule}** `{finding.path}`: {finding.message}", f"  {finding.suggestion}"]
        lines.append("")
    if adoption is not None:
        told = {id(finding) for findings in declined.values() for finding in findings}
        left = [finding for finding in result.remaining if id(finding) not in told]
        if left:
            lines += ["## Left for hand work", "", *_by_rule(left, per_reason_limit)]
        lines += _note_lines(_adoption_notes(adoption))
    elif summary["left_for_tasks"]:
        lines += [
            "## Left for tasks",
            "",
            f"{summary['left_for_tasks']} findings in tiers B, C and U need hand work: "
            f"`{started_as()} migrate scan {quoted(result.target)}` lists them with their targets.",
            "",
        ]
    if result.scaffold is not None:
        lines += _scaffold_lines(result, per_reason_limit=2 * per_file_limit)
    new = (result.scaffold is not None and result.scaffold.files) or (adoption and adoption.copies)
    if diff and (changed or new):
        lines += ["## Diff", ""]
        if diff_file is not None:
            lines += [f"Exact patch written to {diff_file}.", ""]
        else:
            hidden = "The adapter's own files are not shown, and l" if adoption and adoption.copies else "L"
            lines += [
                f"{hidden}ines that look like keys or seed phrases are shown as <redacted>; "
                "--diff FILE writes the exact patch.",
                "",
                *patch_lines(result.diff(copies=False)),
                "",
            ]
    return "\n".join(lines).rstrip("\n") + "\n"


def _adoption_lines(result: ApplyResult, *, limit: int) -> list[str]:
    """Where the adapter goes, what to check about it, and which files stay without it."""
    adoption = result.adapter
    assert adoption is not None
    lines = ["## Adapter", ""]
    if adoption.copies:
        lines += [
            f"{_code(adapter.CORE)} becomes part of this repository. It keeps bittensor 10's names, arguments and "
            "results, on bittensor 10 and on 11.3, so the code that uses them stays as it is.",
            "",
        ]
        for copy in adoption.copies:
            what = "put back as this tool writes it" if copy.restored else "new"
            size = copy.text.count("\n")
            lines.append(f"- {_code(copy.path)}: {what}, {size:,} lines, SHA-256 `{adapter.sha256(copy.name)}`")
        lines += ["", "An image or a package that lists its files one by one has to list these too.", ""]
    elif adoption.homes and all(home.evidence == "package" for home in adoption.homes.values()):
        lines += [
            f"The code takes bittensor 10's names from the package {_code(adapter.PACKAGE)}, which one requirement line "
            "installs from this tool's public repository at a fixed commit. No file is added here.",
            "",
        ]
    elif adoption.after.adapter is None:
        unused = "Not needed: no file here uses a name of bittensor that it has."
        lines += ["No file takes it." if adoption.left else unused, ""]
    else:
        lines += ["Already in place.", ""]
    if result.problems:
        lines += [f"**It does not work as it is ({_plural(len(result.problems), 'problem')}):**", ""]
        lines += [f"- {_code(f'{item.path}:{item.line}')} {item.message}" for item in result.problems[:limit]]
        lines += _more(len(result.problems), limit)
    older = [pin for pin in result.before.dependencies if pin.admits_v10 is False and pin.admits_v11 is False]
    if older and adoption.after.adapter is not None:
        lines += [
            f"The adapter is bittensor {result.before.sdk_from}. What changed between the version installed until "
            "now and that one changes here too:",
            "",
            *(f"- {_code(f'{pin.path}:{pin.line}')} {_code(pin.raw)}" for pin in older),
            "",
        ]
    weak = [(path, home) for path, home in sorted(adoption.homes.items()) if home.evidence in _WEAK]
    if weak:
        lines += ["Start these once before you rely on them. That they find the adapter rests on weaker signs:", ""]
        lines += [f"- {_code(path)}: {_redact(home.because)}" for path, home in weak[:limit]]
        lines += _more(len(weak), limit)
    if adoption.left:
        lines += ["Not changed, though they use names that the adapter has:", ""]
        lines += [f"- {_code(path)}: {_redact(why)}" for path, why in [*adoption.left.items()][:limit]]
        lines += _more(len(adoption.left), limit)
    return lines


def _scaffold_lines(result: ApplyResult, *, per_reason_limit: int) -> list[str]:
    scaffold = result.scaffold
    assert scaffold is not None
    lines = ["## Scaffold", ""]
    if not (scaffold.files or scaffold.tasks or scaffold.existing or scaffold.withheld):
        return lines + ["No Synapse protocol that needs a bittensor 11.3 scaffold was found.", ""]
    lines += [
        "bittensor 11.3 replacements for the Synapse protocol: request and response models, a "
        "FastAPI router whose routes verify each request's signature before anything else, and an "
        "httpx client that signs exactly what it sends. Each file offered here compiled, scanned clean against "
        "11.3 and passed the integrity check that `migrate verify` repeats; none of it was run.",
        "",
    ]
    if scaffold.files:
        lines += [f"New files ({'written' if result.written else 'planned, nothing written'}):", ""]
        lines += [f"- {_code(f.path)} ({f.kind} from {_code(f.source)})" for f in scaffold.files]
        lines.append("")
    if scaffold.existing:
        lines += ["Already there, not overwritten:", ""]
        lines += [f"- {_code(path)}" for path in scaffold.existing]
        lines.append("")
    if scaffold.withheld:
        lines += ["Not offered:", ""]
        lines += [f"- {_code(path)}: {_redact(reason)}" for path, reason in scaffold.withheld]
        lines.append("")
    if scaffold.tasks:
        lines += [f"### Scaffold tasks ({len(scaffold.tasks)})", ""]
        by_kind: dict[str, list] = {}
        for task in scaffold.tasks:
            by_kind.setdefault(task.kind, []).append(task)
        for kind, tasks in by_kind.items():
            lines += [f"#### {kind} ({len(tasks)})", ""]
            for task in tasks[:per_reason_limit]:
                lines.append(f"- `{task.path}:{task.line}` {_redact(task.message)}")
            if len(tasks) > per_reason_limit:
                lines.append(f"- ... and {len(tasks) - per_reason_limit} more (see --json)")
            lines.append("")
    return lines


def _redact(text: str) -> str:
    """``text`` unchanged, or ``<redacted>`` if it holds anything secret-shaped."""
    return "<redacted>" if safe_snippet(text, limit=len(text) + 1) == "<redacted>" else text


def _apply_summary(result: ApplyResult) -> dict:
    return {
        "findings_before": len(result.before.findings),
        "rewritten": len(result.applied),
        "not_rewritten": sum(1 for finding in result.remaining if finding.tier == "A"),
        "left_for_tasks": sum(1 for finding in result.remaining if finding.tier != "A"),
        "findings_after": len(result.remaining),
        "files_changed": len(result.changed),
    }


def patch_lines(diff: str) -> list[str]:
    """The diff in a fence, and without what looks like a key."""
    shown = _redacted_diff(diff).rstrip("\n").split("\n")
    fence = "`" * max([3, *(len(run) + 1 for line in shown for run in re.findall(r"`+", line))])
    return [f"{fence}diff", *shown, fence]


def _redacted_diff(diff: str) -> str:
    """The diff with every line safe_snippet would hide replaced by <redacted>, marker kept."""
    shown = []
    for line in diff.split("\n"):
        line = line.rstrip("\r")
        if line[:1] in ("+", "-", " ") and safe_snippet(line[1:]) == "<redacted>":
            line = f"{line[0]}<redacted>"
        shown.append(line)
    return "\n".join(shown)


def _one_line(text: str) -> str:
    return " ".join(text.split())


# --------------------------------------------------------------------------
# migrate verify
# --------------------------------------------------------------------------


def verify_to_dict(result: VerifyResult) -> dict:
    """The verification as data. Code and messages are already redacted by the scan."""
    setup = result.logging
    return {
        "schema": VERIFY_SCHEMA,
        "target": result.target,
        "baseline": result.baseline,
        "sdk_from": result.scan.sdk_from,
        "sdk_to": result.scan.sdk_to,
        "result": result.verdict,
        "notice": VERIFY_NOTICE,
        "summary": {
            "files_scanned": result.scan.files_scanned,
            "findings": len(result.scan.findings),
            "by_tier": {tier: result.scan.count(tier) for tier, _meaning in TIERS},
            "introduced": len(result.introduced),
            "broken": len(result.broken),
            "unchecked": len(result.scan.unchecked),
            "scaffold_problems": len(result.integrity),
            "scaffold_missing": len(result.missing),
            "deleted_imports": len(result.deleted_imports),
        },
        "introduced": [dataclasses.asdict(finding) for finding in result.introduced],
        "broken": [dataclasses.asdict(item) for item in result.broken],
        "deleted_imports": [dataclasses.asdict(item) for item in result.deleted_imports],
        "findings": [dataclasses.asdict(finding) for finding in result.scan.findings],
        "notes": [dataclasses.asdict(note) for note in result.scan.notes],
        "adapter": _adapter_to_dict(result.scan.adapter),
        "logging": {
            "status": result.logging_status,
            "required": result.logging_required,
            "searched": None if setup is None else setup.searched,
            "entries": [] if setup is None else list(setup.entries),
            "found": [] if setup is None else [dataclasses.asdict(item) for item in setup.found],
        },
        "scaffold": {
            "files": [{"path": path, "kind": kind} for path, kind in result.scaffold],
            "problems": [dataclasses.asdict(problem) for problem in result.integrity],
            "missing": list(result.missing),
        },
        "unchecked": [dataclasses.asdict(item) for item in result.scan.unchecked],
        "unparseable": [dataclasses.asdict(item) for item in result.scan.unparseable],
        "skipped": list(result.scan.skipped),
        "exit_code": result.exit_code,
    }


def verify_to_json(result: VerifyResult) -> str:
    return json.dumps(verify_to_dict(result), indent=2, sort_keys=True) + "\n"


def verify_to_markdown(result: VerifyResult, *, limit: int = 50) -> str:
    """The verification for a person: the result and why, then each part of it."""
    scan = result.scan
    scanned = f"{scan.files_scanned} Python files scanned"
    if scan.unparseable:
        scanned += f", {len(scan.unparseable)} not analysed"
    against = f"baseline {_code(result.baseline)}" if result.baseline is not None else "no baseline"
    lines = [
        "# Bittensor 11 migration: verification",
        "",
        f"{_code(result.target)} · {against} · bittensor {scan.sdk_from} -> {scan.sdk_to} · {scanned}",
        "",
        f"**Result: {result.verdict.upper()}** — {_verdict_reason(result)}",
        "",
        f"> {VERIFY_NOTICE}",
        "",
    ]
    if result.introduced:
        lines += [f"## Introduced by the migration ({len(result.introduced)})", ""]
        lines += [
            "Findings the code before the migration did not have (compared by file, rule and message).",
            "",
        ]
        for finding in result.introduced[:limit]:
            entry = f"- {_code(f'{finding.path}:{finding.line}')} **{finding.rule}**"
            lines += [f"{entry} {_code(finding.code)}" if finding.code else entry, f"  {finding.message}"]
        lines += _more(len(result.introduced), limit)
    if result.broken:
        lines += [f"## Broken files ({len(result.broken)})", ""]
        if result.baseline is not None:
            lines += ["Files the migration changed or added that compiled before and no longer do.", ""]
        else:
            lines += ["Files that mention bittensor and do not compile.", ""]
        lines += [f"- {_code(f'{item.path}:{item.line}')} {item.message}" for item in result.broken[:limit]]
        lines += _more(len(result.broken), limit)
    if result.deleted_imports:
        lines += [
            f"## Imports of deleted modules ({len(result.deleted_imports)})",
            "",
            "Modules the code before the migration had and this tree does not, still imported here: "
            "each import raises when it runs. Import the replacement instead (for a retired protocol "
            "module, the generated models and client), or remove the import.",
            "",
        ]
        lines += [
            f"- {_code(f'{item.path}:{item.line}')} {_redact(item.message)}"
            for item in result.deleted_imports[:limit]
        ]
        lines += _more(len(result.deleted_imports), limit)
    if result.scaffold or result.integrity or result.missing:
        lines += _scaffold_check_lines(result, limit)
    lines += _adapter_lines(scan.adapter, limit=limit)
    if scan.findings:
        lines += [f"## Remaining work ({len(scan.findings)})", ""]
        lines += _tier_table(scan)
        for rule_id, rule in RULES.items():
            count = sum(1 for finding in scan.findings if finding.rule == rule_id)
            if count:
                lines.append(f"- {rule_id} — {rule.title}: {count}")
        lines += [
            "",
            f"`{started_as()} migrate apply {quoted(result.target)}` rewrites tier A; "
            f"`{started_as()} migrate scan {quoted(result.target)}` lists every finding with its 11.3 target.",
            "",
        ]
    lines += ["## Logging", "", *_logging_lines(result), ""]
    lines += _note_lines(scan.notes)
    if scan.unchecked:
        places: dict[str, list[str]] = {}
        for item in scan.unchecked:
            places.setdefault(item.message, []).append(f"{item.path}:{item.line}")
        lines += [
            f"## Not checked: native code ({len(places)})",
            "",
            "These references resolve into bittensor's native extension (bittensor_core), whose "
            "members the 11.3 index does not list, so how they are used is not checked.",
            "",
        ]
        for path, where in list(places.items())[:limit]:
            more = f" and {len(where) - 1} more" if len(where) > 1 else ""
            lines.append(f"- {_code(path)} — {_code(where[0])}{more}")
        lines += _more(len(places), limit)
    if scan.unparseable:
        lines += ["## Files not analysed", ""]
        lines += [f"- {_code(f'{item.path}:{item.line}')} {item.message}" for item in scan.unparseable[:limit]]
        lines += _more(len(scan.unparseable), limit)
    return "\n".join(lines).rstrip("\n") + "\n"


def _scaffold_check_lines(result: VerifyResult, limit: int) -> list[str]:
    lines = [
        f"## Scaffold checks ({len(result.scaffold)})",
        "",
        "Files `migrate apply --scaffold` generated. Each server route must read the raw body and "
        "verify its signature before anything else; each client must send exactly the bytes it "
        "signed, bound to the receiving hotkey.",
        "",
    ]
    for path, kind in result.scaffold:
        problems = [problem for problem in result.integrity if problem.path == path]
        if problems:
            lines.append(f"- {_code(path)} ({kind}): **{_plural(len(problems), 'problem')}**")
            lines += [f"  - {_code(f'{p.path}:{p.line}')} {p.message}" for p in problems[:limit]]
            lines += [f"  {line}" for line in _more(len(problems), limit) if line]
        else:
            lines.append(f"- {_code(path)} ({kind}): passed")
    checked = {path for path, _kind in result.scaffold}
    others = [problem for problem in result.integrity if problem.path not in checked]
    if others:
        lines += ["", "Elsewhere in the repository, code that changes what the scaffold relies on:", ""]
        lines += [f"- {_code(f'{p.path}:{p.line}')} {p.message}" for p in others[:limit]]
        lines += _more(len(others), limit)
    if result.missing:
        lines += ["", f"Expected but missing ({len(result.missing)}): `apply --scaffold` generates these for the "
                      "baseline's Synapses. Restore them, or check by hand whatever replaced them: this "
                      "verification cannot.", ""]
        lines += [f"- {_code(path)}" for path in result.missing[:limit]]
        lines += _more(len(result.missing), limit)
    return lines + [""]


def _verdict_reason(result: VerifyResult) -> str:
    if result.exit_code == 2:
        parts = []
        checked = {path for path, _kind in result.scaffold}
        if any(problem.path in checked for problem in result.integrity):
            count = len({problem.path for problem in result.integrity if problem.path in checked})
            verb = "fails" if count == 1 else "fail"
            parts.append(f"{_plural(count, 'scaffold file')} {verb} the integrity check")
        if any(problem.path not in checked for problem in result.integrity):
            count = len({problem.path for problem in result.integrity if problem.path not in checked})
            verb = "changes" if count == 1 else "change"
            parts.append(f"{_plural(count, 'other file')} {verb} what the scaffold relies on")
        if result.introduced:
            parts.append(f"the migration introduced {_plural(len(result.introduced), 'finding')}")
        if result.broken:
            count = len(result.broken)
            if result.baseline is not None:
                which = "the migration changed or added"
            else:
                which = "that mentions bittensor" if count == 1 else "that mention bittensor"
            verb = "does not" if count == 1 else "do not"
            parts.append(f"{_plural(count, 'file')} {which} {verb} compile")
        if result.deleted_imports:
            count = len(result.deleted_imports)
            parts.append("1 import of a deleted module" if count == 1 else f"{count} imports of deleted modules")
        if result.scan.adapter is not None and result.scan.adapter.problems:
            parts.append(f"{_plural(len(result.scan.adapter.problems), 'problem')} with the adapter")
        return "; ".join(parts) + "."
    if result.exit_code == 1:
        parts = []
        if result.scan.findings:
            parts.append(f"{_plural(len(result.scan.findings), 'finding')} left")
        if result.logging_missing:
            parts.append("standard logging is not configured")
        if not result.scan.files_scanned:
            parts.append("there is no Python file to check")
        if result.missing:
            parts.append(f"{_plural(len(result.missing), 'expected scaffold file')} missing")
        return "; ".join(parts) + "."
    left = "no bittensor 10 usage left" + (" outside the adapter" if result.scan.adapter is not None else "")
    unread = sum(note.kind == UNREAD for note in result.scan.notes)
    more = f" Not read: {_plural(unread, 'package')} installed from git (see Also check)." if unread else ""
    if result.baseline is None:
        return f"{left} and every file that mentions bittensor compiles.{more}"
    return f"{left}, and the migration introduced no finding and broke no file.{more}"


def _logging_lines(result: VerifyResult) -> list[str]:
    status = result.logging_status
    if status == "not checked":
        return [
            "Not checked: no baseline. Pass --baseline DIR, a copy of the code before the "
            "migration, to check that standard logging is configured where it is needed."
        ]
    if status == "not required":
        if result.scan.adapter is not None and result.scan.adapter.loggers:
            return ["Not required: the code logs through bittensor 10's logging, which the adapter carries."]
        return ["Not required: the code before the migration did not log through bt.logging."]
    setup = result.logging
    assert setup is not None
    if status == "found":
        return [f"- {_code(f'{item.path}:{item.line}')} {item.message}" for item in setup.found]
    where = (
        "nothing the entrypoints (" + ", ".join(_code(entry) for entry in setup.entries) + ") import"
        if setup.searched == "entrypoints"
        else "nothing in the repository (no miner or validator entrypoint was found)"
    )
    return [
        f"**Missing.** The code before the migration logged through bt.logging, and {where} "
        "configures standard logging, so its INFO and DEBUG messages are not shown.",
        "",
        RULES["B-LOG-SETUP"].suggestion,
    ]


def _plural(count: int, noun: str) -> str:
    return f"{count} {noun}{'' if count == 1 else 's'}"


def _more(total: int, limit: int) -> list[str]:
    return [f"- ... and {total - limit} more (see --json)", ""] if total > limit else [""]


# --------------------------------------------------------------------------
# migrate tasks
# --------------------------------------------------------------------------

PROVE_NOTICE = (
    "Read only: no wallet of yours was opened, nothing was written to a chain and no code of a repository ran. Both "
    "sides ran the same questions, written for bittensor 10: with 10.5.0 installed the official SDK answers them "
    "itself, with 11.3 the adapter does. What no question asks was not compared."
)
_GROUP_LABELS = {
    "chain": "Chain reads",
    "metagraph": "Metagraph fields",
    "offline": "Amounts, keys, wallets, logging, helpers (no chain)",
    "messages": "Messages between miners and validators (no chain)",
}


def prove_to_dict(result: ProveResult) -> dict:
    """The comparison as data; where two answers are not equal, with the first place where they part."""
    rows = []
    for row in result.rows:
        one = {"call": row.call, "group": row.group, "client": row.client, "status": row.status}
        if row.status != SAME:
            place, first, second = first_difference(row.v10, row.v11)
            one |= {"why": row.why, "at": place, "v10": _answer(first), "v11": _answer(second)}
        rows.append(one)
    return {
        "schema": PROVE_SCHEMA,
        "target": result.target,
        "network": result.network,
        "netuid": result.netuid,
        "block": result.block,
        "inputs": result.inputs,
        "v10": {"bittensor": result.v10.sdk, "python": result.v10.python},
        "v11": {"bittensor": result.v11.sdk, "python": result.v11.python},
        "adapter": {name: adapter.sha256(name) for name in adapter.FILES},
        "summary": {"questions": len(result.rows), **{status: result.count(status) for status in STATUSES}},
        "used": [dataclasses.asdict(one) for one in result.used],
        "problems": [dataclasses.asdict(item) for item in result.problems],
        "rows": rows,
        "exit_code": result.exit_code,
    }


def prove_to_json(result: ProveResult) -> str:
    return json.dumps(prove_to_dict(result), indent=2, ensure_ascii=False) + "\n"


def prove_to_markdown(result: ProveResult, *, limit: int = 50) -> str:
    """The comparison for a person: the result, the counts, then everything that was not simply the same."""
    repo = [_code(result.target)] if result.target is not None else []
    where = [f"netuid {result.netuid} at block {result.block} of {_code(result.network)}"] if result.network else []
    sides = f"bittensor {result.v10.sdk} (Python {result.v10.python}) and "
    sides += f"the adapter on bittensor {result.v11.sdk} (Python {result.v11.python})"
    lines = [
        "# The same questions to both SDKs",
        "",
        " · ".join([*repo, *(where or ["no chain asked"]), sides]),
        "",
        _outcome(result),
        "",
        f"> {PROVE_NOTICE}",
        "",
        "| Questions | Asked | Same | Same error, other words | Known difference | Different | Not available "
        "| Not compared |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for group in GROUPS:
        for client in dict.fromkeys(row.client for row in result.rows if row.group == group):
            rows = [row for row in result.rows if (row.group, row.client) == (group, client)]
            counts = [sum(row.status == status for row in rows) for status in STATUSES]
            label = _GROUP_LABELS[group] + (f", {client} client" if client else "")
            lines.append(f"| {label} | {len(rows)} | {' | '.join(map(str, counts))} |")
    lines.append("")
    if result.problems:
        lines += [
            f"## The adapter in this repository ({len(result.problems)})",
            "",
            "The answers above are those of the adapter as this tool writes it. Here it is another one, or not found:",
            "",
        ]
        lines += [f"- {_code(f'{item.path}:{item.line}')} {item.message}" for item in result.problems[:limit]]
        lines += _more(len(result.problems), limit)
    for status, title in (
        (DIFFERENT, "Differences"),
        (GONE, "Not available"),
        (LOST, "Not compared"),
        (KNOWN, "Known differences"),
        (WORDS, "Same error, other words"),
    ):
        rows = [row for row in result.rows if row.status == status]
        if rows:
            lines += [f"## {title} ({len(rows)})", ""]
            for row in rows[:limit]:
                lines += _row_lines(row, result.v10, result.v11)
            lines += _more(len(rows), limit)
    if result.used:
        lines += _used_lines(result, limit)
    lines += [
        "## What was compared",
        "",
        "Both sides got the same block and the same inputs"
        + (f": {_cell(', '.join(f'{key} {value}' for key, value in result.inputs.items()), 1000)}." if result.inputs
           else "."),
        "",
        *(f"- {_code(name)}: SHA-256 `{adapter.sha256(name)}`" for name in adapter.FILES),
        "",
        "The questions are in `auditor/migrate/adapter/probes.py`; every answer can be kept with `--answers DIR`.",
    ]
    return "\n".join(lines).rstrip("\n") + "\n"


def _outcome(result: ProveResult) -> str:
    asked, different = len(result.rows), result.count(DIFFERENT)
    missing = result.count(GONE) + result.count(LOST)
    if not asked:
        return "**Result: NOTHING COMPARED** — neither side answered a question."
    if different:
        return f"**Result: DIFFERENT** — {different} of {_plural(asked, 'answer')} not the same."
    if missing:
        return f"**Result: NOT ALL COMPARED** — {missing} of {_plural(asked, 'question')} could not be compared."
    known = result.count(KNOWN)
    beside = f", {known} of them with a known difference" if known else ""
    return f"**Result: SAME** — {_plural(asked, 'question')}, the same answers{beside}."


def _row_lines(row: Row, v10: Side, v11: Side) -> list[str]:
    client = f" ({row.client} client)" if row.client else ""
    place, first, second = first_difference(row.v10, row.v11)
    lines = [f"- {_code(row.call)}{client}" + (f": {row.why}" if row.why else "")]
    if row.status not in (GONE, LOST) or first != second:
        at = f"at {_code(place)}: " if place not in ("", ".message", ".error") else ""
        lines.append(f"  {at}{v10.sdk} {_code(_answer(first))}, {v11.sdk} {_code(_answer(second))}")
    return lines


def _used_lines(result: ProveResult, limit: int) -> list[str]:
    asked = sum(one.asked > 0 for one in result.used)
    lines = [
        f"## What this repository uses ({len(result.used)})",
        "",
        f"The names of bittensor 10 in its code outside tests, and what the questions about them gave: {asked} of "
        f"{len(result.used)} were compared.",
        "",
        "| Name | First used at | Files | Questions | Result |",
        "|---|---|---|---|---|",
    ]
    for one in result.used[:limit]:
        place = _code(f"{one.path}:{one.line}")
        lines.append(f"| {_code(one.name)} | {place} | {one.files} | {one.asked or '-'} | {_cell(one.result)} |")
    return [*lines, *(_more(len(result.used), limit))]


def _answer(value: object, limit: int = 300) -> str:
    text = json.dumps(value, ensure_ascii=False)
    return text if len(text) <= limit else text[: limit - 3] + "..."


TASKS_GUIDE = (
    "For people and AI coding tools: work through the tasks in order, phase by phase, and keep to the rules "
    "below in every one. Line numbers are where each place was when this list was made; edits move them, so "
    "find each place by its code. When a phase is done, make the list again: it shows what is left."
)
_PHASE_INTRO = {
    "fix": "`migrate verify` rejects these: fix them first, or nothing else can be accepted.",
    "models": "Each Synapse became a request model and a response model in the generated models file. Settle "
    "their fields and types first: the handlers and calls below use them.",
    "server": "The generated server answers each request: port each forward function into its Handlers method "
    "and each blacklist into check_caller, then replace the axon with the generated app.",
    "client": "The generated query functions send each request, signed for its receiving miner: replace each "
    "dendrite call and the dendrite itself.",
    "chain": "Port the Subtensor, metagraph, wallet and module calls to the 11.3 targets named below.",
    "config": "bittensor 11.3 parses no command line: keep each flag with argparse (or your own settings) and "
    "pass the values to bittensor.Subtensor and bittensor.Wallet.",
    "logging": "Log through the standard library: a module logger in each file, logging configured where the "
    "program starts.",
    "retire": "Once the replacements are in place, delete the bittensor 10 protocol: its Synapse classes and "
    "every import of their modules.",
    "tests": "Bring the tests to the migrated code.",
    "check": "The scan could not resolve these (names chosen at run time): check each by hand.",
    "dependencies": "Last: declare what the migrated code imports, and pin bittensor 11.",
}
_KIND_LABELS = {
    "introduced": "introduced by the migration",
    "broken": "file does not compile",
    "integrity": "generated file changed",
    "missing-scaffold": "generated file missing",
    "deleted-import": "import of a deleted module",
    "adapter": "the adapter does not work as it is",
    "logging-setup": "configure logging where the program starts",
    "deserialize": "port deserialize",
    "method": "Synapse method not copied",
    "hash-fields": "required_hash_fields is not needed",
    "dropped": "base or inner class not carried over",
    "unresolved-name": "type or setting not copied",
    "bittensor-type": "bittensor type not copied",
    "field-side": "which side fills this field",
    "forward": "port the forward function",
    "blacklist": "port the blacklist into check_caller",
    "priority": "priority function: no replacement",
    "verify-fn": "verify function: replaced by the generated routes",
    "streaming": "streaming Synapse: serve it by hand",
    "not-attached": "Synapse no axon serves",
    "attach": "axon.attach argument not resolved",
    "conflict": "scaffold not generated: output paths collide",
    "self-check": "scaffold not generated: failed its self-check",
    "wire-server": "replace the axon with the generated server",
    "call-site": "replace the dendrite call",
    "wire-client": "replace the dendrite with the generated client",
    "retire-class": "delete the Synapse class",
    "retire-import": "stop loading the protocol module",
    "package-import": "the package __init__ loads the protocol module",
    "scaffold-deps": "declare the packages the scaffold imports",
}


def tasks_to_dict(tl: TaskList) -> dict:
    """The task list as data. Every source line and text is redacted."""
    from .tasks import PHASES

    ids = [pid for pid, _text in tl.prohibitions()]
    by_phase = {phase: count for phase, _heading in PHASES if (count := sum(t.phase == phase for t in tl.tasks))}
    return {
        "schema": TASKS_SCHEMA,
        "target": tl.target,
        "baseline": tl.baseline,
        "sdk_from": tl.sdk_from,
        "sdk_to": tl.sdk_to,
        "acceptance": tl.acceptance,
        "prohibitions": [{"id": pid, "text": text} for pid, text in tl.prohibitions()],
        "instead": tl.instead,
        "before": [_redact(step) for step in tl.before],
        "summary": {"tasks": len(tl.tasks), "files": len(tl.files()), "by_phase": by_phase},
        "tasks": [
            {
                "id": task.id,
                "phase": task.phase,
                "kind": task.kind,
                "tier": task.tier,
                "path": task.path,
                "line": task.line,
                "snippet": safe_snippet(task.snippet),
                "change": _redact(task.change),
                "action": _redact(task.action),
                "target": None if task.target is None else _redact(task.target),
                "signature": None if task.signature is None else _redact(task.signature),
                "in_tests": task.in_tests,
                "prohibitions": ids,
                "done_when": _done_when(tl),
            }
            for task in tl.tasks
        ],
        "exit_code": tl.exit_code,
    }


def tasks_to_json(tl: TaskList) -> str:
    return json.dumps(tasks_to_dict(tl), indent=2, sort_keys=True) + "\n"


def tasks_to_markdown(tl: TaskList, shown: Collection[Task] | None = None, *, rules: bool = True) -> str:
    """The task list for an AI coding tool, or a person: rules, acceptance, then the tasks phase by phase.

    With ``shown`` only these tasks; without ``rules`` nothing of what holds for all of them.
    """
    from .tasks import PHASES

    against = f"baseline {_code(tl.baseline)}" if tl.baseline is not None else "no baseline"
    lines = [
        f"# Bittensor 11 migration tasks: {_code(tl.target)}",
        "",
        f"{_plural(len(tl.tasks), 'task')} in {_plural(len(tl.files()), 'file')} · {against} · "
        f"bittensor {tl.sdk_from} -> {tl.sdk_to}",
        "",
    ]
    if not tl.tasks:
        lines += [
            f"No migration tasks: nothing is left to migrate here. {_code(tl.acceptance)} confirms it.",
            "",
        ]
        if tl.before:
            lines += ["## Before you start", "", *(f"{n}. {_redact(step)}" for n, step in enumerate(tl.before, 1)), ""]
        return "\n".join(lines).rstrip("\n") + "\n"
    lines += _tasks_rules(tl) if rules else []
    number = 0
    for phase, heading in PHASES:
        tasks = [task for task in tl.tasks if task.phase == phase]
        if not tasks:
            continue
        number += 1
        listed = tasks if shown is None else [task for task in tasks if task in shown]
        if not listed:
            continue
        lines += [f"## {number}. {heading} ({len(tasks)})", "", _PHASE_INTRO.get(phase, ""), ""]
        for path in dict.fromkeys(task.path for task in listed):
            lines += [f"### {_code(path)}", ""]
            for task in (t for t in listed if t.path == path):
                lines += _task_lines(task)
            lines.append("")
    return "\n".join(lines).rstrip("\n") + "\n"


def _tasks_rules(tl: TaskList) -> list[str]:
    """What holds for every task: how to work, what not to do, when it is done, what comes first."""
    lines = [f"> {TASKS_GUIDE}", ""]
    if tl.instead:
        lines += [
            f"This list moves the code to bittensor 11's own API. To keep the code as it is, run {_code(tl.instead)} "
            "instead: it changes only import lines, paths that tests patch, and requirements.",
            "",
        ]
    lines += ["## Rules for every task", ""]
    lines += [f"{number}. {text}" for number, (_pid, text) in enumerate(tl.prohibitions(), start=1)]
    lines += [
        "",
        "## Acceptance",
        "",
        f"The migration is done when {_code(tl.acceptance)} exits 0 and {_code(tl.relist)} lists no task.",
        "",
    ]
    if tl.before:
        lines += ["## Before you start", "", *(f"{n}. {_redact(step)}" for n, step in enumerate(tl.before, 1)), ""]
    return lines


def _task_lines(task: Task) -> list[str]:
    lines = [f"- [ ] **{task.id}** line {task.line} · {_kind_label(task.kind)}"]
    snippet = safe_snippet(task.snippet)
    if snippet:
        lines.append(f"  - Code: {_code(snippet)}")
    lines.append(f"  - Do: {_redact(task.action)}")
    if task.target is not None:
        lines.append(f"  - 11.3 target: {_code(_redact(task.target))}")
        if task.signature:
            lines += ["    ```python", *(f"    {line}" for line in _redact(task.signature).split("\n")), "    ```"]
    lines.append(f"  - What changes: {_redact(task.change)}")
    return lines


def _kind_label(kind: str) -> str:
    rule = RULES.get(kind)
    if rule is not None:
        return f"{kind} — {rule.title}"
    return _KIND_LABELS.get(kind, kind)


def _done_when(tl: TaskList) -> str:
    return (f"`{tl.relist}` no longer lists this kind of task at this place (find it by its code: line "
            f"numbers move), and once no task is left `{tl.acceptance}` exits 0.")


# --------------------------------------------------------------------------
# migrate ai
# --------------------------------------------------------------------------

_OUTCOMES = ("done", "done-earlier", "failed", "skipped", "not-attempted")


def ai_to_dict(result: AiResult) -> dict:
    """The run as data: outcomes and calls. No file content, no diff, no key; notes are redacted."""
    return {
        "schema": AI_SCHEMA,
        "target": result.target,
        "baseline": result.baseline,
        "api": result.api,
        "host": result.host,
        "model": result.model,
        "written": result.written,
        "stopped": None if result.stopped is None else _redact(result.stopped),
        "write_error": None if result.write_error is None else _redact(result.write_error),
        "summary": {outcome: sum(item.outcome == outcome for item in result.outcomes) for outcome in _OUTCOMES},
        "tasks": [
            {
                "id": item.id, "phase": item.phase, "kind": item.kind, "path": item.path, "line": item.line,
                "outcome": item.outcome, "attempts": item.attempts, "reason": _redact(item.reason),
                "summary": _redact(item.summary),
            }
            for item in result.outcomes
        ],
        "calls": [dataclasses.asdict(call) for call in result.calls],
        "changed_files": [path for path, _before, _after in result.changed],
        "left": len(result.left.tasks),
        "relist": result.left.relist,
        "acceptance": result.left.acceptance,
        "exit_code": result.exit_code,
    }


def ai_to_json(result: AiResult) -> str:
    return json.dumps(ai_to_dict(result), indent=2, sort_keys=True) + "\n"


def ai_to_markdown(result: AiResult, *, diff_file: str | None = None) -> str:
    """The run for a person: what was done, every call made, the diff and what is left."""
    count = Counter(item.outcome for item in result.outcomes)
    done = count["done"] + count["done-earlier"]
    others = [f"{count[outcome]} {outcome.replace('-', ' ')}" for outcome in ("failed", "skipped", "not-attempted")
              if count[outcome]]
    earlier = f", {count['done-earlier']} by a change made for an earlier task" if count["done-earlier"] else ""
    if result.write_error is not None:
        state = "nothing was written (see below)"
    else:
        state = "written" if result.written else "dry run: nothing was written (pass --write)"
    lines = [
        "# Bittensor 11 migration: AI direct mode",
        "",
        f"`{result.target}` · baseline `{result.baseline}` · model `{result.model}` via the {result.api} API at "
        f"`{result.host}`",
        "",
        f"**Result: {done} of {len(result.outcomes)} tasks done**{earlier}"
        + (f" ({', '.join(others)})" if others else "") + f"; {state}.",
        "",
        f"Each change was kept only after `migrate verify` accepted it against the baseline; verify does not run "
        f"the code. Review the diff and run the project's tests before you commit. Sent to {result.host}: each "
        f"attempted task, the file it names and the generated scaffold files given to read; files with key-shaped "
        f"text were not sent.",
        "",
    ]
    if result.stopped is not None:
        kept = "were written" if result.written else "are in the diff below"
        lines += [f"**Stopped:** {_cell(result.stopped)}. Changes accepted before it {kept}.", ""]
    if result.write_error is not None:
        lines += [f"**Not written:** {_cell(result.write_error)}. The accepted changes are in the diff below.", ""]
    lines += ["## Tasks", ""]
    if result.outcomes:
        lines += ["| Task | Where | Outcome | Tries | Note |", "| --- | --- | --- | --- | --- |"]
        lines += [
            f"| {item.id} | `{item.path}:{item.line}` | {item.outcome} | {item.attempts} | "
            f"{_cell(item.summary if item.outcome == 'done' else item.reason)} |"
            for item in result.outcomes
        ]
    else:
        lines.append("No task was selected.")
    lines += ["", "## Calls", ""]
    if result.calls:
        lines += ["| Task | Try | HTTP | Stop | Sent bytes | Received bytes | Seconds | Request SHA-256 | Result |",
                  "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
        lines += [
            f"| {call.task} | {call.attempt} | {call.status or '-'} | {_cell(call.stopped) or '-'} | {call.sent_bytes} | "
            f"{call.received_bytes} | {call.seconds:.2f} | {call.request_sha256[:12] or '-'} | {call.outcome} |"
            for call in result.calls
        ]
    else:
        lines.append("No call was made.")
    lines += ["", "## Diff", ""]
    if not result.changed:
        lines.append("No change was accepted.")
    elif diff_file is not None:
        lines.append(f"Exact patch written to {diff_file}.")
    else:
        shown = _redacted_diff(result.diff())
        fence = "`" * max([3, *(len(run) + 1 for run in re.findall(r"`+", shown))])
        lines += ["Lines that look like keys or seed phrases are shown as <redacted>; --diff FILE writes the exact "
                  "patch.", "", f"{fence}diff", shown.rstrip("\n"), fence]
    left = len(result.left.tasks)
    where = "in the target" if result.written or not result.changed else "once this diff is applied"
    lines += [
        "",
        "## What is left",
        "",
        f"{_plural(left, 'task')} left {where}. List them with `{result.left.relist}`; accept the migration with "
        f"`{result.left.acceptance}`.",
    ]
    return "\n".join(lines) + "\n"


def _cell(text: str, limit: int = 300) -> str:
    """One table cell: one line, redacted, pipes escaped, at most ``limit`` characters."""
    text = _redact(_one_line(text))
    if len(text) > limit:
        text = text[: limit - 3] + "..."
    return text.replace("|", "\\|")
