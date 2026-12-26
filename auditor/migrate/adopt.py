"""The plan of ``migrate apply --adapter``: which files take the adapter, and where its copies stand.

A copy is made only where that takes a finding off the migration. The result is scanned as a
whole before anything is written, so the plan says what a scan will find afterwards.
"""

from __future__ import annotations

import ast
import posixpath
import re
import warnings
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

from ..files import AuditError, Repo, posix
from . import adapter
from .adapted import ADAPTER, Copies, is_unchanged
from .deps import Services
from .placement import Home, Homes, Planner
from .programs import Programs
from .rewrite import FilePlan
from .scan import ScanResult, Sdk, SourceScan, scan_loaded, wallet_services
from .swap import NOTHING, Swap, swap_imports, why_not

SETUP = "it runs while the package is being installed"
ALONE = "no finding says that it breaks, and a copy of the adapter would be needed for it alone"
SHARED = (
    "it needs only bittensor-wallet, and may be loaded without bittensor by the program that {file} "
    "is for, while the adapter needs bittensor"
)
HAS_COPIES = (
    "this repository holds the adapter already ({files}); delete that first to take it from a package"
)
NAME_TAKEN = "this repository has another {name} in {folder}, which hides an installed one"
INSTALLED = Home("", "", 0, "package", "it is installed as a package")


@dataclass(frozen=True)
class Copy:
    """One of the adapter's two files, to be written."""

    path: str
    restored: bool = False  # it is there, but not as this tool writes it

    @property
    def name(self) -> str:
        return posixpath.basename(self.path)

    @property
    def text(self) -> str:
        return adapter.text(self.name)


@dataclass(frozen=True)
class Adoption:
    copies: tuple[Copy, ...]
    homes: dict[str, Home]  # each changed file -> where it takes the adapter from
    left: dict[str, str]  # file -> why it stays as it is, though the adapter has names it uses
    plans: tuple[FilePlan, ...]
    after: ScanResult  # what a scan finds once the plan is written
    repo: Repo  # the repository as it will be
    scans: dict[str, SourceScan]  # and its files, one by one


def plan_adoption(
    sdk: Sdk, repo: Repo, before: ScanResult, known: dict[str, SourceScan], *, package: bool = False
) -> Adoption:
    """The plan for ``repo``; ``before`` is its scan and ``known`` the scans of its files.

    With ``package`` a requirement brings the adapter, and no copy is made.
    """
    return _Adopter(sdk, repo, before, known, package).plan()


