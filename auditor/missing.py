"""Imports of the repository's own files that are not there: the program cannot start from a clone.

Only what is certain is named: an import that runs when the program starts, is not guarded
against its failure, and asks a package of this repository for a file that it does not hold.
"""

from __future__ import annotations

import ast
import re
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from auditor.dependencies import declared_names, normalized
from auditor.files import Repo, posix
from auditor.imports import catches_import, import_bindings

# Written by a tool when the program is built or installed.
_GENERATED = re.compile(r"(?:_pb2(?:_grpc)?|(?:^|_)version|(?:^|_)generated?)$")


@dataclass(frozen=True)
class Missing:
    path: Path  # the file that imports
    line: int
    module: str


def missing_imports(repo: Repo, start: Path) -> list[Missing]:
    """The missing files of its own that the program needs before it can run."""
    found: list[Missing] = []
    seen = {start}
    waiting = [start]
    for rel in waiting:  # it grows while it is read
        tree = repo.tree(rel)
        names = set()
        for node in _at_start(tree.body if tree is not None else [], run=rel == start):
            found += [Missing(rel, node.lineno, name) for name in _absent(repo, rel, node)]
            names |= {alias.asname or alias.name.split(".")[0] for alias in node.names}
        for name, homes in import_bindings(repo, rel).items():
            for path, _wanted in homes if name in names else ():
                if path not in seen:
                    seen.add(path)
                    waiting.append(path)
    return found


def _at_start(body: list[ast.stmt], run: bool) -> Iterator[ast.Import | ast.ImportFrom]:
    """The imports that run with the file, except those whose failure the file expects."""
    for node in body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            yield node
        elif isinstance(node, ast.If):
            if run and ast.unparse(node.test).startswith("__name__ =="):
                yield from _at_start(node.body, run)
        elif isinstance(node, ast.With):
            if "suppress" not in ast.unparse(node.items[0]):
                yield from _at_start(node.body, run)
        elif isinstance(node, ast.Try):
            if not any(map(catches_import, node.handlers)):
                yield from _at_start(node.body, run)
            yield from _at_start(node.finalbody, run)
        elif isinstance(node, ast.ClassDef):
            yield from _at_start(node.body, run)


def _absent(repo: Repo, rel: Path, node: ast.Import | ast.ImportFrom) -> Iterator[str]:
    if isinstance(node, ast.ImportFrom) and node.level:
        folder = rel.parent
        for _ in range(node.level - 1):
            folder = folder.parent
        if node.module and not _there(repo, folder, node.module.split(".")):
            yield "." * node.level + node.module
        return
    for name in [alias.name for alias in node.names] if isinstance(node, ast.Import) else [node.module or ""]:
        top, *rest = name.split(".")
        if not rest or top in sys.stdlib_module_names or normalized(top) in declared_names(repo):
            continue
        homes = _folders(repo).get(top, ())  # any of them can be the one that Python finds
        if any(repo.abs(home / "__init__.py").exists() for home in homes) and not any(
            _there(repo, home, rest) for home in homes
        ):
            yield name


def _folders(repo: Repo) -> dict[str, list[Path]]:
    """The folders of the repository by their name."""

    def read(repo: Repo) -> dict[str, list[Path]]:
        named: dict[str, list[Path]] = {}
        for folder in {parent for rel in repo.files for parent in rel.parents}:
            named.setdefault(folder.name, []).append(folder)
        return named

    return repo.once("folders by name", read)


def _there(repo: Repo, folder: Path, parts: list[str]) -> bool:
    """Whether the folder holds the module; read from the disk, as the inventory leaves folders out."""
    if _GENERATED.search(parts[-1]):
        return True
    place = repo.abs(folder.joinpath(*parts))
    if place.is_dir() or any(place.parent.glob(f"{parts[-1]}.*")):
        return True
    modules = repo.text(Path(".gitmodules")) or ""
    return any(
        posix(folder.joinpath(*parts)).startswith(path)
        for path in re.findall(r"(?m)^\s*path\s*=\s*(\S+)", modules)
    )
