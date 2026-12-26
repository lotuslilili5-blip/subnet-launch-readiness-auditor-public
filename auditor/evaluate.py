"""What a number or text in the code comes to, read from the syntax trees: nothing is imported or run.

Constants, simple sums, ``__version__.split(".")``, names through imports, attributes that a class sets and small
functions of the repository are followed. Anything else is unknown, and said to be.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass, field
from pathlib import Path

from auditor.files import Repo, beside, vendored
from auditor.imports import FUNCTIONS, call_name, defined, import_bindings
from auditor.testsuite import is_test_path

_DEEP = 40
_LARGEST = 1 << 128
_LONGEST = 1000


class Unknown(Exception):
    """The value cannot be told from the code."""


class Handed(Unknown):
    """The value is an argument of ``function``: its callers decide."""

    def __init__(self, rel: Path, function: ast.AST, name: str) -> None:
        super().__init__()
        self.rel, self.function, self.name = rel, function, name


@dataclass
class Scope:
    """Where an expression stands: its file, the function around it, and the names that are known there."""

    repo: Repo
    rel: Path
    function: ast.AST | None = None
    known: dict[str, object] = field(default_factory=dict)
    depth: int = 0
    # the environment variables, options and fields whose default was taken
    settings: list[str] = field(default_factory=list)

    def inside(
        self, rel: Path, function: ast.AST | None = None, known: dict[str, object] | None = None
    ) -> Scope:
        if self.depth >= _DEEP:
            raise Unknown
        return Scope(self.repo, rel, function, known or {}, self.depth + 1, self.settings)


def value(scope: Scope, node: ast.AST) -> object:
    """An int, a str, or a list of them."""
    if scope.depth >= _DEEP:
        raise Unknown
    found = _value(scope, node)
    if isinstance(found, bool) or found is None:
        raise Unknown
    if isinstance(found, int) and abs(found) >= _LARGEST:
        raise Unknown
    if isinstance(found, (str, list)) and len(found) > _LONGEST:
        raise Unknown
    return found


def _value(scope: Scope, node: ast.AST) -> object:
    if isinstance(node, ast.Constant):
        if isinstance(node.value, (int, str)):
            return node.value
    elif isinstance(node, (ast.Tuple, ast.List)):
        return [value(scope, one) for one in node.elts]
    elif isinstance(node, ast.BinOp):
        return _sum(node.op, value(scope, node.left), value(scope, node.right))
    elif isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Slice):
        return _part(scope, node)
    elif isinstance(node, ast.Subscript):
        row, at = value(scope, node.value), value(scope, node.slice)
        if isinstance(row, (list, str)) and isinstance(at, int) and -len(row) <= at < len(row):
            return row[at]
    elif isinstance(node, (ast.GeneratorExp, ast.ListComp)):
        return _each(scope, node)
    elif isinstance(node, ast.Name):
        return _name(scope, node.id)
    elif isinstance(node, ast.Attribute):
        return _attribute(scope, node)
    elif isinstance(node, ast.Call):
        return _call(scope, node)
    raise Unknown


def _part(scope: Scope, node: ast.Subscript) -> object:
    row = value(scope, node.value)
    ends = [None if one is None else value(scope, one) for one in (node.slice.lower, node.slice.upper)]
    if (
        node.slice.step
        or not isinstance(row, (list, str))
        or any(isinstance(one, (str, list)) for one in ends)
    ):
        raise Unknown
    return row[slice(*ends)]


def _sum(kind: ast.operator, left: object, right: object) -> int | list:
    if isinstance(left, list):
        if isinstance(kind, ast.Add) and isinstance(right, list):
            return left + right
        if isinstance(kind, ast.Mult) and isinstance(right, int) and right * len(left) <= _LONGEST:
            return left * right
        raise Unknown
    if not isinstance(left, int) or not isinstance(right, int):
        raise Unknown
    if isinstance(kind, ast.Add):
        return left + right
    if isinstance(kind, ast.Sub):
        return left - right
    if isinstance(kind, ast.Mult):
        return left * right
    if isinstance(kind, ast.BitOr):
        return left | right
    if isinstance(kind, ast.Pow) and 0 <= right <= 128 and abs(left) <= 1000:
        return left**right
    if isinstance(kind, ast.LShift) and 0 <= right <= 128:
        return left << right
    raise Unknown


def _each(scope: Scope, node: ast.GeneratorExp | ast.ListComp) -> list:
    if len(node.generators) != 1 or node.generators[0].ifs:
        raise Unknown
    loop = node.generators[0]
    row = value(scope, loop.iter)
    if not isinstance(loop.target, ast.Name) or not isinstance(row, list):
        raise Unknown
    inner = [scope.inside(scope.rel, scope.function, {**scope.known, loop.target.id: one}) for one in row]
    return [value(one, node.elt) for one in inner]


def _name(scope: Scope, name: str) -> object:
    if name in scope.known:
        return scope.known[name]
    function = scope.function
    while function is not None:
        written = _written(function, name)
        if len(written) == 1:
            return _assigned(scope.inside(scope.rel, function, scope.known), written[0], name)
        arguments = function.args
        if any(one.arg == name for one in (*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs)):
            raise Handed(scope.rel, function, name)
        if written:
            raise Unknown
        function = around(scope.repo, scope.rel).get(function)
    return _global(scope, scope.rel, name)


def _global(scope: Scope, rel: Path, name: str) -> object:
    """The value of a module's name, there or where the module has it from."""
    tree = scope.repo.tree(rel)
    if tree is None:
        raise Unknown
    written = _written(tree, name)
    if written:
        if len(written) > 1:
            raise Unknown
        return _assigned(scope.inside(rel), written[0], name)
    for path, wanted in import_bindings(scope.repo, rel).get(name, ()):
        if wanted and path != rel:
            for original in wanted:
                try:
                    return _global(scope.inside(path), path, original)
                except Unknown:
                    continue
    raise Unknown


