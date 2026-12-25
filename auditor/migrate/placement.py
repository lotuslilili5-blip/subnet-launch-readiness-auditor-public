"""Where a new module can go so that a repository's files can import it.

``migrate apply --adapter`` puts one file into the repository and lets other files import it.
A wrong guess about ``sys.path`` would stop a program that runs today, so every place needs
evidence. All files of one program share ``sys.path``; that gives, from the strongest on:

- what the file imports itself, or what the files that it always loads import: where those
  are found, the new module is found too;
- what every file that imports it can import, and how a text of the repository starts it;
- its own imports that may fail or run later;
- the imports of the files beside it;
- nothing, for a script: Python looks in a script's own folder first.

A file that none of these settles is declined, with the reason. Nothing here runs or writes.
"""

from __future__ import annotations

import ast
import posixpath
import re
import sys
import warnings
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import NamedTuple

from ..files import Repo, posix
from .adapted import ADAPTER
from .deps import find_pins
from .notes import type_checking
from .scan import _in_tests

_SDK = frozenset({"bittensor", "bittensor_wallet", ADAPTER})
_SOURCES = frozenset({"src", "python", "lib"})  # folders that installers and scripts put on sys.path
_PROJECTS = frozenset({"pyproject.toml", "setup.py", "setup.cfg"})
_DOTTED = r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*"
_STARTED = re.compile(
    rf"""(?:\s|["'])-m["',\s]+({_DOTTED})"""  # python -m neurons.miner
    rf"""|(?:["'=]|corn\s(?:[^\n]*?\s)?)\s*({_DOTTED}):[A-Za-z_]\w*"""  # miner = "neurons.miner:main", uvicorn app:app
)
_RUN = re.compile(
    r"""(?:python[\d.]*|pm2\s+start|uv\s+run|script["']?\s*:)[^|&;\n]*?["'\s]((?:[\w.-]+/)*[\w-]+\.py)\b"""
)
_WORDS = re.compile(r"\w+")
_MOVING = re.compile(r"\bsys\s*\.\s*path\b|\baddsitedir\b")
_IMPORTS = re.compile(r"\b(?:import|from)\b(?:\\\r?\n|[^\n(])*(?:\([^)]*\))?")  # and more: only a first sieve


@dataclass(frozen=True)
class Home:
    """A place for the module, and how one file imports it from there."""

    folder: str  # "template"; "" is the repository's root
    package: str  # "template", or "." and ".." for a relative import, or "" when the folder is on sys.path
    after: int  # the line that the import must follow, as sys.path is right only then; 0 if it can stay
    evidence: str  # "own", "importer", "folder" or "script"
    because: str
    also: tuple[str, ...] = ()  # more folders that need it, as the file may be started in another way

    @property
    def folders(self) -> tuple[str, ...]:
        """Where the module has to be for this import."""
        return self.folder, *self.also

    @property
    def absolute(self) -> bool:
        return not self.package.startswith(".")

    @property
    def module(self) -> str:
        """What stands after ``from`` when names are taken from the module."""
        return self.package + ADAPTER if self.package.strip(".") == "" else f"{self.package}.{ADAPTER}"

    def whole(self, name: str) -> str:
        """The statement that binds the module itself to ``name``."""
        alias = "" if name == ADAPTER else f" as {name}"
        return f"from {self.package} import {ADAPTER}{alias}" if self.package else f"import {ADAPTER}{alias}"


@dataclass(frozen=True)
class Homes:
    copies: tuple[str, ...]  # the folders that need the module
    imports: dict[str, Home]  # file -> where it takes it from
    declined: dict[str, str]  # file -> why there is no such place


# (folder, package), as in Home
_Key = tuple[str, str]


class _Why(NamedTuple):
    after: int
    evidence: str
    because: str
    also: tuple[str, ...] = ()


_Choice = dict[_Key, _Why]


