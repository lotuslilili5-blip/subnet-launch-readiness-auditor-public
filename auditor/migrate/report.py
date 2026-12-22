"""Render a migration scan, an automatic rewrite, a verification, a task list or an AI run as JSON or Markdown."""

from __future__ import annotations

import dataclasses
import json
import re
from collections import Counter
from typing import TYPE_CHECKING

from auditor.secrets import safe_snippet

from .rules import RULES
from .scan import Finding, ScanResult
from .sdkindex import PINNED

if TYPE_CHECKING:
    from .aifix import AiResult
    from .apply import ApplyResult
    from .tasks import Task, TaskList
    from .verify import VerifyResult

SCHEMA = "slra-migrate-scan/1"
APPLY_SCHEMA = "slra-migrate-apply/1"
VERIFY_SCHEMA = "slra-migrate-verify/1"
TASKS_SCHEMA = "slra-migrate-tasks/1"
AI_SCHEMA = "slra-migrate-ai/1"
VERIFY_NOTICE = (
    "Static check: the code was scanned and compiled, never imported or run, so a pass "
    "says the code matches bittensor 11.1.0's API as written, not that the program works."
)
NOTICE = (
    "Mappings come from the bittensor 10.5.0 and 11.1.0 sources and were checked "
    "against the official migration guide (docs/migration.mdx in RaoFoundation/subtensor "
    "as of the 11.1.0 release, commit 52d7e7cf); where the two disagree, findings follow "
    "the source. A finding that says \"The migration guide maps it to\" repeats the "
    "guide's 11.1.0 target, which exists, without comparing its arguments or result "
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
    if result.findings:
        lines += _tier_table(result)
    elif result.unparseable:
        missed = len(result.unparseable)
        lines += [
            "No Bittensor 10-only usage found in the files that could be analysed; "
            f"{missed} Python file{'' if missed == 1 else 's'} could not be analysed (listed below).",
            "",
        ]
    else:
        lines += ["No Bittensor 10-only usage found.", ""]
    lines += _dependencies(result)
    for rule_id, rule in RULES.items():
        items = [finding for finding in result.findings if finding.rule == rule_id]
        if items:
            lines += [f"### {rule_id} — {rule.title} ({len(items)})", "", rule.suggestion, ""]
            lines += _entries(items, rule.suggestion, per_rule_limit)
    if result.unparseable:
        lines += ["## Files not analysed", ""]
        lines += [f"- `{item.path}:{item.line}` {item.message}" for item in result.unparseable]
        lines.append("")
    if result.skipped:
        lines += ["## Skipped", ""]
        lines += [f"- `{path}` — a vendored copy of the bittensor SDK" for path in result.skipped]
        lines.append("")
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
        "scaffold": _scaffold_dict(result),
        "exit_code": result.exit_code,
    }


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
    result: ApplyResult, *, diff_file: str | None = None, per_file_limit: int = 20, per_reason_limit: int = 10
) -> str:
    """The rewrite for a person: what changed, what did not and why, what is left, the diff.

    The printed diff hides secret-shaped lines; with ``diff_file`` it is replaced by
    a pointer to that file, which holds the exact patch.
    """
    summary = _apply_summary(result)
    mode = "written" if result.written else "planned, nothing written"
    lines = [
        "# Bittensor 11 migration: automatic rewrite",
        "",
        f"{_code(result.target)} · bittensor {result.before.sdk_from} -> {result.before.sdk_to} · {mode}",
        "",
        "| Findings before | Rewritten | Not rewritten | Left for tasks | Files changed |",
        "|---:|---:|---:|---:|---:|",
        f"| {summary['findings_before']} | {summary['rewritten']} | {summary['not_rewritten']} "
        f"| {summary['left_for_tasks']} | {summary['files_changed']} |",
        "",
    ]
    changed = result.changed
    if changed:
        lines += ["## Rewritten", ""]
        for plan in changed:
            lines += [f"### {_code(plan.path)} ({len(plan.changes)})", ""]
            for change in plan.changes[:per_file_limit]:
                old = _code(safe_snippet(_one_line(change.old)))
                if not change.new:
                    lines.append(f"- L{change.line} {old} removed")
                    continue
                entry = f"- L{change.line} {old} -> {_code(safe_snippet(_one_line(change.new)))}"
                lines.append(f"{entry} ({change.note})" if change.note else entry)
            if len(plan.changes) > per_file_limit:
                lines.append(f"- ... and {len(plan.changes) - per_file_limit} more (see --json)")
            if plan.added:
                lines.append("- added: " + ", ".join(_code(line) for line in plan.added))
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
    if summary["left_for_tasks"]:
        lines += [
            "## Left for tasks",
            "",
            f"{summary['left_for_tasks']} findings in tiers B, C and U need hand work: "
            f"`python3 -m auditor migrate scan {result.target}` lists them with their targets.",
            "",
        ]
    if result.scaffold is not None:
        lines += _scaffold_lines(result, per_reason_limit=2 * per_file_limit)
    if changed or (result.scaffold is not None and result.scaffold.files):
        lines += ["## Diff", ""]
        if diff_file is not None:
            lines += [f"Exact patch written to {diff_file}.", ""]
        else:
            shown = _redacted_diff(result.diff())
            fence = "`" * max([3, *(len(run) + 1 for run in re.findall(r"`+", shown))])
            lines += [
                "Lines that look like keys or seed phrases are shown as <redacted>; "
                "--diff FILE writes the exact patch.",
                "",
                f"{fence}diff",
                shown.rstrip("\n"),
                fence,
                "",
            ]
    return "\n".join(lines).rstrip("\n") + "\n"