def _written(owner: ast.AST, name: str) -> list[tuple[ast.expr, ast.expr]]:
    """(target, value) of each place in this module or function, and not deeper, that gives the name a value."""
    found: list[tuple[ast.expr, ast.expr]] = []
    waiting = list(getattr(owner, "body", ()))
    while waiting:
        node = waiting.pop(0)
        if isinstance(node, (*FUNCTIONS, ast.ClassDef)):
            continue
        if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None:
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                if any(isinstance(one, ast.Name) and one.id == name for one in _targets(target)):
                    found.append((target, node.value))
        elif isinstance(node, ast.AugAssign) and getattr(node.target, "id", "") == name:
            found += [(node.target, ast.Constant(None))] * 2
        elif isinstance(node, (ast.For, ast.AsyncFor)) and any(
            getattr(one, "id", "") == name for one in _targets(node.target)
        ):
            found += [(node.target, ast.Constant(None))] * 2
        waiting += [
            one for one in ast.iter_child_nodes(node) if isinstance(one, (ast.stmt, ast.ExceptHandler))
        ]
    return found


def around(repo: Repo, rel: Path) -> dict[ast.AST, ast.AST | None]:
    """The function around each function and each call of a file."""
    tree = repo.tree(rel)
    found: dict[ast.AST, ast.AST | None] = {}
    waiting: list[tuple[ast.AST, ast.AST | None]] = [(tree, None)] if tree is not None else []
    while waiting:
        node, function = waiting.pop()
        is_function = isinstance(node, FUNCTIONS)
        if is_function or isinstance(node, (ast.Call, ast.Dict)):
            found[node] = function
        waiting += [(one, node if is_function else function) for one in ast.iter_child_nodes(node)]
    return found


def _targets(target: ast.expr) -> list[ast.expr]:
    return list(target.elts) if isinstance(target, (ast.Tuple, ast.List)) else [target]


def _assigned(scope: Scope, written: tuple[ast.expr, ast.expr], name: str) -> object:
    target, given = written
    if isinstance(target, (ast.Tuple, ast.List)) and isinstance(given, (ast.Tuple, ast.List)):
        pairs = list(zip(target.elts, given.elts))
        if len(target.elts) != len(given.elts) or any(isinstance(one, ast.Starred) for one in given.elts):
            raise Unknown
        return value(scope, next(one for at, one in pairs if getattr(at, "id", "") == name))
    found = value(scope, given)
    if not isinstance(target, (ast.Tuple, ast.List)):
        return found
    if not isinstance(found, list) or len(found) != len(target.elts):
        raise Unknown
    return next(one for one, at in zip(found, target.elts, strict=True) if getattr(at, "id", "") == name)


