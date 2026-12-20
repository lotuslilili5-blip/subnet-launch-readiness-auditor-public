"""Where a program configures standard library logging.

Once bt.logging calls are standard library calls, nothing below WARNING shows
until the program configures logging. This looks for that configuration in the
files the miner and validator entrypoints import, directly or through other
local modules, or in every Python file when no entrypoint is found. It reads
code only: a configuration made at run time (a plugin, a framework's settings
file) is not seen.

Imports resolve like ``auditor.entrypoint`` resolves them, against the files
already listed, so a large repository is not walked again for every import.
"""

from __future__ import annotations

import ast
import posixpath
import warnings
from dataclasses import dataclass
from pathlib import Path

from auditor.entrypoint import evaluate_entry
from auditor.files import Repo, posix
from auditor.model import Evidence, evidence

SETUP_CALLS = frozenset({"logging.basicConfig", "logging.config.dictConfig", "logging.config.fileConfig"})


@dataclass(frozen=True)
class LoggingSetup:
    found: tuple[Evidence, ...]
    searched: str  # "entrypoints" or "repository"
    entries: tuple[str, ...]


def find_logging_setup(repo: Repo) -> LoggingSetup:
    known = {posix(rel) for rel in repo.py_files()}
    entries: list[str] = []
    for role in ("miner", "validator"):
        result = evaluate_entry(repo, role)
        path = result.evidence[0].path if result.ok and result.evidence else None
        if path in known and path not in entries:
            entries.append(path)
    trees: dict[str, ast.Module | None] = {}
    if entries:
        searched, paths = "entrypoints", _closure(repo, entries, known, trees)
    else:
        searched, paths = "repository", sorted(known)
    found = [
        evidence(path, line, f"{what} configures logging")
        for path in paths
        for line, what in _setups(_tree(repo, path, trees))
    ]
    return LoggingSetup(tuple(found), searched, tuple(entries))


def _closure(repo: Repo, entries: list[str], known: set[str], trees: dict[str, ast.Module | None]) -> list[str]:
    """The entries and every local module they import, transitively."""
    seen = set(entries)
    queue = list(entries)
    cache: dict[str, str | None] = {}
    while queue:
        path = queue.pop(0)
        tree = _tree(repo, path, trees)
        for child in _local_imports(tree, path, known, cache) if tree is not None else ():
            if child not in seen:
                seen.add(child)
                queue.append(child)
    return sorted(seen)


def _local_imports(tree: ast.Module, importer: str, known: set[str], cache: dict[str, str | None]) -> list[str]:
    folder = posixpath.dirname(importer)
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules = [prefix for alias in node.names for prefix in _prefixes(alias.name)]
            found.extend(_resolve(module, folder, known, cache) or "" for module in modules)
        elif isinstance(node, ast.ImportFrom) and node.level:
            base = _relative_base(folder, node.level, node.module)
            if base is not None:
                found.extend(_module_files(base))
                found.extend(
                    path for alias in node.names if alias.name != "*"
                    for path in _module_files(posixpath.join(base, alias.name))
                )
        elif isinstance(node, ast.ImportFrom) and node.module:
            modules = _prefixes(node.module) + [f"{node.module}.{alias.name}" for alias in node.names if alias.name != "*"]
            found.extend(_resolve(module, folder, known, cache) or "" for module in modules)
    return list(dict.fromkeys(path for path in found if path in known))


def _prefixes(module: str) -> list[str]:
    """``a.b.c`` imports ``a``, ``a.b`` and ``a.b.c``: each package's ``__init__`` runs."""
    parts = [part for part in module.split(".") if part]
    return [".".join(parts[: count]) for count in range(1, len(parts) + 1)]


