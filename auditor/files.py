"""Repository walk and small text helpers. Read-only."""

from __future__ import annotations

import ast
import os
import re
import warnings
from collections import OrderedDict
from collections.abc import Callable, Hashable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TypeVar

from auditor.model import AuditError

T = TypeVar("T")

SKIP_DIRS = {
    ".git",
    ".hg",
    ".svn",
    ".venv",
    "venv",
    "__pycache__",
    "node_modules",
    "dist",
    "build",
    ".tox",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    "site-packages",
    ".eggs",
    # A nested checkout of this auditor (the CI example's auditor-tool/)
    # must never be counted as part of the target: its tests/protocol
    # would otherwise inflate the target's score. Trade-off: a target
    # directory literally named auditor-tool is excluded from the audit;
    # rename it or audit it as the root path.
    "auditor-tool",
}

SKIP_SUFFIXES = {
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".ico",
    ".pdf",
    ".whl",
    ".pyc",
    ".pyo",
    ".so",
    ".dll",
    ".exe",
    ".zip",
    ".gz",
    ".tgz",
    ".bz2",
    ".7z",
    ".woff",
    ".woff2",
    ".ttf",
    ".eot",
    ".mp4",
    ".mp3",
    ".wav",
    ".bin",
    ".lock",
}

SKIP_NAMES = {
    "poetry.lock",
    "Pipfile.lock",
    "package-lock.json",
    "yarn.lock",
    "pnpm-lock.yaml",
    "Cargo.lock",
}

MAX_BYTES = 1_000_000
# Larger text files take part only in the search for keys, up to this size.
SEARCH_BYTES = 64_000_000
# Syntax trees kept in memory, counted in characters of source (a tree takes about 35 times its source).
TREE_CHARS = 8_000_000
# Folders with a copy of somebody else's code.
FOREIGN = {
    "external", "external_tools", "extern", "node_modules", "third-party", "third_party", "thirdparty", "vendor",
    "vendored",
}
# Folders beside the program: what stands there is weaker evidence than the program itself.
BESIDE = {
    "bench", "benchmark", "benchmarks", "demo", "demos", "doc", "docs", "example", "examples", "notebooks", "ops",
    "script", "scripts", "tool", "tools",
}
_OLD = re.compile(r"(?:^|[-_])(?:old|legacy|deprecated|backup|bak|unused|example|demo)(?:$|[-_])")
ENTRY_EXCLUDE = {
    "tests",
    "test",
    "testing",
    "docs",
    "doc",
    "__pycache__",
    "node_modules",
    "venv",
    ".venv",
    "dist",
    "build",
    ".git",
    ".tox",
    "site-packages",
}


@dataclass
class Repo:
    root: Path
    files: tuple[Path, ...]
    _cache: dict[Path, str | None] = field(default_factory=dict)
    _trees: OrderedDict[Path, tuple[ast.Module, int]] = field(default_factory=OrderedDict, repr=False)
    _held: int = field(default=0, repr=False)  # characters of the files whose trees are kept
    _nodes: dict[Path, tuple[ast.AST, ...]] = field(default_factory=dict, repr=False)
    _errors: dict[Path, tuple[int, str]] = field(default_factory=dict, repr=False)
    _python: dict[str, tuple[Path, ...]] | None = field(default=None, repr=False)
    _memo: dict[Hashable, object] = field(default_factory=dict, repr=False)
    any_newline: bool = False  # the audit reads Windows line endings as "\n"; the migration keeps them

    def once(self, name: Hashable, make: Callable[["Repo"], T]) -> T:
        """What ``make`` finds in this repository, worked out only once."""
        if name not in self._memo:
            self._memo[name] = make(self)
        return self._memo[name]  # type: ignore[return-value]

    def text(self, rel: Path) -> str | None:
        if rel not in self._cache:
            text = read_text(self.root / rel)
            self._cache[rel] = text.replace("\r\n", "\n") if text and self.any_newline else text
        return self._cache[rel]

    def head(self, rel: Path) -> bytes:
        """The first bytes of a file; none when it cannot be read."""
        try:
            with (self.root / rel).open("rb") as file:
                return file.read(1024)
        except OSError:
            return b""

    def large(self, rel: Path) -> bytes | None:
        """The bytes of a file that is too large for ``text``; None for any other and beyond SEARCH_BYTES."""
        try:
            size = (self.root / rel).stat().st_size
            return (self.root / rel).read_bytes() if MAX_BYTES < size <= SEARCH_BYTES else None
        except OSError:
            return None

    def tree(self, rel: Path) -> ast.Module | None:
        """The file's syntax tree; None when it cannot be read or parsed (see ``syntax_error``)."""
        if rel in self._trees:
            self._trees.move_to_end(rel)
            return self._trees[rel][0]
        text = None if rel in self._errors else self.text(rel)
        if text is None:
            return None
        try:
            with warnings.catch_warnings():  # not this program's code: its warnings are not ours to print
                warnings.simplefilter("ignore")
                tree = ast.parse(text)
        except SyntaxError as exc:
            self._errors[rel] = (exc.lineno or 1, exc.msg)
            return None
        except (ValueError, RecursionError, MemoryError) as exc:
            self._errors[rel] = (1, f"cannot be parsed ({type(exc).__name__})")
            return None
        self._trees[rel] = (tree, len(text))
        self._held += len(text)
        while len(self._trees) > 1 and self._held > TREE_CHARS:
            gone, (_tree, size) = self._trees.popitem(last=False)
            self._held -= size
            self._nodes.pop(gone, None)
        return tree

    def nodes(self, rel: Path) -> tuple[ast.AST, ...]:
        """Every node of the file's syntax tree, walked once; none when there is no tree."""
        tree = self.tree(rel)
        if tree is None:
            return ()
        if rel not in self._nodes:
            self._nodes[rel] = walk(tree)
        return self._nodes[rel]

    def syntax_error(self, rel: Path) -> tuple[int, str] | None:
        """Line and message of the error that keeps a readable file from being parsed."""
        return self._errors.get(rel) if self.tree(rel) is None else None

    def python_named(self, name: str) -> tuple[Path, ...]:
        """The Python files called ``name``, from an index made once."""
        if self._python is None:
            index: dict[str, list[Path]] = {}
            for rel in self.py_files():
                index.setdefault(rel.name, []).append(rel)
            self._python = {key: tuple(paths) for key, paths in index.items()}
        return self._python.get(name, ())

    def find_module(self, module: str, importer: Path) -> Path | None:
        """The file of an imported module, or None (a library, or not to be told).

        Looked for from the root, from ``src/``, from the importer's own folder and
        the folders above it (a program started in a subproject imports from there),
        and at last as the only file whose path ends with the module's.
        """
        parts = [part for part in module.split(".") if part]
        if not parts:
            return None
        named = [*self.python_named(f"{parts[-1]}.py"),
                 *(path for path in self.python_named("__init__.py") if path.parent.name == parts[-1])]
        if not named:
            return None
        rel = Path(*parts)
        candidates = [*module_files(rel), *module_files(Path("src") / rel)]
        for folder in (importer.parent, *importer.parent.parents):
            candidates.extend(module_files(folder / rel))
        for candidate in candidates:
            if candidate in named:
                return candidate
        base = rel.as_posix()
        matches = [path for path in named
                   if f"/{path.as_posix()}".endswith((f"/{base}.py", f"/{base}/__init__.py"))]
        if len(matches) == 1:
            return matches[0]
        # a package installed under another name than its folder's: the importer's neighbour is the best guess
        for candidate in (importer.parent / f"{parts[-1]}.py", importer.parent / parts[-1] / "__init__.py"):
            if candidate in named:
                return candidate
        return None

    def py_files(self) -> tuple[Path, ...]:
        return tuple(path for path in self.files if path.suffix.lower() == ".py")

    def abs(self, rel: Path) -> Path:
        return self.root / rel