@dataclass(frozen=True)
class _Import:
    """An import of the repository's own code."""

    name: str  # as it is written
    files: tuple[str, ...]  # what it runs, packages first
    homes: tuple[_Key, ...]  # what it shows to be importable, for an absolute import
    root: str | None  # the folder on sys.path, for an absolute import
    anchor: str | None  # the package folder it starts from, for a relative one
    line: int = 0
    end: int = 0
    strong: bool = False  # it runs whenever the file does


@dataclass
class _File:
    path: str
    imports: list[_Import] = field(default_factory=list)
    changes: list[int] = field(default_factory=list)  # the last lines of statements that change sys.path
    unclear: list[str] = field(default_factory=list)  # imports that can mean more than one folder
    started: bool = False  # has an `if __name__ == "__main__"` block

    @property
    def folder(self) -> str:
        return posixpath.dirname(self.path)

    @property
    def in_package(self) -> bool:
        """Whether it can only be loaded as part of a package."""
        return any(one.anchor is not None and one.strong for one in self.imports)


@dataclass(frozen=True)
class _Way:
    """One way in which a file is loaded."""

    because: str
    homes: _Choice  # what it shows by itself
    test: bool = False  # only a test does so
    importer: str | None = None
    one: _Import | None = None


class Planner:
    """Reads which file of a repository imports which. ``taken`` are the folders where another module
    has the new one's name."""

    def __init__(self, repo: Repo, taken: Iterable[str] = ()) -> None:
        self.repo = repo
        self.taken = frozenset(taken)
        self.known = {posix(rel) for rel in repo.py_files()}
        self.folders = {parent for path in self.known for parent in _parents(posixpath.dirname(path))}
        projects = {posixpath.dirname(posix(rel)) for rel in repo.files if rel.name.lower() in _PROJECTS}
        self.roots = sorted(
            {folder for folder in self.folders if posixpath.basename(folder) in _SOURCES} | projects | {""}
        )
        self.names = {_module_name(path) for path in self.known}
        self.tops: dict[str, set[str]] = defaultdict(
            set
        )  # module or folder name -> the folders that hold one
        for path in self.known:
            self.tops[_module_name(path)].add(posixpath.dirname(path))
        for folder in self.folders:
            self.tops[posixpath.basename(folder)].add(posixpath.dirname(folder))
        self.third_party: dict[str, bool] = {}
        self.read: dict[str, _File | None] = {}
        self.loaded: dict[str, tuple[str, ...]] = {}
        self.moving: dict[str, bool] = {}
        self.shown: dict[str, dict[_Key, str]] = {}
        self.proven: dict[str, _Choice] = {}
        self.ways: dict[str, list[_Way]] = {}
        self.aside: dict[str, list[_Way]] = {}  # how tests load what other files load as well
        self.beside: dict[str, list[str]] = defaultdict(list)  # folder -> its files
        self.mentions: dict[str, list[str]] = defaultdict(
            list
        )  # module name -> the files whose imports have it
        for path in sorted(self.known):
            self.beside[posixpath.dirname(path)].append(path)
            words = {
                word
                for text in _IMPORTS.findall(repo.text(Path(path)) or "")
                for word in _WORDS.findall(text)
            }
            for word in words & self.names:
                self.mentions[word].append(path)

    # -- reading --------------------------------------------------------------

    def _file(self, path: str) -> _File | None:
        """A file's imports, or None when it does not parse."""
        if path not in self.read:
            text = self.repo.text(Path(path))
            tree = _parse(text)
            self.read[path] = None if tree is None else self._read(path, tree, text or "")
        return self.read[path]

    def _read(self, path: str, tree: ast.Module, text: str) -> _File:
        found = _File(path)
        moving = _MOVING.search(text) is not None
        if moving:
            helpers = {
                node.name
                for node in tree.body
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and _changes_path(node)
            }
            found.changes = [
                node.end_lineno or node.lineno for node in tree.body if _changes_at_import(node, helpers)
            ]
        found.started = any(
            isinstance(node, ast.If) and "__name__" in ast.dump(node.test) for node in tree.body
        )
        for node, strong in _imports(tree, moving):
            level = node.level if isinstance(node, ast.ImportFrom) else 0
            if isinstance(node, ast.Import):
                wanted = [(alias.name.split("."), ()) for alias in node.names]
            else:
                wanted = [
                    (node.module.split(".") if node.module else [], tuple(alias.name for alias in node.names))
                ]
            for parts, names in wanted:
                one = (
                    self._relative(path, parts, names, level)
                    if level
                    else self._absolute(found, parts, names)
                )
                if one is not None:
                    end = node.end_lineno or node.lineno
                    found.imports.append(replace(one, line=node.lineno, end=end, strong=strong))
        for node in ast.walk(tree) if "import_module" in text else ():
            if isinstance(node, ast.Call) and len(node.args) == 1 and isinstance(node.args[0], ast.Constant):
                func, name = node.func, node.args[0].value
                if "import_module" in (getattr(func, "attr", ""), getattr(func, "id", "")):
                    good = isinstance(name, str) and all(map(str.isidentifier, name.split(".")))
                    if good and (one := self._absolute(found, name.split("."), ())) is not None:
                        found.imports.append(
                            replace(one, line=node.lineno, end=node.end_lineno or node.lineno)
                        )
        return found

    def _relative(self, path: str, parts: list[str], names: tuple[str, ...], level: int) -> _Import | None:
        up = _parents(posixpath.dirname(path))
        if level > len(up):
            return None
        anchor = up[level - 1]
        return _Import("." * level + ".".join(parts), self._match(anchor, parts, names), (), None, anchor)

    def _absolute(self, file: _File, parts: list[str], names: tuple[str, ...]) -> _Import | None:
        places = self.tops.get(parts[0], ())
        if parts[0] in _SDK or not places:
            return None

        def look(roots: list[str]) -> dict[str, tuple[str, ...]]:
            return {
                root: files for root in roots if root in places and (files := self._match(root, parts, names))
            }

        fits = look(_parents(file.folder))
        if not fits:  # a folder of the same service before one of another
            aside = look(self.roots)
            near = max((_shared_depth(root, file.folder) for root in aside), default=0)
            fits = {root: files for root, files in aside.items() if _shared_depth(root, file.folder) == near}
        if len(parts) == 1 and not self._is_ours(parts[0], names, fits):
            return None
        if (
            len(fits) > 1 and names
        ):  # a package of that name that does not have what is imported is none of them
            having = {root: files for root, files in fits.items() if self._has(root, parts, names)}
            fits = having or fits
        if len(fits) != 1:
            if fits:
                file.unclear.append(".".join(parts))
            return None
        root, files = next(iter(fits.items()))
        homes = []
        for size in range(1, len(parts) + 1):
            folder = posixpath.join(root, *parts[:size])
            if folder in self.folders and f"{folder}.py" not in files:
                homes.append((folder, ".".join(parts[:size])))
        return _Import(".".join(parts), files, tuple(homes) or ((root, ""),), root, None)

    def _match(self, root: str, parts: list[str], names: tuple[str, ...]) -> tuple[str, ...]:
        """The files that an import of ``parts`` runs when ``root`` is on sys.path; () when it is not there."""
        base, files, regular = root, [], not parts
        for index, part in enumerate(parts):
            base = posixpath.join(base, part)
            regular = f"{base}/__init__.py" in self.known
            if regular:
                files.append(f"{base}/__init__.py")
            elif index == len(parts) - 1 and f"{base}.py" in self.known:
                return (*files, f"{base}.py")
            elif base not in self.folders:
                return ()
        inside = [
            path
            for name in names
            for path in (posixpath.join(base, f"{name}.py"), posixpath.join(base, name, "__init__.py"))
            if path in self.known
        ]
        return (*files, *inside) if regular or inside else ()

    def _has(self, root: str, parts: list[str], names: tuple[str, ...]) -> bool:
        """Whether ``from parts import names`` can find the names when ``root`` is on sys.path."""
        base = posixpath.join(root, *parts)
        own = self.repo.text(Path(f"{base}.py")) if f"{base}.py" in self.known else None
        if own is None and f"{base}/__init__.py" in self.known:
            own = self.repo.text(Path(f"{base}/__init__.py"))
        words = set(_WORDS.findall(own or ""))
        return "import *" in (own or "") or all(
            name == "*"
            or name in words
            or f"{base}/{name}.py" in self.known
            or f"{base}/{name}" in self.folders
            for name in names
        )

    def _is_ours(self, top: str, names: tuple[str, ...], fits: dict[str, tuple[str, ...]]) -> bool:
        """Whether ``import top`` means the repository's module and not an installed one of that name."""
        if names:
            texts = [(path, self.repo.text(Path(path)) or "") for files in fits.values() for path in files]
            return any(
                name == "*" or _module_name(path) == name or name in _WORDS.findall(text)
                for path, text in texts
                for name in names
            )
        if top in sys.stdlib_module_names:
            return False
        if top not in self.third_party:
            self.third_party[top] = bool(find_pins(self.repo, top))
        return not self.third_party[top]

    # -- what a file shows by itself --------------------------------------------

    def _loads(self, path: str) -> tuple[str, ...]:
        """The files that run when ``path`` is loaded, itself first."""
        if path not in self.loaded:
            seen, waiting = {path: None}, [path]
            while waiting:
                file = self._file(waiting.pop())
                for one in file.imports if file is not None else ():
                    for target in one.files if one.strong else ():
                        if target not in seen:
                            seen[target] = None
                            waiting.append(target)
            self.loaded[path] = tuple(seen)
        return self.loaded[path]

    def reaches(self, path: str) -> set[str]:
        """The files that run when ``path`` is loaded, or later by an import in one of its functions."""
        file = self._file(path)
        later = {target for one in (file.imports if file is not None else ()) for target in one.files}
        return {found for start in {path, *later} for found in self._loads(start)}

    def full_name(self, path: str, folders: Iterable[str]) -> str:
        """How ``path`` can name the module in one of ``folders`` in a text; "" when nothing shows it."""
        found = [(one, self._file(one)) for one in self.reaches(path)]
        roots = {
            one.root
            for other, file in found
            for one in (file.imports if file is not None else ())
            if one.root is not None and (one.strong or other == path)
        }
        names = [
            [*posixpath.relpath(folder or ".", root or ".").split("/"), ADAPTER]
            for root in roots
            for folder in folders
            if not root or f"{folder}/".startswith(f"{root}/")
        ]
        names = [[part for part in parts if part != "."] for parts in names]
        good = [".".join(parts) for parts in names if all(map(str.isidentifier, parts))]
        return min(good, key=lambda name: (name.count("."), name), default="")

    def _after(self, file: _File, one: _Import) -> int:
        """The line below which sys.path is as ``one`` finds it."""
        lines = [line for line in file.changes if not one.strong or line < one.line]
        for other in file.imports:
            if (
                other.strong
                and (not one.strong or other.end < one.line)
                and any(map(self._moves, other.files))
            ):
                lines.append(other.end)
        return max(lines, default=0)

    def _moves(self, path: str) -> bool:
        """Whether loading ``path`` changes sys.path."""
        if path not in self.moving:
            files = map(self._file, self._loads(path))
            self.moving[path] = any(file is not None and file.changes for file in files)
        return self.moving[path]

    def _shows(self, path: str) -> dict[_Key, str]:
        """What must be importable for ``path`` to be loaded, and the import that says so."""
        if path not in self.shown:
            found: dict[_Key, str] = {}
            for file in map(self._file, self._loads(path)):
                for one in file.imports if file is not None else ():
                    if one.strong and one.anchor is None and not self._after(file, one):
                        for home in one.homes:
                            found.setdefault(home, one.name)
            self.shown[path] = found
        return self.shown[path]

    def _own(self, path: str, strong: bool) -> _Choice:
        """What the imports of a file, and those of what it loads, show to be importable in it."""
        file = self._file(path)
        found: _Choice = {}

        def add(home: _Key, after: int, because: str) -> None:
            if home not in found or after < found[home].after:
                found[home] = _Why(after, "own", because)

        for one in file.imports if file is not None else ():
            if one.strong is not strong:
                continue
            because, after = f"it imports {one.name} on line {one.line}", self._after(file, one)
            for home in one.homes if one.anchor is None else _relative_homes(path, one.anchor):
                add(home, after if one.anchor is None else 0, because)
            for target in one.files if strong else ():
                for home, name in self._shows(target).items():
                    add(home, after, f"{because}, and through it {name}")
        return found

    def _proven(self, path: str) -> _Choice:
        if path not in self.proven:
            self.proven[path] = self._own(path, strong=True)
        return self.proven[path]

    def _beside(self, file: _File) -> _Choice:
        """What the files in the same folder show for themselves, without changing sys.path."""
        found: _Choice = {}
        for path in self.beside[file.folder]:
            other = self._file(path) if path != file.path else None
            for one in other.imports if other is not None else ():
                if one.strong and one.root is not None and not self._after(other, one):
                    for home in one.homes:
                        because = f"{path}, beside it, imports {one.name} on line {one.line}"
                        found.setdefault(home, _Why(0, "folder", because))
        return found

    # -- how a file is loaded -----------------------------------------------------

    def _named(self, path: str, root: str, because: str) -> _Choice:
        """What the whole name shows under which a file is loaded when ``root`` is on sys.path."""
        why = _Why(0, "importer", because)
        folder = posixpath.dirname(path)
        inside = folder.removeprefix(root).strip("/")
        if not inside:
            return {(root, ""): why}
        parts = inside.split("/")
        homes = [
            (posixpath.join(root, *parts[:size]), ".".join(parts[:size])) for size in range(1, len(parts) + 1)
        ]
        return dict.fromkeys([*homes, *_relative_homes(path, posixpath.join(root, parts[0]))], why)

    def _follow(self, users: list[str]) -> None:
        """Find every way in which ``users``, and whatever leads to them, are loaded."""
        texts = self._started()
        waiting = [path for path in users if path in self.known]
        while waiting:
            target = waiting.pop()
            if target in self.ways:
                continue
            ways = list(texts.get(target, ()))
            for path in self.mentions[_module_name(target)]:
                file = self._file(path) if path != target else None
                for one in file.imports if file is not None else ():
                    if target in one.files:
                        because = f"{path} imports it on line {one.line}"
                        if one.root is not None:
                            homes = self._named(target, one.root, because)
                        else:
                            homes = dict.fromkeys(
                                _relative_homes(target, one.anchor or ""), _Why(0, "importer", because)
                            )
                        ways.append(_Way(because, homes, _in_tests(path), path, one))
                        waiting.append(path)
            real = [way for way in ways if not way.test] or ways
            first: dict[tuple[str | None, str | None, str | None], _Way] = (
                {}
            )  # what loads it is the first import
            for way in sorted(real, key=lambda way: way.one is not None and not way.one.strong):
                one = way.one
                first.setdefault((way.importer or way.because, one and one.root, one and one.anchor), way)
            self.ways[target] = list(first.values())
            self.aside[target] = [way for way in ways if way.test and way not in real]

    def _started(self) -> dict[str, list[_Way]]:
        """How the texts of the repository start its files: ``python -m``, an entry point, or as a script."""
        found: dict[str, list[_Way]] = defaultdict(list)
        for rel in self.repo.files:
            text = self.repo.text(rel) if rel.suffix != ".py" or rel.name == "setup.py" else None
            if text is None:
                continue
            where, near = posix(rel), _parents(posixpath.dirname(posix(rel)))
            for match in _STARTED.finditer(text):
                name = match.group(1) or match.group(2)
                parts = name.split(".")
                for root in dict.fromkeys([*near, *self.roots]) if parts[-1] in self.names else ():
                    files = self._match(root, parts, ())
                    if files and files[-1] != posixpath.join(root, *parts, "__init__.py"):
                        because = f"{where} starts it as {name}"
                        found[files[-1]].append(_Way(because, self._named(files[-1], root, because)))
                        break
            for match in _RUN.finditer(text) if rel.suffix != ".py" else ():
                for folder in near:
                    path = posixpath.normpath(posixpath.join(folder, match.group(1)))
                    if path in self.known:
                        because = f"{where} starts it as a script"
                        file = self._file(path)
                        homes = {(posixpath.dirname(path), ""): _Why(0, "script", because)}
                        found[path].append(
                            _Way(because, homes | (self._beside(file) if file is not None else {}))
                        )
                        break
        return found

    def _trusted(self, path: str) -> bool:
        """Whether the ways that are known are all there are, as far as that can be told."""
        file, ways = self._file(path), self.ways[path]
        if file is None or not ways or (file.started and not file.in_package):
            return False  # someone may start it as a script
        return _in_tests(path) or not ways[0].test

    def _settle(self) -> None:
        """For each file, what all the ways in which it is loaded have in common."""
        self.shared: dict[str, _Choice | None] = dict.fromkeys(self.ways)  # None: nothing is known yet
        targets: dict[str, list[str]] = defaultdict(list)
        for path, ways in self.ways.items():
            for way in ways:
                if way.importer is not None:
                    targets[way.importer].append(path)
        waiting = dict.fromkeys(self.ways)
        while waiting:
            path = next(iter(waiting))
            del waiting[path]
            known = [homes for way in self.ways[path] if (homes := self._through(path, way)) is not None]
            if known:
                found = {
                    home: why for home, why in known[0].items() if all(home in other for other in known[1:])
                }
                before = self.shared[path]
                self.shared[path] = found
                if before is None or found.keys() != before.keys():
                    waiting |= dict.fromkeys(targets[path])
            if not waiting:  # what is left only waits for each other: start with one of them
                stuck = next(
                    (path for path, ways in self.ways.items() if ways and self.shared[path] is None), None
                )
                if stuck is not None:
                    self.shared[stuck], self.ways[stuck] = {}, []
                    waiting |= dict.fromkeys(targets[stuck])

    def _through(self, path: str, way: _Way) -> _Choice | None:
        """What can be imported in ``path`` when it is loaded in this way."""
        if way.importer is None or way.one is None:
            return way.homes
        found = dict(way.homes)
        shown = dict(self._proven(way.importer))
        if self._trusted(way.importer):
            more = self.shared[way.importer]
            if more is None:
                return None
            shown = {**more, **shown}
        for (folder, package), why in shown.items():
            if way.one.strong and why.after >= way.one.line:
                continue  # it is loaded before sys.path is changed
            if not package.startswith("."):
                found.setdefault((folder, package), _Why(0, "importer", way.because))
            elif way.one.anchor is not None:  # what its importer's package is part of, it is part of too
                for home in _relative_homes(path, folder):
                    found.setdefault(home, _Why(0, "importer", way.because))
        return found

    # -- the choice -----------------------------------------------------------------

    def _choices(self, path: str) -> tuple[dict[_Key, Home], str]:
        """Every home the strongest evidence for a file gives, or why there is none."""
        file = self._file(path)
        if file is None:
            return {}, "it does not parse"
        shared, conflict = self.shared[path] or {}, ""
        if self.ways[path] and not shared:
            ways = "; ".join(dict.fromkeys(way.because for way in self.ways[path]))
            conflict = f"{ways}: there is no place that all of them can import from"
        own = self._proven(path)
        settled = conflict or file.unclear
        later = self._own(path, strong=False)
        # Tests do not say where a script finds the module, but one that they can load as well is better.
        apart = any(shared.keys().isdisjoint(way.homes) for way in self.aside[path])
        for found in (
            {**shared, **own} if own and self._trusted(path) else own,
            later if shared and apart else {},
            shared,
            later,
            {} if settled else self._beside(file),
            {} if settled else self._alone(file),
        ):
            if found:
                homes = {home: Home(*home, *why) for home, why in found.items()}
                free = {key: home for key, home in homes.items() if self.taken.isdisjoint(home.folders)}
                first = next(iter(homes.values())).folders
                folder = next((one for one in first if one in self.taken), "") or "the repository's root"
                return free, "" if free else f"{folder} has another module called {ADAPTER}"
        if file.unclear and not conflict:
            return {}, f"its import of {file.unclear[0]} can mean more than one folder of the repository"
        return {}, conflict

    def _alone(self, file: _File) -> _Choice:
        """Where a file finds the module that nothing says anything about."""
        if f"{file.folder}/__init__.py" not in self.known or not file.folder:
            because = "nothing else imports it, so it is taken for a script"
            return {(file.folder, ""): _Why(0, "script", because)}
        if file.started:
            because = (
                "nothing shows whether it is started as a script or with `python -m`, so both find a copy"
            )
            above = file.folder
            while f"{above}/__init__.py" in self.known:
                above = posixpath.dirname(above)
            return {(file.folder, ""): _Why(0, "script", because, (above,))}
        return {(file.folder, "."): _Why(0, "script", f"it is in the package {file.folder}")}

    def programs(self) -> list[tuple[str, ...]]:
        """All files, in groups that import each other, directly or through other files."""
        group = {path: [path] for path in sorted(self.known)}
        for path in sorted(self.known):
            file = self._file(path)
            for one in file.imports if file is not None else ():
                package = () if one.anchor is None else (f"{one.anchor}/__init__.py",)
                for target in {*one.files, *package} & self.known:
                    few, many = sorted((group[path], group[target]), key=len)
                    if few is not many:
                        many += few
                        group.update(dict.fromkeys(few, many))
        return sorted({id(files): tuple(sorted(files)) for files in group.values()}.values())

    def plan(self, users: list[str], existing: Iterable[str] = ()) -> Homes:
        """A home for each of ``users``, in as few folders as their evidence allows.

        ``existing`` are folders that have the module already.
        """
        self._follow(users)
        self._settle()
        choices: dict[str, dict[_Key, Home]] = {}
        declined: dict[str, str] = {}
        for path in users:
            found, reason = self._choices(path) if path in self.known else ({}, "it is not there")
            if found:
                choices[path] = found
            else:
                declined[path] = reason
        imports: dict[str, Home] = {}
        for folder in existing:
            self._assign(folder, choices, imports)
        while choices:
            counts = Counter(folder for found in choices.values() for folder in {home[0] for home in found})
            self._assign(min(counts, key=lambda folder: self._rank(folder, counts)), choices, imports)
        copies = tuple(sorted({folder for home in imports.values() for folder in home.folders}))
        return Homes(copies, dict(sorted(imports.items())), dict(sorted(declined.items())))

    def _rank(self, folder: str, counts: Counter[str]) -> tuple[int, bool, int, str]:
        """The most files first; then a real package, and one nearer to the root."""
        depth = folder.count("/") + 1 if folder else 0
        return -counts[folder], bool(folder) and f"{folder}/__init__.py" not in self.known, depth, folder

    def _assign(self, folder: str, choices: dict[str, dict[_Key, Home]], imports: dict[str, Home]) -> None:
        for path, found in list(choices.items()):
            here = [home for home in found.values() if home.folder == folder]
            if here:
                file = self._file(path)
                relative = file is not None and any(one.anchor is not None for one in file.imports)
                imports[path] = min(
                    here, key=lambda home: (home.package.startswith(".") is not relative, home.after)
                )
                del choices[path]


