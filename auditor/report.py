"""Markdown and JSON rendering. Evidence only; secret values never included."""
from __future__ import annotations
import json
from auditor.model import PASS, Report

_ICON = {"pass": "PASS", "warn": "WARN", "fail": "FAIL"}

_ARCHIVED_RISK = (
    "Repository is archived on its host (caller-supplied via --archived; "
    "an offline audit cannot detect archive status). The score below "
    "reflects static structure only and does not include maintenance risk: "
    "an archived template may be unmaintained and its dependencies stale."
)

_SCORE_EXPLANATION = (
    "percent = points / points_max * 100, where points_max is the scored "
    "maximum (Docs 25 + Structure 25 + Tests/CI 20 + Security 20 = 90); "
    "19 scored checks. PASS = 1, WARN = 0.5, FAIL = 0. Each category "
    "averages its checks before weighting and rounding to two decimals. "
    "Activity is unscored. A hard fail overrides the threshold. "
    "Archive status does not change points or the gate."
)

_RUNTIME_NOTE = (
    "Runtime not verified: target code was not executed, and SDK "
    "compatibility, network interaction, and live miner/validator "
    "behaviour were not checked. A passing static gate only means the "
    "scored evidence was found in this snapshot."
)


def _gate_line(r: Report) -> str:
    if r.hard_fail:
        return "Static gate: HARD FAIL (exit 2)"
    if r.exit_code == 1:
        return f"Static gate: below threshold {r.threshold:.2f} (exit 1)"
    return f"Static gate: passed at threshold {r.threshold:.2f} (exit 0)"


def to_dict(r: Report) -> dict:
    return {
        "target": r.target, "percent": round(r.percent, 2),
        "points": round(r.points, 2),
        "points_max": r.points_max, "score_explanation": _SCORE_EXPLANATION,
        "threshold": r.threshold,
        "hard_fail": r.hard_fail, "hard_fail_reasons": list(r.hard_fail_reasons),
        "exit_code": r.exit_code, "counts": r.counts,
        "archived": r.archived,
        "archive_status": "archived" if r.archived else "unknown",
        "archive_status_source": (
            "caller-supplied via --archived" if r.archived
            else "not supplied; offline audit cannot detect archive status"
        ),
        "maintenance_risk": _ARCHIVED_RISK if r.archived else None,
        "runtime_verified": False,
        "runtime_note": _RUNTIME_NOTE,
        "categories": [{"id": c.id, "title": c.title,
                        "score": None if c.score is None else round(c.score, 2),
                        "max": c.max, "scored": c.scored, "hint": c.hint}
                       for c in r.categories],
        "checks": [{"id": c.id, "name": c.name, "category": c.category,
                    "status": c.status, "points": c.points, "scored": c.scored,
                    "hard_fail": c.hard_fail, "summary": c.summary,
                    "evidence": [{"path": e.path, "line": e.line, "message": e.message}
                                 for e in c.evidence]} for c in r.checks],
        "note": "Static readiness only; a high score is not a launch guarantee.",
    }


def to_json(r: Report) -> str:
    return json.dumps(to_dict(r), indent=2, ensure_ascii=False)


def to_lines(r: Report) -> str:
    """One line for each place of a scored check that did not pass, as linters print them, and the verdict."""
    lines = [f"{e.path}:{max(e.line, 1)}:1: {c.id} {_ICON[c.status]} {e.message or c.summary}"
             for c in r.checks if c.scored and c.status != PASS for e in c.evidence]
    return "\n".join([*lines, f"{_gate_line(r)}, {r.percent:.2f}/100"]) + "\n"


def to_markdown(r: Report) -> str:
    lines = [f"# Subnet Launch Readiness: {r.percent:.2f}/100", ""]
    # First screen: maintenance risk, gate verdict, unverified runtime —
    # before the score breakdown, so a high number cannot hide them.
    if r.archived:
        lines += ["## ⚠ Maintenance risk: high (archived repository)", "",
                  _ARCHIVED_RISK, ""]
    else:
        lines += ["- Archive status: unknown (not supplied; an offline "
                  "audit cannot detect it — pass `--archived` when the "
                  "host marks the repository archived)"]
    lines += [
        f"- {_gate_line(r)} — {r.percent:.2f}/100",
        f"- {_RUNTIME_NOTE}",
        f"- Target: `{r.target}`",
        f"- Points: {r.points:.2f}/{r.points_max:.2f} scored points; "
        f"{r.percent:.2f}/100 = {r.points:.2f}/{r.points_max:.2f} x 100 "
        "(Docs 25 + Structure 25 + Tests/CI 20 + Security 20; "
        "activity unscored)",
        f"- Pass/Warn/Fail (including Activity): {r.counts['pass']}/{r.counts['warn']}/{r.counts['fail']}",
        "- 19 scored checks. PASS = 1, WARN = 0.5, FAIL = 0. "
        "Hard failures override the threshold. Archive status is separate.",
        "",
    ]
    if r.hard_fail:
        lines += ["## HARD FAIL", ""] + [f"- {x}" for x in r.hard_fail_reasons] + [""]
    lines += ["## Category subscores", "", "| Category | Score | Max |", "|---|---|---|"]
    for c in r.categories:
        score = "hint only" if c.score is None else f"{c.score:.2f}"
        lines.append(f"| {c.title} | {score} | {c.max} |")
    lines += ["", "## Checks", ""]
    for c in r.checks:
        lines.append(f"### [{_ICON[c.status]}] {c.name} (`{c.id}`, {c.category})")
        lines.append(c.summary)
        for e in c.evidence:
            loc = f"{e.path}:{e.line}" if e.line else e.path
            lines.append(f"- `{loc}` {e.message}")
        lines.append("")
    lines.append("> Static readiness only; a high score is not a launch guarantee.")
    return "\n".join(lines) + "\n"