def _scaffold_lines(result: ApplyResult, *, per_reason_limit: int) -> list[str]:
    scaffold = result.scaffold
    assert scaffold is not None
    lines = ["## Scaffold", ""]
    if not (scaffold.files or scaffold.tasks or scaffold.existing or scaffold.withheld):
        return lines + ["No Synapse protocol that needs a bittensor 11.1.0 scaffold was found.", ""]
    lines += [
        "bittensor 11.1.0 replacements for the Synapse protocol: request and response models, a "
        "FastAPI router whose routes verify each request's signature before anything else, and an "
        "httpx client that signs exactly what it sends. Each file offered here compiled, scanned clean against "
        "11.1.0 and passed the integrity check that `migrate verify` repeats; none of it was run.",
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
        "files_changed": len(result.changed),
    }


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
    if scan.findings:
        lines += [f"## Remaining work ({len(scan.findings)})", ""]
        lines += _tier_table(scan)
        for rule_id, rule in RULES.items():
            count = sum(1 for finding in scan.findings if finding.rule == rule_id)
            if count:
                lines.append(f"- {rule_id} — {rule.title}: {count}")
        lines += [
            "",
            f"`python3 -m auditor migrate apply {result.target}` rewrites tier A; "
            f"`python3 -m auditor migrate scan {result.target}` lists every finding with its 11.1.0 target.",
            "",
        ]
    lines += ["## Logging", "", *_logging_lines(result), ""]
    if scan.unchecked:
        places: dict[str, list[str]] = {}
        for item in scan.unchecked:
            places.setdefault(item.message, []).append(f"{item.path}:{item.line}")
        lines += [
            f"## Not checked: native code ({len(places)})",
            "",
            "These references resolve into bittensor's native extension (bittensor_core), whose "
            "members the 11.1.0 index does not list, so how they are used is not checked.",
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
        return "; ".join(parts) + "."
    if result.exit_code == 1:
        parts = []
        if result.scan.findings:
            parts.append(f"{_plural(len(result.scan.findings), 'finding')} left")
        if result.logging_missing:
            parts.append("standard logging is not configured")
        if result.missing:
            parts.append(f"{_plural(len(result.missing), 'expected scaffold file')} missing")
        return "; ".join(parts) + "."
    if result.baseline is None:
        return "no bittensor 10 usage left and every file that mentions bittensor compiles."
    return "no bittensor 10 usage left, and the migration introduced no finding and broke no file."


def _logging_lines(result: VerifyResult) -> list[str]:
    status = result.logging_status
    if status == "not checked":
        return [
            "Not checked: no baseline. Pass --baseline DIR, a copy of the code before the "
            "migration, to check that standard logging is configured where it is needed."
        ]
    if status == "not required":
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
    "chain": "Port the Subtensor, metagraph, wallet and module calls to the 11.1.0 targets named below.",
    "config": "bittensor 11.1.0 parses no command line: keep each flag with argparse (or your own settings) and "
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


def tasks_to_markdown(tl: TaskList) -> str:
    """The task list for an AI coding tool, or a person: rules, acceptance, then the tasks phase by phase."""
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
    lines += [f"> {TASKS_GUIDE}", "", "## Rules for every task", ""]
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
    number = 0
    for phase, heading in PHASES:
        tasks = [task for task in tl.tasks if task.phase == phase]
        if not tasks:
            continue
        number += 1
        lines += [f"## {number}. {heading} ({len(tasks)})", "", _PHASE_INTRO.get(phase, ""), ""]
        for path in dict.fromkeys(task.path for task in tasks):
            lines += [f"### {_code(path)}", ""]
            for task in (t for t in tasks if t.path == path):
                lines += _task_lines(task)
            lines.append("")
    return "\n".join(lines).rstrip("\n") + "\n"


def _task_lines(task: Task) -> list[str]:
    lines = [f"- [ ] **{task.id}** line {task.line} · {_kind_label(task.kind)}"]
    snippet = safe_snippet(task.snippet)
    if snippet:
        lines.append(f"  - Code: {_code(snippet)}")
    lines.append(f"  - Do: {_redact(task.action)}")
    if task.target is not None:
        lines.append(f"  - 11.1.0 target: {_code(_redact(task.target))}")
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
