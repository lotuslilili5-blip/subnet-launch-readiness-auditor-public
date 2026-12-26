"""``migrate apply``: rewrite a repository's tier-A findings, file by file.

The default is a dry run: every rewrite is planned and shown as a diff, and no
file changes. With ``write`` the planned files are written, but only into a git
work tree with nothing uncommitted under the target and only to files git
tracks, unless ``force``: the rewrite can then be reviewed with ``git diff`` and
undone with ``git checkout``. Each file's rewrite is proven before it is kept
(``rewrite.plan_file``). The bittensor pin changes last, once nothing else is
left to migrate; lock files are regenerated after it (``B-DEP-LOCK``).

With ``scaffold`` the bittensor 10 Synapse protocol also gets its 11.3
replacement as new files beside each protocol module (``scaffold.plan_scaffold``).
They are created only where no file exists yet, never overwritten, and together
with the rewrites: all or nothing.

With ``adapter`` the code stays as it is and only its imports change (and the paths
that tests patch): they take bittensor 10's names from ``bittensor_v10.py``, which is
added where they find it (``adopt.plan_adoption``).

Moving the pin takes away packages that only bittensor 10 brought along, so the
ones that the code imports are declared beside it (``requires``).
"""

from __future__ import annotations

import dataclasses
import os
import stat
import subprocess
import tempfile
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from auditor import gitread
from auditor.files import Repo, load_repo
from auditor.model import AuditError, Evidence

from .adapted import ADAPTER, Copies, own_code
from .adopt import Adoption, Copy, plan_adoption
from .deps import DependencyPin
from .edits import Source, new_file_diff, unified_diff
from .logsetup import find_logging_setup
from .requires import HATCH, ByHand, add_requirements, direct_reference_refused, needs
from .rewrite import CODE_RULES, PIN_LAST, FilePlan, plan_file, plan_pins
from .rules import RULES
from .scaffold import GeneratedFile, ScaffoldResult, plan_scaffold
from .scan import Finding, ScanResult, Sdk, SourceScan, load_sdk, scan_loaded

KEPT = "--keep-pins leaves the versions as they are"
TOGETHER = (
    "--adapter keeps bittensor 10's network protocol as it is and --scaffold replaces it; pass one of them"
)
ONLY_ADAPTER = "--package says where --adapter takes its names from; pass both"
NEEDS_11 = "--package installs with bittensor 11.3 only, and --keep-pins keeps the version you have; pass one of them"

_LOG_CALLS = frozenset({"A-LOG-CALL", "A-LOG-LEVEL"})
# These never hold the pin back.
_AFTER_PIN = frozenset({"A-DEP-PIN", "B-DEP-LOCK", "B-DEP-SUPERSEDED", "B-DEP-INSTALL", "B-DEP-IMAGE"})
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
    adapter: Adoption | None = None
    by_hand: tuple[ByHand, ...] = ()  # requirements to add, in files that are changed by hand

    @property
    def problems(self) -> tuple[Evidence, ...]:
        """Why the adapter does not work as it is, after the change."""
        use = (self.before if self.adapter is None else self.adapter.after).adapter
        return () if use is None else use.problems

    @property
    def exit_code(self) -> int:
        tasks = self.scaffold is not None and bool(self.scaffold.tasks or self.scaffold.withheld)
        return 1 if self.remaining or self.follow_up or self.problems or tasks else 0

    @property
    def applied(self) -> tuple[Finding, ...]:
        return tuple(finding for plan in self.plans for finding in plan.applied)

    @property
    def changed(self) -> tuple[FilePlan, ...]:
        return tuple(plan for plan in self.plans if plan.updated is not None)

    def patches(self) -> dict[str, str]:
        """The exact unified diff of every changed file in path order, then of each new file."""
        changed = {
            plan.path: unified_diff(
                plan.path, Source.from_bytes(plan.original).text, Source.from_bytes(plan.updated).text
            )
            for plan in self.changed
            if plan.updated is not None
        }
        new = [*(self.scaffold.files if self.scaffold is not None else ())]
        new += [copy for copy in self.adapter.copies if not copy.restored] if self.adapter else []
        return changed | {one.path: new_file_diff(one.path, one.text) for one in new}

    def diff(self, *, copies: bool = True) -> str:
        """All patches as one; without ``copies`` the adapter's own files are left out."""
        own = {copy.path for copy in self.adapter.copies} if self.adapter is not None else set()
        return "".join(text for path, text in self.patches().items() if copies or path not in own)


