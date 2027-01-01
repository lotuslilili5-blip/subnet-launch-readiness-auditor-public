"""The adapter in a repository: where its files are, what an import of it finds, what is wrong with them.

`migrate apply --adapter` puts ``bittensor_v10.py`` (and ``bittensor_v10_net.py``) into a
repository. They are this tool's code, not the repository's: nothing here scans them. What
matters is that they are unchanged and that every import finds them.
"""

from __future__ import annotations

import ast
import posixpath
import re
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from pathlib import Path

from ..files import Repo, posix
from ..model import Evidence, evidence
from . import adapter
from .deps import find_pins, generation

ADAPTER = adapter.CORE.removesuffix(".py")
_MARKER = adapter.MARKER.rpartition("/")[0] + "/"  # of any version
_PUT_BACK = "`migrate apply --adapter --write` puts it"
# a field of a class: `limit: int`, `limit: int = 0`; not an argument, nor what a call gives
_FIELD = re.compile(r"^[ \t]+(\w+)[ \t]*:[ \t]*[A-Za-z\"'][^,()\n]*$", re.MULTILINE)
_PUTS = re.compile(r"^[ \t]*[\w.]+\.\w+[ \t]*(?::[^=\n]*)?=[^=]", re.MULTILINE)
_TEST_DIRS = frozenset({"tests", "test", "testing"})
_SDK_IMPORT = re.compile(r"^[ \t]*(?:from|import)[ \t]+bittensor\b", re.MULTILINE)
_DEFINED = re.compile(
    r"^(?:[ \t]*class[ \t]+(\w+)|[ \t]+(?:async[ \t]+)?def[ \t]+(\w+)|[ \t]+(\w+)[ \t]*=[ \t]*(?:static|class)method\("
    r"|[ \t]+(self\.\w+(?:[ \t]*,[ \t]*self\.\w+)*)[ \t]*(?::[^=\n]+)?=(?!=))",
    re.MULTILINE,
)


@dataclass(frozen=True)
class AdapterUse:
    files: tuple[str, ...]  # the adapter's files in the repository
    importers: tuple[str, ...]  # the files that import it
    loggers: tuple[str, ...]  # those of them that log through its `logging`
    problems: tuple[Evidence, ...]  # why it does not work as it is


@dataclass(frozen=True)
class Own:
    """What the repository's own classes are called and define: an object of unknown origin may be one of theirs."""

    uses_sdk: bool = False  # whether any file, tests aside, imports bittensor or the adapter
    methods: dict[str, frozenset[str]] = field(default_factory=dict)  # method -> the classes that define it
    sets: dict[str, frozenset[str]] = field(default_factory=dict)  # attribute -> the classes that set it on self
    classes: frozenset[str] = frozenset()
    fields: frozenset[str] = frozenset()
    given: dict[str, Evidence] = field(default_factory=dict)  # bittensor.X -> where the program sets it
    asks_11: bool = False  # every requirement on bittensor asks for 11

    @classmethod
    def of(cls, texts: Iterable[str]) -> Own:
        uses, methods, sets, classes, fields = False, {}, {}, set(), set()
        for text in texts:
            uses = uses or _SDK_IMPORT.search(text) is not None
            fields.update(_FIELD.findall(text))
            current = ""
            for match in _DEFINED.finditer(text):
                if match[1]:
                    current = match[1].lower()
                    classes.add(current)
                elif match[4]:
                    for name in match[4].split(","):
                        sets.setdefault(name.strip().removeprefix("self."), set()).add(current)
                else:
                    methods.setdefault(match[2] or match[3], set()).add(current)
        made_by, set_by = ({name: frozenset(found) for name, found in all_of.items()} for all_of in (methods, sets))
        return cls(uses, made_by, set_by, frozenset(classes), frozenset(fields))


def _puts(tree: ast.Module | None) -> list[tuple[str, int]]:
    """Each name of the bittensor module, or of a class in it, that this file sets: ``bt.logging = Log()``."""
    nodes = list(ast.walk(tree)) if tree is not None else []
    known = {}
    for node in nodes:
        if isinstance(node, ast.Import):
            known |= {alias.asname or alias.name: alias.name for alias in node.names if alias.name == "bittensor"}
        elif isinstance(node, ast.ImportFrom) and not node.level and (node.module or "").split(".")[0] == "bittensor":
            known |= {alias.asname or alias.name: f"{node.module}.{alias.name}" for alias in node.names}
    found = []
    for node in nodes:
        for target in node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) else ():
            names, owner = [], target
            while isinstance(owner, ast.Attribute):
                names.insert(0, owner.attr)
                owner = owner.value
            if names and isinstance(owner, ast.Name) and owner.id in known:
                found.append((".".join([known[owner.id], *names]), target.lineno))
    return sorted(found, key=lambda one: one[1])


