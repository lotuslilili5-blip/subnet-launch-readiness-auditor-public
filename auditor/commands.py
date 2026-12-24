"""Programs made of commands (click, typer): which functions run for a role.

``@cli.command("validate")``, ``cli.add_command(miner)`` and
``cli.add_typer(mining.app, name="miner")`` say it, often over several files.
The registrations are followed from the program's own object by reading the
syntax trees; nothing is imported or run.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from auditor.files import Repo
from auditor.imports import FUNCTIONS, Definition, call_name, locate
from auditor.launchers import NOT_THE_ROLE, STAND_INS, role_in, words_of

_MAX_DEPTH = 5

Function = tuple[Path, ast.AST]


@dataclass(frozen=True)
class RoleCommand:
    """A command or group for a role, with everything that runs below it."""

    label: str
    path: Path
    line: int
    functions: tuple[Function, ...]
    named: bool  # its name holds the role; else only what the role does ("validate", "mine")


@dataclass(frozen=True)
class _Entry:
    """A command or group that a program knows, under its label."""

    label: str
    path: Path
    line: int
    target: Definition


def role_commands(repo: Repo, rel: Path, name: str | None, role: str) -> list[RoleCommand]:
    """The commands for ``role`` in the program ``name`` of the file ``rel``, those with its name first.

    ``validate`` and ``mine`` count at the program's own level only: ``cli manifest validate``
    checks a manifest.
    """
    found: list[RoleCommand] = []
    seen: set[tuple[Path, str]] = set()

    def visit(program: Definition, depth: int) -> None:
        if (program.path, program.name) in seen or depth > _MAX_DEPTH:
            return
        seen.add((program.path, program.name))
        for entry in _entries(repo, program):
            named = role_in(entry.label) == role
            if (named or (not depth and role_in(entry.label, verbs=True) == role)) and not (
                NOT_THE_ROLE & words_of(entry.label)
            ):
                functions = tuple(_functions(repo, entry.target, depth, set()))
                found.append(RoleCommand(entry.label, entry.path, entry.line, functions, named))
            else:
                visit(entry.target, depth + 1)

    for program in _programs(repo, rel, name):
        visit(program, 0)
    return sorted(found, key=lambda command: not command.named)


def _programs(repo: Repo, rel: Path, name: str | None) -> Iterator[Definition]:
    """The groups that a file starts: the one with this name, or those its main code calls."""
    tree = repo.tree(rel)
    if tree is None:
        return
    start: list[ast.AST] = []
    if name:
        found = locate(repo, rel, ast.Name(name))
        if found is None:
            return
        if _is_program(found.node):
            yield found
            return
        rel, start = found.path, [found.node]
    else:
        start = [n for n in tree.body if isinstance(n, ast.If) or getattr(n, "name", "") == "main"]
    names = {call_name(n.func) for top in start for n in ast.walk(top) if isinstance(n, ast.Call)}
    for called in sorted(names - {name, ""}):
        found = locate(repo, rel, ast.Name(called))
        if found is not None and _is_program(found.node):
            yield found


def _functions(repo: Repo, target: Definition, depth: int, seen: set[tuple[Path, str]]) -> Iterator[Function]:
    """What runs for a command: its function; for a group also the functions of its commands."""
    if (target.path, target.name) in seen or depth > _MAX_DEPTH:
        return
    seen.add((target.path, target.name))
    if isinstance(target.node, FUNCTIONS):
        yield target.path, target.node
    for entry in _entries(repo, target):
        if not STAND_INS & words_of(entry.label):
            yield from _functions(repo, entry.target, depth + 1, seen)


def _entries(repo: Repo, program: Definition) -> list[_Entry]:
    """The commands and groups registered on an object, in its own file."""
    tree = repo.tree(program.path)
    found: list[_Entry] = []
    if tree is None or not _is_program(program.node):
        return found
    for node in tree.body:
        if isinstance(node, FUNCTIONS):
            for decorator in node.decorator_list:
                call = decorator if isinstance(decorator, ast.Call) else None
                method = decorator.func if call else decorator
                if _is_method(method, program.name, {"command", "group"}):
                    label = _label(call) or _spoken(node.name)
                    target = Definition(program.path, node.name, node)
                    found.append(_Entry(label, program.path, decorator.lineno, target))
        elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
            call = node.value
            if _is_method(call.func, program.name, {"add_command", "add_typer"}) and call.args:
                target = locate(repo, program.path, call.args[0])
                if target is None:
                    continue
                own, line, path = _label(call, 1), call.lineno, program.path
                if not own:
                    own, line, path = *_own_label(target), target.path
                found.append(_Entry(own, path, line, target))
    return found


def _own_label(target: Definition) -> tuple[str, int]:
    """The name an object gives itself, with its line: ``@click.group("miner")``, ``Typer(name="miner")``."""
    if isinstance(target.node, FUNCTIONS):
        for decorator in target.node.decorator_list:
            if call_name(decorator) in {"command", "group"}:
                call = decorator if isinstance(decorator, ast.Call) else None
                return _label(call) or _spoken(target.name), decorator.lineno
        return _spoken(target.name), target.node.lineno
    value = getattr(target.node, "value", None)
    return (_label(value) if isinstance(value, ast.Call) else "") or _spoken(target.name), target.node.lineno


def _label(call: ast.Call | None, position: int = 0) -> str:
    if call is None:
        return ""
    values = [kw.value for kw in call.keywords if kw.arg == "name"] or call.args[position : position + 1]
    return next((v.value for v in values if isinstance(v, ast.Constant) and isinstance(v.value, str)), "")


def _spoken(name: str) -> str:
    """The command name that click makes of a function's name."""
    return re.sub(r"_(?:command|cmd|group|grp)$", "", name).replace("_", "-")


def _is_method(node: ast.AST, owner: str, names: set[str]) -> bool:
    return isinstance(node, ast.Attribute) and node.attr in names and getattr(node.value, "id", None) == owner


def _is_program(node: ast.AST) -> bool:
    """Whether commands can be registered on it."""
    if isinstance(node, FUNCTIONS):
        return any(call_name(decorator) == "group" for decorator in node.decorator_list)
    value = getattr(node, "value", None)
    return isinstance(value, ast.Call) and call_name(value) in {"Typer", "Group", "CommandCollection"}