def apply_repo(
    path: Path, *, write: bool = False, force: bool = False, scaffold: bool = False, adapter: bool = False,
    package: bool = False, keep_pins: bool = False, pins_now: bool = False,
) -> ApplyResult:
    """Plan the tier-A rewrites of ``path``, or with ``adapter`` the change of its imports; ``write`` writes them.

    With ``package`` a requirement brings the adapter, and no copy of it is made.
    With ``scaffold`` the Synapse protocol gets its replacement too. With ``keep_pins`` no
    dependency file changes; with ``pins_now`` they change although places are left (for a rehearsal).
    """
    if adapter and scaffold:
        raise AuditError(TOGETHER)
    if package and not adapter:
        raise AuditError(ONLY_ADAPTER)
    if package and keep_pins:
        raise AuditError(NEEDS_11)
    if write and not force:
        _require_clean(path)
    sdk, repo, scans = load_sdk(), load_repo(path), dict[str, SourceScan]()
    before = scan_loaded(sdk, repo, str(path), scans)
    if adapter:
        adoption = plan_adoption(sdk, repo, before, scans, package=package)
        plans = [*adoption.plans, *(_restore(path, copy) for copy in adoption.copies if copy.restored)]
        left, use = list(adoption.after.findings), adoption.after.adapter
        repo, scans, follow_up = adoption.repo, adoption.scans, ()
    else:
        adoption, use = None, before.adapter
        plans = _plan_rewrites(sdk, repo, before)
        done = {_key(finding) for plan in plans for finding in plan.applied}
        left = [finding for finding in before.findings if _key(finding) not in done]
        follow_up = _follow_up(own_code(repo), plans)
    waiting = sum(finding.rule not in _AFTER_PIN for finding in left) + (len(use.problems) if use else 0)
    held = KEPT if keep_pins else PIN_LAST.format(count=waiting) if waiting and not pins_now else ""
    dependencies, by_hand = _plan_dependencies(repo, scans, before.dependencies, left, held)
    done = {_key(finding) for plan in dependencies for finding in plan.applied}
    remaining = tuple(finding for finding in left if _key(finding) not in done)
    plans = sorted([*plans, *dependencies], key=lambda plan: plan.path)
    changed = [plan for plan in plans if plan.updated is not None]
    planned = plan_scaffold(path, sdk) if scaffold else None
    new: list[GeneratedFile | Copy] = [*(planned.files if planned is not None else ())]
    new += [copy for copy in adoption.copies if not copy.restored] if adoption is not None else []
    if write and (changed or new):
        if not force:
            _require_tracked(path, [plan.path for plan in changed])
            _require_seen(path, [one.path for one in new])
        _write(path, changed, new)
    written = write and bool(changed or new)
    return ApplyResult(
        str(path), written, before, tuple(plans), remaining, follow_up, planned, adoption, tuple(by_hand)
    )


def _key(finding: Finding) -> tuple[str, str, int, int]:
    return finding.rule, finding.path, finding.line, finding.col


def _plan_rewrites(sdk: Sdk, repo: Repo, before: ScanResult) -> list[FilePlan]:
    copies = Copies.of(repo)
    paths = sorted({finding.path for finding in before.findings if finding.rule in CODE_RULES})
    return [plan_file(sdk, rel, (repo.root / rel).read_bytes(), copies) for rel in paths]


def _restore(root: Path, copy: Copy) -> FilePlan:
    """Put back a copy of the adapter that somebody changed."""
    data = (root / copy.path).read_bytes()
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        raise AuditError(f"{copy.path} is damaged: it is not text any more; delete it and run this again") from None
    return FilePlan(copy.path, data, copy.text.encode("utf-8"), (), (), (), ())