# --------------------------------------------------------------------------
# one file's syntax, and paths
# --------------------------------------------------------------------------


def _parse(text: str | None) -> ast.Module | None:
    if text is None:
        return None
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            return ast.parse(text.lstrip("\ufeff"))
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None


def _imports(tree: ast.Module, moving: bool) -> Iterator[tuple[ast.Import | ast.ImportFrom, bool]]:
    """Each import, and whether it runs whenever the file does.

    Left out is what a function imports that changes sys.path itself. ``moving`` is False for a
    file without such code, which saves looking.
    """

    def walk(node: ast.AST, strong: bool) -> Iterator[tuple[ast.Import | ast.ImportFrom, bool]]:
        for name in ("body", "handlers", "orelse", "finalbody", "cases"):  # statements only, for speed
            for child in getattr(node, name, ()):
                if isinstance(child, (ast.Import, ast.ImportFrom)):
                    yield child, strong
                elif isinstance(child, ast.If) and type_checking(child.test):
                    yield from walk(ast.Module(child.orelse, []), False)  # its body never runs
                elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    if not (moving and _changes_path(child)):
                        yield from walk(child, False)
                elif not isinstance(child, (ast.Expr, ast.Assign, ast.Return)):
                    yield from walk(child, False)

    return walk(tree, True)