def _resolve(module: str, folder: str, known: set[str], cache: dict[str, str | None]) -> str | None:
    base = module.replace(".", "/")
    last = module.rsplit(".", 1)[-1]
    for candidate in (
        f"{base}.py", f"{base}/__init__.py", f"src/{base}.py", f"src/{base}/__init__.py",
        posixpath.join(folder, f"{last}.py"), posixpath.join(folder, last, "__init__.py"),
    ):
        if candidate in known:
            return candidate
    if base not in cache:  # a unique file anywhere whose path ends with the module's
        matches = [path for path in known if path.endswith((f"/{base}.py", f"/{base}/__init__.py"))]
        cache[base] = matches[0] if len(matches) == 1 else None
    return cache[base]


def _relative_base(folder: str, level: int, module: str | None) -> str | None:
    parts = [part for part in folder.split("/") if part]
    up = level - 1
    if up > len(parts):
        return None  # beyond the repository root
    parts = parts[: len(parts) - up]
    if module:
        parts.extend(module.split("."))
    return "/".join(parts)


def _module_files(base: str) -> list[str]:
    return ["__init__.py"] if not base else [f"{base}.py", f"{base}/__init__.py"]


def _tree(repo: Repo, path: str, trees: dict[str, ast.Module | None]) -> ast.Module | None:
    if path not in trees:
        text = repo.text(Path(path))
        tree = None
        if text is not None:
            try:
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    tree = ast.parse(text.lstrip("\ufeff"))
            except (SyntaxError, ValueError, RecursionError, MemoryError):
                tree = None
        trees[path] = tree
    return trees[path]


def _setups(tree: ast.Module | None) -> list[tuple[int, str]]:
    """Each call that configures standard library logging, as (line, what it is).

    A handler counts only on the root logger: one on a named logger (an events
    file, say) shows nothing from the modules' own ``getLogger(__name__)`` loggers.
    """
    if tree is None:
        return []
    names = _imported_names(tree)
    roots = _root_names(tree, names)
    found: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if isinstance(node.func, ast.Attribute) and node.func.attr == "addHandler":
            if _is_root(node.func.value, names, roots):
                found.append((node.lineno, "a handler on the root logger"))
            continue
        full = _resolved(node.func, names)
        if full in SETUP_CALLS:
            found.append((node.lineno, f"{full}()"))
    return sorted(found)


def _resolved(node: ast.AST, names: dict[str, str]) -> str | None:
    """The dotted path a name or attribute chain stands for, through the file's imports."""
    head, _, rest = (_dotted(node) or "").partition(".")
    target = names.get(head)
    return f"{target}.{rest}" if target and rest else target


def _is_root(node: ast.AST, names: dict[str, str], roots: set[str]) -> bool:
    if isinstance(node, ast.Name) and node.id in roots:
        return True
    if _resolved(node, names) == "logging.root":
        return True
    if not (isinstance(node, ast.Call) and _resolved(node.func, names) == "logging.getLogger") or node.keywords:
        return False
    return not node.args or (
        len(node.args) == 1 and isinstance(node.args[0], ast.Constant) and node.args[0].value in (None, "", "root")
    )


def _root_names(tree: ast.Module, names: dict[str, str]) -> set[str]:
    """Names that every assignment in the file binds to the root logger."""
    root: dict[str, bool] = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None:
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                if isinstance(target, ast.Name):
                    root[target.id] = root.get(target.id, True) and _is_root(node.value, names, set())
    return {name for name, only_root in root.items() if only_root}


def _imported_names(tree: ast.Module) -> dict[str, str]:
    """Local name -> what it imports, e.g. ``dc`` -> ``logging.config.dictConfig``."""
    names: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                head = alias.name.split(".")[0]
                names[alias.asname or head] = alias.name if alias.asname else head
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            for alias in node.names:
                if alias.name != "*":
                    names[alias.asname or alias.name] = f"{node.module}.{alias.name}"
    return names


def _dotted(node: ast.AST) -> str | None:
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return None
    parts.append(node.id)
    return ".".join(reversed(parts))
