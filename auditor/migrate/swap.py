"""Let a file take bittensor 10's names from the adapter: only its import statements change.

Every planned file is compiled and scanned again. It stays as it is, with the reason, unless
nothing but imports changed, each name is bound in the same scope as before, every import finds
its copy of the adapter, and no finding came up that was not there. Nothing here writes to disk.
"""

from __future__ import annotations

import ast
import re
import sys
import warnings
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass

from . import adapter
from .adapted import Copies
from .edits import Edit, Source, apply_edits
from .notes import V10_ONLY_PACKAGES, type_checking
from .placement import Home
from .rewrite import NOT_UTF8, Change, FilePlan
from .scan import Finding, Sdk, SourceScan, _identity, scan_source

NOTHING = "it takes none of the names that the adapter has"
STAR = "a star import hides which names of bittensor it uses"
NEWER = "it uses {name} (line {line}), which only bittensor 11 has, so at least part of it is written for 11"
COMMENT = "the import on line {line} has to be split, and a comment inside it would be lost"
LATE = "sys.path is right only below line {after}, and the import on line {line} cannot be moved there"
NEEDED = "sys.path is right only below line {after}, and {name} is used before that, on line {line}"
FAILED = "the changed file failed the safety check: {detail}"

_SDK = ("bittensor", "bittensor_wallet")
_BROUGHT = ("pydantic", "yaml")  # packages that bittensor 11 brings as well
_PACKAGES = (*_SDK, "async_substrate_interface")
_MENTIONS = re.compile(r"\b(?:bittensor|bittensor_wallet|async_substrate_interface)\b")
_FROM = re.compile(r"from(?:\s|\\)+([\w.]+(?:(?:\s|\\)*\.(?:\s|\\)*\w+)*)")
_REST = re.compile(r"[ \t\f]*(?:#[^\r\n]*)?(?:\r\n|\r|\n)?\Z")
_WIDTH = 100


@dataclass(frozen=True)
class Swap:
    plan: FilePlan  # ``applied`` are the findings that are gone, ``changes`` the import statements
    reason: str = ""  # why the file stays as it is
    after: SourceScan | None = None  # what the scan finds in the changed file


class _Left(Exception):
    """The file stays as it is; the text says why."""


@dataclass(frozen=True)
class _Statement:
    node: ast.Import | ast.ImportFrom
    taken: tuple[tuple[str, str], ...]  # (name in the adapter, name in the file); "" is the adapter itself
    direct: tuple[str, ...]  # imports of what bittensor itself only imported
    kept: tuple[ast.alias, ...]


def carried(sdk: Sdk, path: str) -> str | None:
    """The name under which the adapter has the object bittensor 10 has at ``path``; "" for the SDK itself."""
    if path in (*_SDK, "bittensor_wallet.bittensor_wallet"):
        return ""
    top, name = path.partition(".")[0], path.rpartition(".")[2]
    found = path
    if top == "bittensor":
        symbol = sdk.r10(path)
        if symbol is None:
            return name if path == f"bittensor.{name}" and name in adapter.old_names() else None
        if symbol.kind == "module":
            module = adapter.resolve([name])
            return name if module is not None and (module.kind, module.qualname) == ("module", path) else None
        found = _identity(symbol)
    home = adapter.name_table().get(name)
    if home is None or top not in _PACKAGES:
        return None
    if home.startswith("bittensor."):
        defined = sdk.r10(f"{home}.{name}")
        return name if defined is not None and _identity(defined) == found else None
    # what other packages define; bittensor_wallet has its classes under two paths
    same = home.partition(".")[0] == found.partition(".")[0] and found.rpartition(".")[2] == name
    return name if same else None