def _attribute(scope: Scope, node: ast.Attribute) -> object:
    """``module.NAME``, or what the classes of this repository set as ``self.name``."""
    if isinstance(node.value, ast.Name) and node.value.id not in {"self", "cls"}:
        for path, wanted in import_bindings(scope.repo, scope.rel).get(node.value.id, ()):
            if wanted is None:
                try:
                    return _global(scope.inside(path), path, node.attr)
                except Unknown:
                    continue
        option = _option(scope, node.value.id, node.attr)
        if option is not None:
            scope.settings.append(option[0])
            return value(scope, option[1])
    found = {_plain(_member(scope, *one)) for one in _members(scope.repo).get(node.attr, ())}
    if len(found) != 1:
        raise Unknown
    return found.pop()


def _option(scope: Scope, owner: str, name: str) -> tuple[str, ast.expr] | None:
    """An option of the command line with its default, where ``owner`` is what argparse made of it in this file."""
    nodes = scope.repo.nodes(scope.rel)
    parsed = any(
        isinstance(one, ast.Assign)
        and any(getattr(at, "id", "") == owner for target in one.targets for at in _targets(target))
        and isinstance(one.value, ast.Call)
        and call_name(one.value.func) in {"parse_args", "parse_known_args"}
        for one in nodes
    )
    if not parsed:
        return None
    found = []
    for one in nodes:
        if not isinstance(one, ast.Call) or call_name(one.func) != "add_argument":
            continue
        flags = [at.value for at in one.args if isinstance(at, ast.Constant) and isinstance(at.value, str)]
        given = {at.arg: at.value for at in one.keywords}
        flag = next((at for at in flags if at.startswith("--")), flags[0] if flags else "")
        kept = given.get("dest")
        kept = kept.value if isinstance(kept, ast.Constant) else flag.lstrip("-").replace("-", "_")
        if kept == name:
            found.append((flag, given.get("default")))
    if len(found) != 1 or found[0][1] is None:
        raise Unknown
    return found[0]


def _plain(found: object) -> int | str:
    if isinstance(found, (int, str)):
        return found
    raise Unknown


def _member(scope: Scope, rel: Path, function: ast.AST | None, given: ast.expr, field_: str = "") -> object:
    if field_:
        scope.settings.append(field_)
    return value(scope.inside(rel, function), given)


# with the name of a field that whoever makes the object can set
Member = tuple[Path, ast.AST | None, ast.expr, str]


def _members(repo: Repo) -> dict[str, list[Member]]:
    """What the classes of the program set, by name: ``version: int = 3`` in a class, ``self.version = 3``."""
    return repo.once("members", _find_members)


def _find_members(repo: Repo) -> dict[str, list[Member]]:
    found: dict[str, list[Member]] = {}
    for rel in program_files(repo):
        for owner in repo.nodes(rel):
            if not isinstance(owner, ast.ClassDef):
                continue
            fields = _has_fields(owner)
            for node in owner.body:
                if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None:
                    for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                        if isinstance(target, ast.Name):
                            named = (
                                f"{owner.name}.{target.id}"
                                if fields and isinstance(node, ast.AnnAssign)
                                else ""
                            )
                            found.setdefault(target.id, []).append((rel, None, node.value, named))
                elif isinstance(node, FUNCTIONS):
                    for one in ast.walk(node):
                        for target in one.targets if isinstance(one, ast.Assign) else ():
                            if (
                                isinstance(target, ast.Attribute)
                                and getattr(target.value, "id", "") == "self"
                            ):
                                found.setdefault(target.attr, []).append((rel, node, one.value, ""))
    return found