@dataclass(frozen=True)
class Load:
    """An import of the adapter."""

    path: str  # what the imported name stands for: "bittensor_v10", or "bittensor_v10.Subtensor"
    copies: tuple[str, ...]  # the files it can find
    problem: str = ""  # why it fails


class Copies:
    """The adapter's files among a repository's Python files."""

    def __init__(
        self, files: Iterable[str], python: Iterable[str], mentions: Iterable[str] = (), *, known: bool = True,
        own: Own = Own(), installed: bool = False,
    ) -> None:
        self.files = tuple(sorted(files))
        self.python = frozenset(python).union(self.files)
        self.mentions = frozenset(mentions)  # files that speak of it, and may pass it on
        self.known = known
        self.installed = installed  # as a package, which a requirement names
        self.own = own

    @classmethod
    def of(cls, repo: Repo, *, installed: bool = False) -> Copies:
        """``installed``: the requirement that brings it as a package is about to be written."""
        texts = {posix(rel): repo.text(rel) or "" for rel in repo.py_files()}
        files = [path for path, text in texts.items() if _is_marked(text)]
        program = {path: text for path, text in texts.items() if path not in files and not in_tests(path)}
        given: dict[str, Evidence] = {}
        for path, text in program.items():
            if _SDK_IMPORT.search(text) and _PUTS.search(text):
                for name, line in _puts(repo.tree(Path(path))):
                    given.setdefault(name, evidence(path, line, name))
        pins = find_pins(repo)
        own = replace(
            Own.of(program.values()), given=given,
            asks_11=bool(pins) and all(generation(pin.spec) == 11 for pin in pins),
        )
        return cls(files, texts, (path for path, text in texts.items() if ADAPTER in text), own=own,
                   installed=installed or bool(find_pins(repo, adapter.PACKAGE)))

    @property
    def there(self) -> bool:
        return bool(self.files) or self.installed

    def load(self, rel: str, node: ast.Import | ast.ImportFrom, alias: ast.alias) -> Load | None:
        """What ``alias``, imported by the file ``rel``, takes from the adapter; None when that is nothing."""
        named = _named(node, alias)
        if named is None:
            return None
        home, below, taken, level = named
        copies = self._find(rel, home, level)
        if copies is None:
            return None  # a module of that name which is not the adapter
        path = ".".join([ADAPTER, *below, *taken])
        if below:
            return Load(
                path, copies, f"{ADAPTER} is one file, not a package: import the name from it directly."
            )
        if not copies and not (
            isinstance(node, ast.ImportFrom) and not taken and self._passed_on(rel, home, level)
        ):
            where = "." * level + ".".join(home)
            return Load(path, (), f"{where} finds no {adapter.CORE}. {_PUT_BACK} there.")
        return Load(path, copies)

    def wanted(self, rel: str, node: ast.Import | ast.ImportFrom, alias: ast.alias) -> str | None:
        """The folder where an import of the adapter that finds no copy looks for it; None when that is not clear."""
        named = _named(node, alias)
        load = self.load(rel, node, alias)
        if named is None or load is None or not load.problem or load.copies or named[1]:
            return None
        parts, level = named[0][:-1], named[3]
        folders = {posixpath.dirname(path) for path in self.python}
        folders |= {folder[:at] for folder in folders for at, char in enumerate(folder) if char == "/"}
        if level:
            own = posixpath.dirname(rel).split("/") if "/" in rel else []
            place = "/".join([*own[: len(own) - level + 1], *parts])
            return place if level - 1 <= len(own) and (place in folders or not place) else None
        if parts:
            end = "/".join(parts)
            found = [folder for folder in folders if folder == end or folder.endswith(f"/{end}")]
            return found[0] if len(found) == 1 else None
        place = posixpath.dirname(rel)  # a script finds what is beside it, a package what is beside its top
        while f"{place}/__init__.py" in self.python:
            place = posixpath.dirname(place)
        return place

    def _find(self, rel: str, home: list[str], level: int) -> tuple[str, ...] | None:
        """The copies an import of the module ``home`` can find; None when it finds something else."""
        if not self.known:
            return ("",)
        there = self._modules(rel, home, level)
        if not there and self.installed and not level and home == [ADAPTER]:
            return ("",)
        found = tuple(path for path in there if path in self.files)
        return found if found or not there else None

    def _modules(self, rel: str, home: list[str], level: int) -> list[str]:
        """The files that can be the module: exact for a relative import, else any path that ends with it."""
        base = "/".join(home)
        if level:
            folder = posixpath.dirname(rel).split("/") if "/" in rel else []
            if level - 1 > len(folder):
                return []
            base = "/".join([*folder[: len(folder) - level + 1], *home])
        ends = (f"{base}.py", f"{base}/__init__.py") if base else ("__init__.py",)
        if level:
            return [path for path in ends if path in self.python]
        return sorted(
            path for path in self.python if path in ends or path.endswith(tuple(f"/{end}" for end in ends))
        )

    def _passed_on(self, rel: str, home: list[str], level: int) -> bool:
        """Whether the package or module it is taken from can have it from an import of its own."""
        return bool(home[1:] or level) and any(
            p in self.mentions for p in self._modules(rel, home[:-1], level)
        )

    def has_net(self, copies: Iterable[str]) -> bool:
        """Whether the network file is next to one of ``copies``."""
        return not self.known or "" in copies or any(
            posixpath.join(posixpath.dirname(path), adapter.NET) in self.files for path in copies
        )

    def problems(self, repo: Repo) -> list[Evidence]:
        """Every file of the adapter that is not as this tool writes it."""
        found = [
            evidence(pin.path, pin.line, f"This names another {adapter.PACKAGE} than this version of the tool was tested "
                     f"with. Name this one: {adapter.PACKAGE_URL}")
            for pin in find_pins(repo, adapter.PACKAGE) if adapter.PACKAGE_COMMIT not in pin.raw
        ]
        for path in self.files:
            name = posixpath.basename(path)
            if name not in adapter.FILES:
                message = f"This is the adapter under another name; imports know it as {' or '.join(adapter.FILES)}."
            elif is_unchanged(repo, path):
                continue
            else:
                message = (
                    f"This is not the {name} that this version of the tool writes (its SHA-256 differs from "
                    f"{adapter.sha256(name)[:12]}...): it was edited, or another version wrote it. {_PUT_BACK} back."
                )
            found.append(evidence(path, 1, message))
        return found