def swap_imports(sdk: Sdk, rel: str, data: bytes, home: Home, copies: Copies, before: SourceScan) -> Swap:
    """Let the file ``rel`` import the adapter from ``home``.

    ``before`` is the scan of the file as it is, ``copies`` are those that will be there.
    """
    left = FilePlan(rel, data, None, (), (), (), ())
    try:
        source = Source.from_bytes(data)
    except UnicodeDecodeError:
        return Swap(left, NOT_UTF8)
    reason = why_not(sdk, before, source.text)
    if reason:
        return Swap(left, reason)
    tree = _parse(source.text)
    try:
        statements = _sdk_imports(sdk, tree)
        edits, changes = _Writer(source, tree, home).write(statements)
        text = apply_edits(source.text, edits)
        after = scan_source(sdk, rel, text, copies)
        problem = _problem(tree, text, before, after)
        if problem:
            raise _Left(FAILED.format(detail=problem))
    except _Left as reason:
        return Swap(left, str(reason))
    gone = _gone(tree, before.findings, _parse(text), after.findings)
    return Swap(FilePlan(rel, data, source.to_bytes(text), gone, changes, (), ()), after=after)


def why_not(sdk: Sdk, scan: SourceScan, text: str) -> str:
    """Why a file cannot take its names from the adapter, wherever that is; "" when nothing is against it."""
    if scan.problem is not None:
        return "it does not parse"
    if not _MENTIONS.search(text):
        return NOTHING
    try:
        if not _sdk_imports(sdk, _parse(text)):
            return NOTHING
    except _Left as reason:
        return str(reason)
    if scan.newer:
        name, line = min(scan.newer.items(), key=lambda item: item[1])
        return NEWER.format(name=name, line=line)
    return ""


def _sdk_imports(sdk: Sdk, tree: ast.Module) -> list[_Statement]:
    """The import statements that take something the adapter has; raises when a star import hides that."""
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            wanted = [
                (alias, alias.name, alias.asname or alias.name.partition(".")[0]) for alias in node.names
            ]
        elif isinstance(node, ast.ImportFrom) and not node.level and node.module:
            if node.module.partition(".")[0] not in _PACKAGES:
                continue
            if node.names[0].name == "*":
                raise _Left(STAR)
            wanted = [
                (alias, f"{node.module}.{alias.name}", alias.asname or alias.name) for alias in node.names
            ]
        else:
            continue
        taken, direct, kept = [], [], []
        for alias, path, local in wanted:
            whole = isinstance(node, ast.Import) and not alias.asname and path.partition(".")[0] in _SDK
            name = "" if whole else carried(sdk, path)
            if (
                name == ""
                and path.startswith("bittensor_wallet")
                and not _reads_only_carried(sdk, tree, local)
            ):
                name = None
            elsewhere = (
                _elsewhere(sdk, path, local) if name is None and isinstance(node, ast.ImportFrom) else ""
            )
            if name is not None:
                taken.append((name, local))
            elif elsewhere:
                direct.append(elsewhere)
            else:
                kept.append(alias)
        if taken or direct:
            found.append(_Statement(node, tuple(taken), tuple(direct), tuple(kept)))
    return sorted(found, key=lambda one: (one.node.lineno, one.node.col_offset))


def _elsewhere(sdk: Sdk, path: str, local: str) -> str:
    """The import of a name that bittensor 10 itself imports from another package; "" when that is not sure to work."""
    symbol = sdk.r10(path)
    if symbol is None or symbol.kind != "external" or not symbol.target:
        return ""
    module, _, name = symbol.target.rpartition(".")
    if symbol.target.partition(".")[0] not in {*sys.stdlib_module_names, *V10_ONLY_PACKAGES, *_BROUGHT}:
        return ""
    return f"from {module} import {_aliased(name, local)}" if module else f"import {_aliased(name, local)}"


def _reads_only_carried(sdk: Sdk, tree: ast.Module, local: str) -> bool:
    """Whether every use of ``import bittensor_wallet`` is a name the adapter has at its top."""
    names = {node for node in ast.walk(tree) if isinstance(node, ast.Name) and node.id == local}
    good = {
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute) and carried(sdk, f"bittensor_wallet.{node.attr}") is not None
    }
    return names <= good


# --------------------------------------------------------------------------
# the new text
# --------------------------------------------------------------------------