def _has_fields(owner: ast.ClassDef) -> bool:
    """A dataclass, or a model of pydantic: its defaults are only what holds if nobody says otherwise."""
    marks = [one.func if isinstance(one, ast.Call) else one for one in owner.decorator_list]
    return any(call_name(one) in {"dataclass", "define", "frozen"} for one in marks) or any(
        call_name(one) in {"BaseModel", "BaseSettings"} for one in owner.bases
    )


def program_files(repo: Repo) -> list[Path]:
    """The Python files of the program itself: no tests, no copies of other code, no examples beside it."""
    return [rel for rel in repo.py_files() if not (vendored(rel) or is_test_path(rel) or beside(rel))]


def _call(scope: Scope, node: ast.Call) -> object:
    name, given = call_name(node.func), node.args
    owner = node.func.value if isinstance(node.func, ast.Attribute) else None
    if owner is None and name == "len" and len(given) == 1:
        found = value(scope, given[0])
        if isinstance(found, (list, str)):
            return len(found)
    elif owner is None and name in {"int", "str", "list", "tuple"} and len(given) == 1:
        found = value(scope, given[0])
        if name == "int" and isinstance(found, (int, str)):
            try:
                return int(found)
            except ValueError:
                raise Unknown from None
        if name == "str" and isinstance(found, (int, str)):
            return str(found)
        if name in {"list", "tuple"} and isinstance(found, list):
            return found
    elif owner is None and name == "map" and len(given) == 2 and call_name(given[0]) == "int":
        found = value(scope, given[1])
        if isinstance(found, list) and all(str(one).isdecimal() for one in found):
            return [int(one) for one in found]
    elif (name == "get" and call_name(owner) == "environ") or name == "getenv":
        if len(given) == 2 and isinstance(given[0], ast.Constant):
            scope.settings.append(str(given[0].value))
            return value(scope, given[1])
    elif owner is not None and name in {"split", "strip", "lstrip", "replace"} and not node.keywords:
        text, words = value(scope, owner), [value(scope, one) for one in given]
        if (
            isinstance(text, str)
            and all(isinstance(one, (str, int)) for one in words)
            and "" not in words[:1]
        ):
            try:
                return getattr(text, name)(*words)
            except (TypeError, ValueError):
                raise Unknown from None
    elif owner is None and not node.keywords:
        return _own_function(scope, name, given)
    raise Unknown


def _own_function(scope: Scope, name: str, given: list[ast.expr]) -> object:
    """The result of a small function of the repository: assignments and one return."""
    places = [
        scope.rel,
        *(path for path, wanted in import_bindings(scope.repo, scope.rel).get(name, ()) if wanted),
    ]
    for rel in places:
        there = defined(scope.repo, rel, name)
        if there is None or not isinstance(there.node, ast.FunctionDef) or there.node.decorator_list:
            continue
        arguments = [one.arg for one in there.node.args.args]
        if len(arguments) != len(given):
            break
        known = dict(zip(arguments, (value(scope, one) for one in given), strict=True))
        return _run(scope.inside(rel, there.node, known), there.node.body)
    raise Unknown


def _run(scope: Scope, body: list[ast.stmt]) -> object:
    """Assignments one after the other and a return. What only refuses a wrong value is passed over."""
    for one in body:
        if isinstance(one, ast.Return) and one.value is not None:
            return value(scope, one.value)
        if isinstance(one, ast.Assign) and len(one.targets) == 1:
            target, found = one.targets[0], value(scope, one.value)
        elif isinstance(one, ast.AugAssign):
            target, found = one.target, _sum(one.op, value(scope, one.target), value(scope, one.value))
        elif isinstance(one, ast.Expr) or _refuses(one):
            continue
        else:
            raise Unknown
        names = _targets(target)
        values = found if isinstance(target, (ast.Tuple, ast.List)) else [found]
        if not isinstance(values, list) or len(values) != len(names):
            raise Unknown
        if not all(isinstance(at, ast.Name) for at in names):
            raise Unknown
        scope.known.update({at.id: given for at, given in zip(names, values, strict=True)})
    raise Unknown


def _refuses(node: ast.stmt) -> bool:
    return isinstance(node, ast.Assert) or (
        isinstance(node, ast.If) and not node.orelse and all(isinstance(one, ast.Raise) for one in node.body)
    )