def walk(tree: ast.AST) -> tuple[ast.AST, ...]:
    """The nodes that ``ast.walk`` gives, in the same order and in a third of its time."""
    nodes = [tree]
    for node in nodes:  # it grows while it is read
        for value in node.__dict__.values():
            if isinstance(value, ast.AST):
                nodes.append(value)
            elif isinstance(value, list):
                nodes.extend([item for item in value if isinstance(item, ast.AST)])
    return tuple(nodes)


def vendored(rel: Path) -> bool:
    return any(part.lower() in FOREIGN for part in rel.parts[:-1])


def beside(rel: Path) -> bool:
    """Whether the file only stands beside the program: a script, an example, an old version."""
    return any(part.lower() in BESIDE for part in rel.parts[:-1]) or bool(_OLD.search(rel.stem.lower()))


def module_files(rel: Path) -> list[Path]:
    """The files that can hold the module at ``rel`` (a path without a suffix)."""
    if rel.as_posix() in {"", "."}:
        return [Path("__init__.py")]
    if rel.suffix == ".py":
        return [rel]
    return [rel.with_name(f"{rel.name}.py"), rel / "__init__.py"]


def existing_folder(path: str | Path) -> Path:
    """The folder that somebody named, or why it is none."""
    root = Path(path)
    if not root.exists():
        raise AuditError(f"path does not exist: {path}")
    if not root.is_dir():
        raise AuditError(f"path is not a directory: {path}")
    return root


def load_repo(path: Path) -> Repo:
    root = path.resolve()
    found: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = [
            name
            for name in dirnames
            if name not in SKIP_DIRS and not name.endswith(".egg-info")
        ]
        base = Path(dirpath)
        for name in filenames:
            if name in SKIP_NAMES:
                continue
            suffix = Path(name).suffix.lower()
            if suffix in SKIP_SUFFIXES:
                continue
            absolute = base / name
            if absolute.is_symlink():
                continue
            try:
                rel = absolute.relative_to(root)
            except ValueError:
                continue
            found.append(rel)
    found.sort(key=lambda item: item.as_posix())
    return Repo(root=root, files=tuple(found))


def read_text(path: Path, max_bytes: int = MAX_BYTES) -> str | None:
    try:
        if not path.is_file() or path.is_symlink():
            return None
        size = path.stat().st_size
        if size > max_bytes:
            return None
        data = path.read_bytes()
    except OSError:
        return None
    if b"\x00" in data[:1024]:
        return None
    return data.decode("utf-8", errors="replace")


def line_at(text: str, index: int) -> int:
    return text.count("\n", 0, index) + 1


def posix(rel: Path) -> str:
    text = rel.as_posix()
    return "." if text in {"", "."} else text


def entry_excluded(rel: Path) -> bool:
    return any(part.lower() in ENTRY_EXCLUDE or part.startswith(".") for part in rel.parts[:-1])