class _Writer:
    def __init__(self, source: Source, tree: ast.Module, home: Home) -> None:
        self.source = source
        self.tree = tree
        self.home = home
        self.changes: list[Change] = []

    def write(self, statements: Iterable[_Statement]) -> tuple[list[Edit], tuple[Change, ...]]:
        edits, moved = [], []
        for statement in statements:
            node = statement.node
            start, end = self._span(node)
            new = self._new(statement, start, end)
            note = ""
            if self._too_early(node):
                self._check_move(statement)
                first, last = self.source.line_start(node.lineno), self.source.line_end(node.end_lineno or 0)
                moved.append(new + self.source.text[end:last])
                edits.append(Edit(first, last, ""))
                note = f"moved below line {self.home.after}, where sys.path is set"
            else:
                edits.append(Edit(start, end, new))
            self.changes.append(Change("", node.lineno, self.source.text[start:end], new, note))
        if moved:
            edits.append(self._insertion("".join(moved)))
        return edits, tuple(self.changes)

    def _span(self, node: ast.stmt) -> tuple[int, int]:
        end_line, end_col = node.end_lineno or node.lineno, node.end_col_offset or 0
        return self.source.offset(node.lineno, node.col_offset), self.source.offset(end_line, end_col)

    def _new(self, statement: _Statement, start: int, end: int) -> str:
        node, old = statement.node, self.source.text[start:end]
        names = [_aliased(name, local) for name, local in statement.taken if name]
        if isinstance(node, ast.ImportFrom) and len(names) == len(node.names):
            module = _FROM.match(old)
            if module is None:
                raise _Left(FAILED.format(detail=f"the import on line {node.lineno} was not understood"))
            return old[: module.start(1)] + self.home.module + old[module.end(1) :]
        if "#" in old:
            raise _Left(COMMENT.format(line=node.lineno))
        indent = self._indent(start, end)
        width = _WIDTH - len(indent or "")
        parts = [self.home.whole(local) for name, local in statement.taken if not name]
        if names:
            parts.append(_from(self.home.module, names, width if indent is not None else 0))
        parts += statement.direct
        if statement.kept:
            kept = [_aliased(alias.name, alias.asname) for alias in statement.kept]
            parts.append(
                _from(node.module or "", kept, width if indent is not None else 0)
                if isinstance(node, ast.ImportFrom)
                else f"import {', '.join(kept)}"
            )
        if indent is None:
            return "; ".join(parts)
        return "\n".join(parts).replace("\n", self.source.newline + indent)

    def _indent(self, start: int, end: int) -> str | None:
        """What stands before a statement that has its lines for itself; None when it shares them."""
        text = self.source.text
        first = max(line for line in self.source.line_starts if line <= start)
        last = min((line for line in self.source.line_starts if line >= end), default=len(text))
        before = text[first:start]
        return before if not before.strip() and _REST.match(text[end:last]) else None

    # -- moving an import below a change of sys.path ------------------------------

    def _too_early(self, node: ast.stmt) -> bool:
        """Whether the statement runs before sys.path is right."""
        return node.lineno <= self.home.after and any(node is one for one in _runs_first(self.tree))

    def _check_move(self, statement: _Statement) -> None:
        node, after = statement.node, self.home.after
        if node not in self.tree.body or self._indent(*self._span(node)) is None:
            raise _Left(LATE.format(after=after, line=node.lineno))
        names = {local for _name, local in statement.taken} | {
            alias.asname or alias.name.partition(".")[0] for alias in statement.kept
        }
        functions = {
            one.name
            for one in self.tree.body
            if isinstance(one, (ast.FunctionDef, ast.AsyncFunctionDef)) and _named(ast.walk(one), names)
        }
        for one in self.tree.body:
            if node.lineno < one.lineno <= after:
                running = list(_running(one))
                calls = [call.func for call in running if isinstance(call, ast.Call)]
                used = _named(running, names) or _named(calls, functions)
                if used is not None:
                    raise _Left(NEEDED.format(after=after, name=used.id, line=used.lineno))

    def _insertion(self, moved: str) -> Edit:
        place = self.source.line_end(self.home.after)
        text = self.source.text
        if place == len(text) and not text.endswith(("\n", "\r")):
            moved = self.source.newline + moved.removesuffix(self.source.newline)
        return Edit(place, place, moved)


def _aliased(name: str, local: str | None) -> str:
    return name if local is None or local == name else f"{name} as {local}"