class _Adopter:
    def __init__(
        self, sdk: Sdk, repo: Repo, before: ScanResult, known: dict[str, SourceScan], package: bool = False
    ) -> None:
        self.sdk = sdk
        self.repo = repo
        self.before = before
        self.known = known
        self.there = Copies.of(repo, installed=package)
        self.installed = self.there.installed
        skipped = {Path(folder) for folder in before.skipped}
        files = tuple(
            rel
            for rel in repo.files
            if posix(rel) not in self.there.files and not skipped.intersection(rel.parents)
        )
        self.own = Repo(repo.root, files, repo._cache)
        self.services = Services(self.own)
        self.alone = wallet_services(self.own, self.services, before.dependencies)
        self.planner = Planner(self.own, self._taken())
        self.left: dict[str, str] = {}
        if package and self.there.files:
            raise AuditError(HAS_COPIES.format(files=" and ".join(self.there.files)))
        if package and (taken := self._taken()):
            raise AuditError(NAME_TAKEN.format(name=ADAPTER, folder=min(taken) or "."))

    def plan(self) -> Adoption:
        there = {posixpath.dirname(path) for path in self.there.files if _name(path) == adapter.CORE}
        if self.installed and not there:
            found = Homes((), dict.fromkeys(self._users(), INSTALLED), {})
        else:
            found = self.planner.plan(self._users(), sorted(there))
        self.left.update(found.declined)
        swaps = self._swap(found.imports, there)
        homes = {path: found.imports[path] for path in swaps if path in found.imports}
        folders = (
            set() if self.installed and not there else there | _folders(homes.values()) | self._missing()
        )
        scans = {**self.known, **{path: swap.after for path, swap in swaps.items() if swap.after}}
        copies = self._copies(folders, self._net(folders, homes, scans) if folders else set())
        plans = tuple(swaps[path].plan for path in sorted(swaps))
        repo = self._planned(plans, copies)
        settled = {
            path: scan
            for path, scan in scans.items()
            if path in swaps
            or not (scan.findings or scan.problems or scan.adapter is not None)
            and not _IN_STRINGS.search(self.repo.text(Path(path)) or "")
        }  # the others may find other copies than before
        after = scan_loaded(self.sdk, repo, self.before.target, settled, installed=self.installed)
        return Adoption(copies, homes, dict(sorted(self.left.items())), plans, after, repo, settled)

    def _planned(self, plans: Iterable[FilePlan], copies: Iterable[Copy]) -> Repo:
        """The repository as it will be."""
        texts = {Path(plan.path): plan.updated.decode("utf-8") for plan in plans if plan.updated is not None}
        texts.update({Path(copy.path): copy.text for copy in copies})
        files = tuple(sorted({*self.repo.files, *texts}, key=posix))
        return Repo(self.repo.root, files, {**self.repo._cache, **texts})

    # -- which files --------------------------------------------------------------

    def _users(self) -> list[str]:
        """The files that can take names from the adapter, if it can stand where they find it."""
        if not self.before.dependencies and not any(scan.imports_sdk for scan in self.known.values()):
            return []  # bittensor-wallet without bittensor: nothing moves to 11
        users, on_11 = [], self._on_11()
        for rel in self.own.py_files():
            path, text = posix(rel), self.repo.text(rel)
            if text is None or path not in self.known:
                continue
            reason = why_not(self.sdk, self.known[path], text.removeprefix("\ufeff"))
            if not reason and not self.known[path].imports_sdk:
                reason = self._without_bittensor(path)
            if not reason and rel.name == "setup.py" and _INSTALLS.search(text):
                reason = SETUP
            reason = reason or on_11.get(path, "")
            if not reason:
                users.append(path)
            elif reason != NOTHING:
                self.left[path] = reason
        return users

    def _on_11(self) -> dict[str, str]:
        """Each file of a program that is written for bittensor 11 already -> why it is taken for that."""
        programs = Programs(self.known, self.services, self.before.dependencies)
        if not programs.mixed:
            return {}
        return {
            path: why
            for files in self.planner.programs()
            if (why := programs.why_11(files))
            for path in files
        }

    def _without_bittensor(self, path: str) -> str:
        """Why a file that imports only bittensor-wallet may run where bittensor is not installed; "" if it does not."""
        files = self.services.of(path)
        if not self.alone or any(pin.path in files for pin in self.before.dependencies):
            return ""
        return NOTHING if self.alone.intersection(files) else SHARED.format(file=min(self.alone))

    def _swap(self, homes: dict[str, Home], there: set[str]) -> dict[str, Swap]:
        """The files that change: a new copy must settle something that breaks in at least one of them.

        A test that only names a path of bittensor, to replace what is there, needs no copy of its own.
        """
        alone = self.installed and not there
        folders = set() if alone else there | _folders(homes.values())
        files = {posixpath.join(folder, name) for folder in folders for name in adapter.FILES}
        copies = Copies(
            files,
            map(posix, self.repo.py_files()),
            self.there.mentions,
            own=self.there.own,
            installed=self.installed,
        )
        swaps: dict[str, Swap] = {}
        for path, home in homes.items():
            called = home.module if home.absolute else self.planner.full_name(path, folders)
            swap = self._swapped(path, home, copies, called)
            if swap.reason:
                self.left[path] = swap.reason
            else:
                swaps[path] = swap
        helped = there | _folders(
            homes[path]
            for path, swap in swaps.items()
            if any(finding.tier != "U" for finding in swap.plan.applied)
        )
        for path in [path for path in swaps if not alone and homes[path].folder not in helped]:
            self.left[path] = ALONE
            del swaps[path]
        standing = there | _folders(homes[path] for path in swaps)
        for path in self._tests(swaps):
            called = ADAPTER if alone else self.planner.full_name(path, standing)
            swap = self._swapped(path, None, copies, called) if called else None
            if swap is not None and not swap.reason:
                swaps[path] = swap
        return swaps

    def _swapped(self, path: str, home: Home | None, copies: Copies, called: str) -> Swap:
        data = (self.repo.root / path).read_bytes()
        return swap_imports(self.sdk, path, data, home, copies, self.known[path], called)

    def _tests(self, swaps: dict[str, Swap]) -> list[str]:
        """The files that name paths of bittensor in texts, where all code they load takes the adapter."""
        takes = {*swaps, *(path for path, scan in self.known.items() if scan.adapter is not None)}
        other = {path for path, scan in self.known.items() if scan.imports_sdk} - takes
        return [
            path
            for path in map(posix, self.own.py_files())
            if path not in swaps
            and path in self.known
            and path not in other
            and _IN_STRINGS.search(self.repo.text(Path(path)) or "")
            and (loaded := self.planner.reaches(path)) & takes
            and not loaded & other
        ]

    # -- which copies -------------------------------------------------------------

    def _taken(self) -> set[str]:
        """The folders where the adapter's name belongs to something else."""
        return {
            posixpath.dirname(home)
            for path in map(posix, self.own.py_files())
            for home in (path.removesuffix(".py"), path.removesuffix("/__init__.py"))
            if _name(home) == ADAPTER
        }

    def _missing(self) -> set[str]:
        """The folders where imports of the adapter that are there already look for it in vain."""
        found = {
            self.there.wanted(path, node, alias)
            for path, scan in self.known.items()
            if scan.problems
            for node, alias in self._imports(path)
        }
        return {folder for folder in found if folder is not None}

    def _net(self, folders: set[str], homes: dict[str, Home], scans: dict[str, SourceScan]) -> set[str]:
        """The folders whose copy is asked for the network classes, which are in the second file."""
        cores = Copies(
            (posixpath.join(folder, adapter.CORE) for folder in folders), map(posix, self.repo.py_files())
        )
        found = set()
        for path, scan in scans.items():
            if scan.adapter is None:
                if not scan.imports_sdk and _HANDED_ON.search(self.repo.text(Path(path)) or ""):
                    return folders  # the SDK comes from another file, and that may take it from any copy
            elif not adapter.net_names().isdisjoint(scan.adapter):
                if path in homes:
                    found.update(homes[path].folders)
                    continue
                for node, alias in self._imports(path):
                    load = cores.load(path, node, alias)
                    found.update(map(posixpath.dirname, load.copies if load is not None else ()))
        return found

    def _imports(self, path: str) -> Iterator[tuple[ast.Import | ast.ImportFrom, ast.alias]]:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            tree = ast.parse((self.repo.text(Path(path)) or "").removeprefix("\ufeff"))
        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                yield from ((node, alias) for alias in node.names)

    def _copies(self, folders: set[str], net: set[str]) -> tuple[Copy, ...]:
        wanted = {posixpath.join(folder, adapter.CORE) for folder in folders}
        wanted |= {posixpath.join(folder, adapter.NET) for folder in net}
        wanted |= {path for path in self.there.files if _name(path) in adapter.FILES}
        return tuple(
            Copy(path, restored=path in self.there.files)
            for path in sorted(wanted)
            if path not in self.there.files or not is_unchanged(self.repo, path)
        )


def _folders(homes: Iterable[Home]) -> set[str]:
    return {folder for home in homes for folder in home.folders}


def _name(path: str) -> str:
    return posixpath.basename(path)


_IN_STRINGS = re.compile(
    r"""["']bittensor(?:_wallet)?["'.]|\bbittensor="""
)  # patch("bittensor.Subtensor", fake)
_INSTALLS = re.compile(r"\b(?:setuptools|distutils|skbuild)\b")
_HANDED_ON = re.compile(
    rf"\b(?:bt|bittensor)\s*\.\s*(?:{'|'.join(sorted({*adapter.net_names(), 'axon', 'dendrite', 'synapse'}))})\b"
)