def in_tests(rel: str) -> bool:
    """Whether a file is a test or helps one."""
    parts = rel.split("/")
    name = parts[-1]
    if any(part.lower() in _TEST_DIRS for part in parts[:-1]):
        return True
    return name == "conftest.py" or (name.startswith("test_") and name.endswith(".py")) or name.endswith("_test.py")


def _is_marked(text: str) -> bool:
    """Whether the file says it is the adapter's, in its first line or below a header somebody added."""
    return _MARKER in text[:4096] and any(
        line.startswith(_MARKER) for line in text[:4096].lstrip("\ufeff").splitlines()
    )


def _named(
    node: ast.Import | ast.ImportFrom, alias: ast.alias
) -> tuple[list[str], list[str], list[str], int] | None:
    """An import of the adapter as (its module, what is taken from below it, the name taken, leading dots)."""
    level, taken = 0, []
    if isinstance(node, ast.Import):
        module = alias.name.split(".")
    else:
        module, level = (node.module or "").split(".") if node.module else [], node.level
        taken = [alias.name]
        if alias.name == ADAPTER and ADAPTER not in module:  # from pkg import bittensor_v10
            module, taken = [*module, ADAPTER], []
    if ADAPTER not in module:
        return None
    size = module.index(ADAPTER) + 1
    return module[:size], module[size:], taken, level


UNKNOWN = Copies((), (), known=False)  # for a file on its own: every import of the adapter counts


def is_unchanged(repo: Repo, path: str) -> bool:
    name, text = posixpath.basename(path), repo.text(Path(path))
    return name in adapter.FILES and text is not None and adapter.is_unchanged(name, text.encode("utf-8"))


def own_code(repo: Repo, *, unchanged_only: bool = False) -> Repo:
    """``repo`` without the adapter's files (with ``unchanged_only``, without those that are as we write them)."""
    copies = {path for path in Copies.of(repo).files if not unchanged_only or is_unchanged(repo, path)}
    if not copies:
        return repo
    return Repo(repo.root, tuple(rel for rel in repo.files if posix(rel) not in copies), repo._cache)