def _from(module: str, names: list[str], width: int) -> str:
    """A ``from`` import, over several lines when it is wider than ``width`` (0: never)."""
    line = f"from {module} import {', '.join(names)}"
    if not width or len(line) <= width:
        return line
    return "\n".join([f"from {module} import (", *(f"    {name}," for name in names), ")"])


def _named(nodes: Iterable[ast.AST], names: set[str]) -> ast.Name | None:
    return next((node for node in nodes if isinstance(node, ast.Name) and node.id in names), None)


def _runs_first(tree: ast.AST) -> Iterator[ast.stmt]:
    """The statements that run while the file is loaded: not those in functions, or for type checkers only."""
    for child in (
        tree.orelse if isinstance(tree, ast.If) and type_checking(tree.test) else ast.iter_child_nodes(tree)
    ):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            continue
        if isinstance(child, ast.stmt):
            yield child
        yield from _runs_first(child)


def _running(node: ast.AST) -> Iterator[ast.AST]:
    """The nodes that are evaluated when a statement runs: of a function, all but its body."""
    yield node
    for name, value in ast.iter_fields(node):
        if name == "body" and isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for child in value if isinstance(value, list) else [value]:
            if isinstance(child, ast.AST):
                yield from _running(child)


# --------------------------------------------------------------------------
# the proof
# --------------------------------------------------------------------------


def _parse(text: str) -> ast.Module:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return ast.parse(text)


def _problem(tree: ast.Module, text: str, before: SourceScan, after: SourceScan) -> str:
    """Why the changed text is not safe; "" when it is."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            compile(text, "swapped", "exec", dont_inherit=True)
        changed = _parse(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError) as error:
        return f"it does not compile ({type(error).__name__})"
    if after.problems:
        return after.problems[0].message
    if Counter(_bound(tree)) != Counter(_bound(changed)):
        return "an import binds another name than before"
    if not _same(tree, changed):
        return "more than its imports changed"
    new = _gone(changed, after.findings, tree, before.findings)
    return f"line {new[0].line} would have a new finding: {new[0].message}" if new else ""


def _bound(node: ast.AST, scope: tuple[str, ...] = ()) -> Iterator[tuple[tuple[str, ...], str]]:
    """Every name an import binds, with the functions and classes around it."""
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.Import, ast.ImportFrom)):
            for alias in child.names:
                plain = alias.name.partition(".")[0] if isinstance(child, ast.Import) else alias.name
                yield scope, alias.asname or plain
        else:
            yield from _bound(child, (*scope, child.name) if hasattr(child, "name") else scope)


def _same(one: object, two: object) -> bool:
    """Whether two syntax trees are equal apart from their import statements."""
    if type(one) is not type(two):
        return False
    if isinstance(one, ast.AST):
        return all(_same(getattr(one, name, None), getattr(two, name, None)) for name in one._fields)
    if isinstance(one, list) and isinstance(two, list):
        first, second = (
            [node for node in nodes if not isinstance(node, (ast.Import, ast.ImportFrom))]
            for nodes in (one, two)
        )
        return len(first) == len(second) and all(map(_same, first, second))
    return one == two


def _places(tree: ast.Module, findings: Iterable[Finding]) -> Counter[tuple[str, int]]:
    """Where the findings are, by the text of their line; those on imports, which change, only by number."""
    lines = {line for line, _end in _import_lines(tree)}
    return Counter(
        ("import", 0) if finding.line in lines else (finding.code, finding.col) for finding in findings
    )


def _import_lines(tree: ast.Module) -> Iterator[tuple[int, int]]:
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            for line in range(node.lineno, (node.end_lineno or node.lineno) + 1):
                yield line, node.end_lineno or node.lineno


def _gone(
    old: ast.Module, before: Iterable[Finding], new: ast.Module, after: Iterable[Finding]
) -> tuple[Finding, ...]:
    """The findings of ``before``, in the tree ``old``, that are not among ``after``, in the tree ``new``."""
    left = _places(new, after)
    lines = {line for line, _end in _import_lines(old)}
    gone = []
    for finding in before:
        key = ("import", 0) if finding.line in lines else (finding.code, finding.col)
        if left[key]:
            left[key] -= 1
        else:
            gone.append(finding)
    return tuple(gone)
