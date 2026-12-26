"""Where the names in a Python file come from: the repository's own modules behind its imports."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path

from auditor.files import Repo, module_files

FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
_MAX_DEPTH = 5
_IMPORT_FAILURES = frozenset({"ImportError", "ModuleNotFoundError", "Exception", "BaseException"})


def call_name(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Call):
        return call_name(node.func)
    return ""


def catches_import(handler: ast.ExceptHandler) -> bool:
    if handler.type is None:
        return True
    kinds = handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]
    return any(isinstance(kind, ast.Name) and kind.id in _IMPORT_FAILURES for kind in kinds)


def type_checking(test: ast.AST) -> bool:
    return (isinstance(test, ast.Name) and test.id == "TYPE_CHECKING") or (
        isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING"
    )


Bindings = dict[str, list[tuple[Path, frozenset[str] | None]]]


def import_bindings(repo: Repo, rel: Path) -> Bindings:
    """Local binding name -> [(module file, wanted attrs or None)]."""
    return repo.once(("imports", rel), lambda repo: _import_bindings(repo, rel))


def _import_bindings(repo: Repo, rel: Path) -> Bindings:
    bindings: Bindings = {}
    tree = repo.tree(rel)
    if tree is None:
        return bindings
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                target = repo.find_module(alias.name, rel)
                if target is None:
                    continue
                if alias.asname:
                    bindings.setdefault(alias.asname, []).append((target, None))
                else:
                    top = alias.name.split(".")[0]
                    top_target = repo.find_module(top, rel) or target
                    bindings.setdefault(top, []).append((top_target, None))
        elif isinstance(node, ast.ImportFrom):
            for path in _resolve_from(node, rel, repo):
                for alias in node.names:
                    if alias.name == "*":
                        bindings.setdefault("*", []).append((path, None))
                        continue
                    binding = alias.asname or alias.name
                    # `from pkg import sub` may resolve to pkg/sub.py itself;
                    # `from mod import func` resolves to mod.py wanting func.
                    if path.stem == alias.name:
                        bindings.setdefault(binding, []).append((path, None))
                    else:
                        bindings.setdefault(binding, []).append((path, frozenset({alias.name})))
    return bindings


def _resolve_from(node: ast.ImportFrom, importer: Path, repo: Repo) -> list[Path]:
    level = node.level or 0
    paths: list[Path] = []
    if level:
        # importer is repo-relative; resolve purely in relative space.
        # src/demo/miner.py + `from .engine import run` -> src/demo/engine.py
        parts = list(importer.parent.parts)
        if parts == ["."]:
            parts = []
        up = level - 1
        if up > len(parts):
            return []  # relative import beyond the package/repo root
        base_parts = parts[: len(parts) - up] if up else parts
        rel_base = Path(*base_parts) if base_parts else Path(".")
        if node.module:
            rel_base = rel_base / Path(*node.module.split("."))
        paths.extend(module_files(rel_base))
        for alias in node.names:
            if alias.name != "*":
                paths.extend(module_files(rel_base / alias.name))
        return [p for p in paths if p in repo.python_named(p.name)]
    if node.module:
        paths.extend(_existing(repo.find_module(node.module, importer)))
        for alias in node.names:
            if alias.name != "*":
                paths.extend(_existing(repo.find_module(f"{node.module}.{alias.name}", importer)))
    return paths


def _existing(path: Path | None) -> list[Path]:
    return [] if path is None else [path]


@dataclass(frozen=True)
class Definition:
    """Where a name of a file is made: a function, a class, or the assignment that builds an object."""

    path: Path
    name: str
    node: ast.AST


def defined(repo: Repo, rel: Path, name: str) -> Definition | None:
    """The definition of ``name`` at the top level of the file."""
    tree = repo.tree(rel)
    for node in tree.body if tree is not None else ():
        if isinstance(node, (*FUNCTIONS, ast.ClassDef)) and node.name == name:
            return Definition(rel, name, node)
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if any(isinstance(target, ast.Name) and target.id == name for target in targets):
                return Definition(rel, name, node)
    return None


def locate(repo: Repo, rel: Path, node: ast.AST, depth: int = 0) -> Definition | None:
    """The definition behind ``name`` or ``module.name`` as the file ``rel`` writes it, through imports."""
    if depth > _MAX_DEPTH:
        return None
    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
        for path, wanted in import_bindings(repo, rel).get(node.value.id, ()):
            if (
                wanted is None
                and path != rel
                and (found := locate(repo, path, ast.Name(node.attr), depth + 1))
            ):
                return found
        return None
    if not isinstance(node, ast.Name):
        return None
    if found := defined(repo, rel, node.id):
        return found
    for path, wanted in import_bindings(repo, rel).get(node.id, ()):
        # `from .miner import miner` reads as the module miner.py: the name can stand in it.
        name = next(iter(wanted)) if wanted else path.stem
        if path != rel and (found := locate(repo, path, ast.Name(name), depth + 1)):
            return found
    return None
