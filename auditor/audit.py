"""Scoring: category subscores, hard-fail gate, threshold exit code."""
from __future__ import annotations
import gc
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from auditor.checks import run_checks
from auditor.entrypoint import NO_PROGRAM
from auditor.files import Repo, load_repo
from auditor.migrate.adapted import own_code
from auditor.model import CATEGORIES, SCORED_MAX, AuditError, CategoryScore, Report

def _resolve_entry(root: Path, value: str | Path, flag: str,
                   allow_func: bool = False) -> tuple[Path, str | None]:
    text = str(value)
    func: str | None = None
    if allow_func and ":" in text:
        text, _colon, func = text.rpartition(":")
        if not func.isidentifier():
            raise AuditError(f"{flag} function must be a Python identifier")
    entry_path = Path(text)
    if not entry_path.is_absolute():
        entry_path = root / entry_path
    try:
        rel = entry_path.resolve().relative_to(root.resolve())
    except ValueError:
        raise AuditError(f"{flag} is outside the target repository")
    if not entry_path.is_file() or entry_path.suffix.lower() != ".py":
        raise AuditError(f"{flag} is not a Python file in the target")
    return rel, func


@contextmanager
def _collector_paused() -> Iterator[None]:
    """Syntax trees hold no reference cycles; looking for cycles while they are built takes half the time."""
    running = gc.isenabled()
    gc.disable()
    try:
        yield
    finally:
        if running:
            gc.enable()


def run_audit(path: str | Path, threshold: float = 70.0, *, archived: bool = False,
              entrypoint: str | Path | None = None,
              miner_entrypoint: str | Path | None = None,
              validator_entrypoint: str | Path | None = None) -> Report:
    root = Path(path)
    if not root.exists():
        raise AuditError(f"path does not exist: {path}")
    if not root.is_dir():
        raise AuditError(f"path is not a directory: {path}")
    if not (0 <= threshold <= 100):
        raise AuditError("threshold must be between 0 and 100")
    entry_rel: Path | None = None
    if entrypoint is not None:
        entry_path = Path(entrypoint)
        if not entry_path.is_absolute():
            entry_path = root / entry_path
        try:
            entry_rel = entry_path.resolve().relative_to(root.resolve())
        except ValueError:
            raise AuditError(f"entrypoint is outside the target repository: {entrypoint}")
        if not entry_path.is_file() or entry_path.suffix.lower() != ".py":
            raise AuditError(f"entrypoint is not a Python file in the target: {entrypoint}")
    role_entries: dict[str, tuple[Path, str | None] | tuple[None, None]] = {}
    for role, value in (("miner", miner_entrypoint), ("validator", validator_entrypoint)):
        if str(value).lower() == "none" and value is not None:
            role_entries[role] = NO_PROGRAM
        elif value is not None:
            role_entries[role] = _resolve_entry(root, value, f"--{role}-entrypoint", True)
    with _collector_paused():
        # the migration adapter's files are this tool's: they say nothing about the subnet
        own = own_code(load_repo(root), unchanged_only=True)
        repo = Repo(own.root, own.files, any_newline=True)
        checks = tuple(run_checks(repo, entry_rel, role_entries))
    categories: list[CategoryScore] = []
    total = 0.0
    for cid, title, weight, scored in CATEGORIES:
        items = [c for c in checks if c.category == cid]
        if not scored:
            hint = items[0].summary if items else None
            categories.append(CategoryScore(cid, title, None, weight, False, hint))
            continue
        if items:
            frac = sum(c.points for c in items) / len(items)
        else:
            frac = 0.0
        score = round(frac * weight, 2)
        total += score
        categories.append(CategoryScore(cid, title, score, weight, True))
    percent = round(total / SCORED_MAX * 100, 2) if SCORED_MAX else 0.0
    reasons = tuple(f"{c.name}: {c.summary}" for c in checks if c.hard_fail)
    hard = bool(reasons)
    exit_code = 2 if hard else (1 if percent < threshold else 0)
    return Report(str(root), checks, tuple(categories), round(total,2), SCORED_MAX,
                  percent, threshold, hard, reasons, exit_code, archived=archived)
