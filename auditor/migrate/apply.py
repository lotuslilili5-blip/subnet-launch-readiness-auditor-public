"""``migrate apply``: rewrite a repository's tier-A findings, file by file.

The default is a dry run: every rewrite is planned and shown as a diff, and no
file changes. With ``write`` the planned files are written, but only into a git
work tree with nothing uncommitted under the target and only to files git
tracks, unless ``force``: the rewrite can then be reviewed with ``git diff`` and
undone with ``git checkout``. Each file's rewrite is proven before it is kept
(``rewrite.plan_file``). The bittensor pin changes last, once nothing else is
left to migrate; lock files are regenerated after it (``B-DEP-LOCK``).

With ``scaffold`` the bittensor 10 Synapse protocol also gets its 11.1.0
replacement as new files beside each protocol module (``scaffold.plan_scaffold``).
They are created only where no file exists yet, never overwritten, and together
with the rewrites: all or nothing.
"""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import tempfile
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from auditor.files import load_repo
from auditor.model import AuditError

from .edits import Source, new_file_diff, unified_diff
from .logsetup import find_logging_setup
from .rewrite import CODE_RULES, PIN_LAST, FilePlan, plan_file, plan_pins
from .rules import RULES
from .scaffold import GeneratedFile, ScaffoldResult, plan_scaffold
from .scan import Finding, ScanResult, load_sdk, scan_repo

_LOG_CALLS = frozenset({"A-LOG-CALL", "A-LOG-LEVEL"})
_AFTER_PIN = frozenset({"A-DEP-PIN", "B-DEP-LOCK"})  # these never hold the pin back
_FORCE = "pass --force to write anyway"


@dataclass(frozen=True)
class ApplyResult:
    target: str
    written: bool
    before: ScanResult
    plans: tuple[FilePlan, ...]
    remaining: tuple[Finding, ...]
    follow_up: tuple[Finding, ...]
    scaffold: ScaffoldResult | None = None

    @property
    def exit_code(self) -> int:
        tasks = self.scaffold is not None and bool(self.scaffold.tasks or self.scaffold.withheld)
        return 1 if self.remaining or self.follow_up or tasks else 0

    @property
    def applied(self) -> tuple[Finding, ...]:
        return tuple(finding for plan in self.plans for finding in plan.applied)

    @property
    def changed(self) -> tuple[FilePlan, ...]:
        return tuple(plan for plan in self.plans if plan.updated is not None)

    def diff(self) -> str:
        """The exact unified diff of every changed file in path order, then each new scaffold file."""
        rewrites = "".join(
            unified_diff(plan.path, Source.from_bytes(plan.original).text, Source.from_bytes(plan.updated).text)
            for plan in self.changed
            if plan.updated is not None
        )
        new = self.scaffold.files if self.scaffold is not None else ()
        return rewrites + "".join(new_file_diff(generated.path, generated.text) for generated in new)


def apply_repo(path: Path, *, write: bool = False, force: bool = False, scaffold: bool = False) -> ApplyResult:
    """Plan the tier-A rewrites of ``path`` (and with ``scaffold`` its Synapse scaffold); ``write`` writes them."""
    if write and not force:
        _require_clean(path)
    sdk = load_sdk()
    before = scan_repo(path, v10=sdk.v10, v11=sdk.v11)
    code_paths = sorted({finding.path for finding in before.findings if finding.rule in CODE_RULES})
    plans = [plan_file(sdk, rel, (path / rel).read_bytes()) for rel in code_paths]
    done = {_key(finding) for plan in plans for finding in plan.applied}
    left = [finding for finding in before.findings if _key(finding) not in done]
    pins: dict[str, list[Finding]] = defaultdict(list)
    for finding in left:
        if finding.rule == "A-DEP-PIN":
            pins[finding.path].append(finding)
    holding = [finding for finding in left if finding.rule not in _AFTER_PIN]
    for rel, found in sorted(pins.items()):
        data = (path / rel).read_bytes()
        if holding:
            reason = PIN_LAST.format(count=len(holding))
            plans.append(FilePlan(rel, data, None, (), (), (), tuple((finding, reason) for finding in found)))
        else:
            plans.append(plan_pins(rel, data, found))
    plans.sort(key=lambda plan: plan.path)
    done = {_key(finding) for plan in plans for finding in plan.applied}
    remaining = tuple(finding for finding in before.findings if _key(finding) not in done)
    follow_up = _follow_up(path, plans)
    changed = [plan for plan in plans if plan.updated is not None]
    planned = plan_scaffold(path, sdk) if scaffold else None
    new = list(planned.files) if planned is not None else []
    if write and (changed or new):
        if not force and changed:
            _require_tracked(path, [plan.path for plan in changed])
        _write(path, changed, new)
    written = write and bool(changed or new)
    return ApplyResult(str(path), written, before, tuple(plans), remaining, follow_up, planned)