def _plan_dependencies(
    repo: Repo, scans: Mapping[str, SourceScan], pins: tuple[DependencyPin, ...], left: list[Finding], held: str
) -> tuple[list[FilePlan], list[ByHand]]:
    """The dependency files: bittensor's version, and the packages that come no longer with it.

    ``held`` says why the versions stay; then nothing is declared either, except where
    11.3 can be installed already.
    """
    excluding: dict[str, list[Finding]] = defaultdict(list)
    for finding in left:
        if finding.rule == "A-DEP-PIN":
            excluding[finding.path].append(finding)
    plans, by_hand = [], []
    for rel in sorted({pin.path for pin in pins}):
        found, data = excluding.get(rel, []), (repo.root / rel).read_bytes()
        plan = plan_pins(rel, data, [] if held else found)
        if held:
            plan = dataclasses.replace(plan, declined=tuple((finding, held) for finding in found))
        if held != KEPT and not (held and found):
            wanted = needs(repo, scans, rel)
            added = plan.declined[0][1] if plan.declined else add_requirements(rel, plan.updated or data, wanted)
            if wanted and isinstance(added, str):
                by_hand.append(ByHand(rel, tuple(wanted), added))
            elif wanted and direct_reference_refused(rel, data, wanted):
                by_hand.append(ByHand(rel, tuple(wanted), HATCH))
            elif wanted:
                plan = dataclasses.replace(plan, updated=added[0], changes=plan.changes + added[1])
        elif own := [need for need in needs(repo, scans, rel) if need.module == ADAPTER]:
            by_hand.append(ByHand(rel, tuple(own), held))
        if plan.updated is not None or plan.declined:
            plans.append(plan)
    return plans, by_hand


def _follow_up(repo: Repo, plans: list[FilePlan]) -> tuple[Finding, ...]:
    """A B-LOG-SETUP finding when log calls were rewritten and nothing configures logging."""
    if not any(finding.rule in _LOG_CALLS for plan in plans for finding in plan.applied):
        return ()
    setup = find_logging_setup(repo)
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


def _write(root: Path, plans: list[FilePlan], new: list[GeneratedFile | Copy] = ()) -> None:
    """Create every new file and write every planned one, or none if one changed since it was planned.

    The new files come first, as nothing uses them until the others change: when one cannot be
    written, all of them go again, and the repository is as it was.
    """
    for plan in plans:
        if (root / plan.path).read_bytes() != plan.original:
            raise AuditError(f"{plan.path} changed while the rewrite was planned; nothing was written")
    for generated in new:
        target = root / generated.path
        if target.exists() or target.is_symlink():
            raise AuditError(f"{generated.path} appeared while the change was planned; nothing was written")
    made: list[Path] = []
    try:
        for generated in new:
            target = root / generated.path
            target.parent.mkdir(parents=True, exist_ok=True)
            with open(target, "x", encoding="utf-8", newline="") as stream:  # never overwrites
                made.append(target)
                stream.write(generated.text)
    except BaseException:
        for target in made:
            target.unlink(missing_ok=True)
        raise
    for plan in plans:
        if plan.updated is not None:
            _replace(root / plan.path, plan.updated)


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
    try:
        done = gitread.run(root, *args, timeout=120)
    except (OSError, subprocess.SubprocessError) as exc:
        raise AuditError(f"cannot read the git status of the target; {_FORCE}") from exc
    if done is None:
        raise AuditError(f"--write checks the target with git, which is not installed; {_FORCE}")
    return done


def _require_clean(root: Path) -> None:
    """Refuse a target outside git, or one with uncommitted or untracked changes under it."""
    try:
        programs = gitread.filters(root, timeout=120)
    except (OSError, subprocess.SubprocessError) as exc:
        raise AuditError(f"cannot read the git settings of the target; {_FORCE}") from exc
    if programs:
        raise AuditError(
            f"the target's own git settings name a program that git status would start ({', '.join(programs)}); "
            f"if you trust it, commit your work and {_FORCE}"
        )
    done = _git(root, "status", "--porcelain", "--ignore-submodules=dirty", "--", ".")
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


def _require_seen(root: Path, paths: list[str]) -> None:
    """Refuse to create a file that git ignores: it would be missing wherever else the code runs."""
    done = _git(root, "check-ignore", "--", *paths) if paths else None
    if done is not None and done.returncode == 0:
        path = os.fsdecode(done.stdout.splitlines()[0])
        raise AuditError(
            f"{path} is ignored by git, so it would not be committed with the code that needs it; "
            f"change .gitignore first, or {_FORCE}"
        )


def _require_tracked(root: Path, paths: list[str]) -> None:
    """Refuse to write a file git does not track (an ignored file could not be restored)."""
    if not paths:
        return
    tracked = _tracked(root)
    missing = [path for path in paths if path not in tracked]
    if missing:
        raise AuditError(
            f"{missing[0]} is not tracked by git, so its rewrite could not be undone with git; "
            f"add it to git first, or {_FORCE}"
        )