def _changes_path(node: ast.AST) -> bool:
    """Whether ``node`` holds code that changes ``sys.path``."""
    for child in ast.walk(node):
        if isinstance(child, ast.Call) and isinstance(child.func, ast.Attribute):
            if child.func.attr == "addsitedir" or (
                _is_sys_path(child.func.value) and child.func.attr in ("append", "insert", "extend")
            ):
                return True
        if isinstance(child, (ast.Assign, ast.AugAssign, ast.AnnAssign)):
            targets = child.targets if isinstance(child, ast.Assign) else [child.target]
            if any(
                _is_sys_path(target.value if isinstance(target, ast.Subscript) else target)
                for target in targets
            ):
                return True
    return False


def _changes_at_import(statement: ast.stmt, helpers: set[str]) -> bool:
    """Whether a statement at the top of a file changes sys.path when it runs, itself or through a helper."""
    if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return False
    return _changes_path(statement) or any(
        isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in helpers
        for node in ast.walk(statement)
    )


def _is_sys_path(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.Attribute)
        and node.attr == "path"
        and isinstance(node.value, ast.Name)
        and node.value.id == "sys"
    )


def _parents(folder: str) -> list[str]:
    """The folder and every one above it, down to the root: "a/b" -> ["a/b", "a", ""]."""
    parts = folder.split("/") if folder else []
    return ["/".join(parts[:size]) for size in range(len(parts), -1, -1)]


def _relative_homes(path: str, top: str) -> list[_Key]:
    """The folders from a file's own up to the package folder ``top``, as relative imports in the file."""
    found = []
    for size, folder in enumerate(_parents(posixpath.dirname(path)), start=1):
        found.append((folder, "." * size))
        if folder == top:
            return found
    return []


def _shared_depth(root: str, folder: str) -> int:
    """How many folders two paths have in common, from the root on."""
    count = 0
    for one, two in zip(root.split("/"), folder.split("/")):
        if one != two or not one:
            break
        count += 1
    return count


def _module_name(path: str) -> str:
    folder, name = posixpath.split(path)
    return posixpath.basename(folder) if name == "__init__.py" else name.removesuffix(".py")