def _key(finding: Finding) -> tuple[str, str, int, int]:
    return finding.rule, finding.path, finding.line, finding.col


def _follow_up(root: Path, plans: list[FilePlan]) -> tuple[Finding, ...]:
    """A B-LOG-SETUP finding when log calls were rewritten and nothing configures logging."""
    if not any(finding.rule in _LOG_CALLS for plan in plans for finding in plan.applied):
        return ()
    setup = find_logging_setup(load_repo(root))
    if setup.found:
        return ()
    if setup.searched == "entrypoints":
        where, line = setup.entries[0], 1
        scope = f"{', '.join(setup.entries)} or the local modules they import"
    else:
        where, line = ".", 0
        scope = "any Python file (no miner or validator entrypoint was found)"
    rule = RULES["B-LOG-SETUP"]
    message = (
        f"No standard library logging setup was found in {scope}; the rewritten log calls "
        "show nothing below WARNING until the program configures logging."
    )
    return (
        Finding(
            rule=rule.id, tier=rule.tier, path=where, line=line, col=0, end_line=line, end_col=0, code="",
            message=message, suggestion=rule.suggestion, confidence="certain", in_tests=False,
        ),
    )


# --------------------------------------------------------------------------
# writing
# --------------------------------------------------------------------------


def _write(root: Path, plans: list[FilePlan], new: list[GeneratedFile] = ()) -> None:
    """Write every planned file and create every new one, or none if one changed since it was planned."""
    for plan in plans:
        if (root / plan.path).read_bytes() != plan.original:
            raise AuditError(f"{plan.path} changed while the rewrite was planned; nothing was written")
    for generated in new:
        target = root / generated.path
        if target.exists() or target.is_symlink():
            raise AuditError(f"{generated.path} appeared while the scaffold was planned; nothing was written")
    for plan in plans:
        if plan.updated is not None:
            _replace(root / plan.path, plan.updated)
    for generated in new:
        with open(root / generated.path, "x", encoding="utf-8", newline="") as stream:  # never overwrites
            stream.write(generated.text)


def _replace(path: Path, data: bytes) -> None:
    """Write beside ``path`` under a fresh name, then rename over it (no half-written file)."""
    mode = stat.S_IMODE(path.stat().st_mode)
    handle, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".slra-migrate")
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(data)
        os.chmod(name, mode)
        os.replace(name, path)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    git = shutil.which("git")
    if git is None:
        raise AuditError(f"--write checks the target with git, which is not installed; {_FORCE}")
    env = {**os.environ, "LC_ALL": "C", "LANGUAGE": "", "GIT_TERMINAL_PROMPT": "0"}
    try:
        return subprocess.run(
            [git, "-c", "core.fsmonitor=false", "--no-optional-locks", "-C", str(root), *args],
            capture_output=True, env=env, timeout=120,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise AuditError(f"cannot read the git status of the target; {_FORCE}") from exc


def _require_clean(root: Path) -> None:
    """Refuse a target outside git, or one with uncommitted or untracked changes under it."""
    done = _git(root, "status", "--porcelain", "--", ".")
    if done.returncode != 0:
        if b"not a git repository" in done.stderr:
            raise AuditError(
                "the target is not a git work tree, so the rewrite could not be reviewed or undone "
                f"with git; commit it to git first, or {_FORCE}"
            )
        raise AuditError(f"cannot read the git status of the target; {_FORCE}")
    if done.stdout.strip():
        raise AuditError(
            "the target has uncommitted or untracked changes; commit or stash them first so the "
            f"rewrite can be reviewed and undone on its own, or {_FORCE}"
        )


def _tracked(root: Path) -> set[str]:
    """The files under ``root`` that git tracks, relative to it."""
    done = _git(root, "ls-files", "-z", "--", ".")
    if done.returncode != 0:
        raise AuditError(f"cannot read the git status of the target; {_FORCE}")
    return {os.fsdecode(name) for name in done.stdout.split(b"\0") if name}


def _require_tracked(root: Path, paths: list[str]) -> None:
    """Refuse to write a file git does not track (an ignored file could not be restored)."""
    tracked = _tracked(root)
    missing = [path for path in paths if path not in tracked]
    if missing:
        raise AuditError(
            f"{missing[0]} is not tracked by git, so its rewrite could not be undone with git; "
            f"add it to git first, or {_FORCE}"
        )
