"""Report data structures and score weights."""

from __future__ import annotations

from dataclasses import dataclass, field


PASS = "pass"
WARN = "warn"
FAIL = "fail"

# The score that passes when nobody names another.
PASS_MARK = 80.0

# Per-check credit. Activity is reported but not added to the score.
POINTS = {PASS: 1.0, WARN: 0.5, FAIL: 0.0}

# Category id, title, max points, whether the category affects the score.
CATEGORIES: tuple[tuple[str, str, int, bool], ...] = (
    ("docs", "Docs", 25, True),
    ("structure", "Structure", 25, True),
    ("tests_ci", "Tests/CI", 20, True),
    ("security", "Security", 20, True),
    ("activity", "Activity", 10, False),
)

SCORED_MAX = float(sum(weight for _, _, weight, scored in CATEGORIES if scored))


class AuditError(Exception):
    """The target path cannot be audited."""


@dataclass(frozen=True)
class Evidence:
    path: str
    line: int
    message: str


@dataclass(frozen=True)
class Check:
    id: str
    name: str
    category: str
    status: str
    points: float
    scored: bool
    hard_fail: bool
    summary: str
    evidence: tuple[Evidence, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class CategoryScore:
    id: str
    title: str
    score: float | None
    max: int
    scored: bool
    hint: str | None = None


@dataclass(frozen=True)
class Report:
    target: str
    checks: tuple[Check, ...]
    categories: tuple[CategoryScore, ...]
    points: float
    points_max: float
    percent: float
    threshold: float
    hard_fail: bool
    hard_fail_reasons: tuple[str, ...]
    exit_code: int
    # Caller-supplied repository metadata (CLI --archived). An offline audit
    # cannot detect archive status itself; this only drives the maintenance
    # risk banner/field and never changes the score.
    archived: bool = False

    def check(self, check_id: str) -> Check:
        for item in self.checks:
            if item.id == check_id:
                return item
        raise KeyError(check_id)

    @property
    def counts(self) -> dict[str, int]:
        counts = {PASS: 0, WARN: 0, FAIL: 0}
        for item in self.checks:
            counts[item.status] = counts.get(item.status, 0) + 1
        return counts


def make_check(
    check_id: str,
    name: str,
    category: str,
    status: str,
    summary: str,
    evidence: list[Evidence] | tuple[Evidence, ...] | None = None,
    *,
    scored: bool = True,
    hard_fail: bool = False,
) -> Check:
    if status not in POINTS:
        raise ValueError(f"unknown status {status!r}")
    items = tuple(evidence or ())
    return Check(
        id=check_id,
        name=name,
        category=category,
        status=status,
        points=POINTS[status],
        scored=scored,
        hard_fail=hard_fail,
        summary=summary,
        evidence=items,
    )


def evidence(path: str, line: int, message: str) -> Evidence:
    return Evidence(path=path, line=max(0, int(line)), message=message)


def miss(check_id: str, name: str, category: str, summary: str) -> Check:
    """Nothing was found: a fail about the whole repository."""
    return make_check(check_id, name, category, FAIL, summary, [evidence(".", 0, summary)])
