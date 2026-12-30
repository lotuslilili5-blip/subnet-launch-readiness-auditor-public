"""What one version of a Python file says about rewards, settings and powers. Nothing is run."""

from __future__ import annotations

import ast
import hashlib
import re
from typing import Iterator, NamedTuple
from urllib.parse import urlsplit

from auditor.weights import weight_setting

MONEY, RULES, POWERS, RUNNING = "money", "rules", "powers", "running"
REST = "other lines()"  # of a file, where nothing else tells what changed in it
CODE = "code"  # a function that says nothing about rewards: it is named, not judged
SETTING = "setting"  # a fixed value that says nothing about rewards: it counts when it changes
NEEDED = "must be set"

_MONEY = re.compile(
    r"(?i)(?:^|[^a-z])(?:weights?|rewards?|scor(?:e|es|er|ing)|incentives?|emissions?|burn(?:ed|s|ing)?|recycl\w*|"
    r"penalt(?:y|ies)|pay|paid|payments?|floors?|ranks?|winners?|shares?|fractions?|payouts?|prizes?|slash\w*|stakes?|decay|multipliers?|"
    r"bonus|thresholds?|cutoff|caps?)(?=$|[^a-z])"
)
_RULES = re.compile(
    r"(?i)(?:^|[^a-z])(?:check(?!out|point|sum)\w*|valid(?:ate\w*|ation|ity)?|verif\w*|filter\w*|gat(?:es?|ing)|dedup\w*|duplicat\w*|"
    r"admi(?:t\w*|ssion)|eligib\w*|limit\w*|reject\w*|accept\w*|allow\w*|ban(?:s|ned)?|(?:dis)?qualif\w*|exempt\w*|"
    r"cooldown|plagiar\w*|similar\w*|judg\w*|grad(?:es?|er|ing)|evaluat\w*)(?=$|[^a-z])"
)
_COMMANDS = {"system", "popen", "Popen", "run", "call", "check_call", "check_output", 
             "execv", "execvp", "spawnl"}  # fmt: skip
_COLDKEY = re.compile(
    r"(?i)wallet\w*(?:\(.*\))?\.(?:get_)?coldkey$|\.(?:unlock_coldkey|coldkey_file)$", re.S
)  # not neuron.coldkey, which is a public address
_HOST = re.compile(r"(?!example\.)[a-z0-9][a-z0-9.-]*\.(?:[a-z]{2,}|\d+)|[0-9a-f:]*:[0-9a-f:]+")
_LOCAL = re.compile(r"^(?:localhost|0\.0\.0\.0|127\.|10\.|192\.168\.|\[?::1)|^[^.]*$")


_LABEL = re.compile(
    r"(?i)version|__|(?:^|[_.])(?:build|git|sha|commit|date|author|revision|description|help|doc)(?=$|_)"
)


class Fact(NamedTuple):
    topic: str
    what: str
    value: str | None  # None: there is nothing to compare, only that it is there
    line: int


def label(name: str) -> bool:
    """A name that only says which build this is. The key that weights are signed with is none of these."""
    return bool(_LABEL.search(name)) and not re.search(r"(?i)version_?key|spec_?version|(?:^|[.])checkpoint_init_version$", name)


def about_money(name: str) -> bool:
    """`PAID_RANKS` and `paidRanks` read as words."""
    return bool(_MONEY.search(_words(name)))


def about_rules(name: str) -> bool:
    """`check_rate_limit`, `Admission.run`: it decides whether somebody's work counts at all."""
    return bool(_RULES.search(_words(name)))


def _words(name: str) -> str:
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name).replace("_", " ")


def scoring_file(path: str) -> bool:
    """`reward.py`, or any file in a folder `scoring`."""
    return any(about_money(part) for part in _place(path))


def _place(path: str) -> list[str]:
    """The file and the folder it lies in."""
    return [part.removesuffix(".py") for part in path.split("/")[-2:]]


def facts(tree: ast.Module, path: str) -> list[Fact]:
    """Every fact of a file, in the order of its lines."""
    found = [*_values(tree, path), *_settings(tree), *_powers(tree), *_functions(tree, path), *_fields(tree)]
    if tree.body:
        found.append(Fact(CODE, REST, _rest(tree), 1))  # the last one, for it takes the descriptions out
    return sorted(found, key=lambda one: (one.line, one.topic, one.what))


def _values(tree: ast.Module, path: str) -> Iterator[Fact]:
    """Fixed values with a name: constants, fields of classes, defaults of parameters."""
    whole_file = scoring_file(path)

    def fact(name: str, value: ast.expr, line: int) -> Iterator[Fact]:
        if isinstance(value, ast.Dict):
            for key, inner in zip(value.keys, value.values):
                if isinstance(key, ast.Constant):
                    yield from fact(f"{name}[{key.value!r}]", inner, inner.lineno)
        elif _fixed(value) and not label(name):
            text = ast.unparse(value)
            money = about_money(name) and amount(text) or whole_file and _number(value)
            yield Fact(MONEY if money else SETTING, name, text, line)

    def body(statements: list[ast.stmt], within: str) -> Iterator[Fact]:
        for one in statements:
            if isinstance(one, ast.Assign) and len(one.targets) == 1 and isinstance(one.targets[0], ast.Name):
                yield from fact(within + one.targets[0].id, one.value, one.lineno)
            elif isinstance(one, ast.AnnAssign) and one.value and isinstance(one.target, ast.Name):
                yield from fact(within + one.target.id, one.value, one.lineno)
            elif isinstance(one, ast.ClassDef):
                yield from body(one.body, f"{within}{one.name}.")
            elif isinstance(one, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for name, value in _defaults(one.args):
                    yield from fact(f"{within}{one.name}({name}=)", value, value.lineno)

    yield from body(tree.body, "")


def _defaults(args: ast.arguments) -> Iterator[tuple[str, ast.expr]]:
    positional = [*args.posonlyargs, *args.args]
    given = zip(positional[len(positional) - len(args.defaults) :], args.defaults)
    for arg, value in [*given, *zip(args.kwonlyargs, args.kw_defaults)]:
        if value is not None:
            yield arg.arg, value


def _fixed(value: ast.expr) -> bool:
    """A value that can be read off: numbers, texts, switches, and sums or lists of them."""
    if isinstance(value, (ast.Tuple, ast.List, ast.Set)):
        return all(_fixed(one) for one in value.elts)
    if isinstance(value, ast.BinOp):
        return _fixed(value.left) and _fixed(value.right)
    if isinstance(value, ast.UnaryOp):
        return _fixed(value.operand)
    return isinstance(value, ast.Constant) and value.value is not Ellipsis


def _number(value: ast.expr) -> bool:
    return not any(isinstance(one, ast.Constant) and isinstance(one.value, str) for one in ast.walk(value))


def amount(text: str) -> bool:
    """A number, a switch, nothing yet, or a list of them; also where it is written as a text."""
    return not re.search(
        r"[A-Za-z]", re.sub(r"\b(?:[Tt]rue|[Ff]alse|None|null|on|off|yes|no|e)\b|\de-?\d", "", text)
    )


def _fields(tree: ast.Module) -> Iterator[Fact]:
    """The fields of a settings class, which takes them from the surroundings; an alias is the name there."""
    for owner in (one for one in ast.walk(tree) if isinstance(one, ast.ClassDef)):
        if not any("Settings" in ast.unparse(base) for base in owner.bases):
            continue
        for one in owner.body:
            if not isinstance(one, ast.AnnAssign) or not isinstance(one.target, ast.Name):
                continue
            name, value = f"{owner.name}.{one.target.id}", NEEDED
            if isinstance(one.value, ast.Call):
                other = _keyword(one.value, "validation_alias") or _keyword(one.value, "alias")
                if isinstance(other, ast.Constant) and isinstance(other.value, str):
                    name = other.value
                given = one.value.args[0] if one.value.args else _keyword(one.value, "default")
                given = given or _keyword(one.value, "default_factory")
                if given is not None and ast.unparse(given) not in ("...", "Ellipsis"):
                    value = ast.unparse(given)
            elif one.value is not None:
                continue  # _values tells of it
            yield Fact(MONEY if about_money(name) else RUNNING, name, value, one.lineno)


def _settings(tree: ast.Module) -> Iterator[Fact]:
    """What the program takes from its surroundings, and what it does when nobody says anything."""
    for node in ast.walk(tree):
        name = value = None
        if isinstance(node, ast.Call):
            called = ast.unparse(node.func)
            first = node.args[0] if node.args else None
            if isinstance(first, ast.Constant) and isinstance(first.value, str):
                if re.search(r"(?:^|\.)(?:getenv|environ\.get)$", called):
                    name = first.value
                    given = node.args[1] if len(node.args) > 1 else _keyword(node, "default")
                    value = ast.unparse(given) if given is not None else None
                elif called.endswith("add_argument") and first.value.startswith("-"):
                    name = next(
                        (one.value for one in node.args if isinstance(one, ast.Constant)
                         and str(one.value).startswith("--")), first.value)  # fmt: skip
                    needed, given = _keyword(node, "required"), _keyword(node, "default")
                    if isinstance(needed, ast.Constant) and needed.value is True:
                        value = NEEDED
                    elif given is not None:
                        value = ast.unparse(given)
        elif isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Load):
            if re.search(r"(?:^|\.)environ$", ast.unparse(node.value)) and isinstance(
                node.slice, ast.Constant
            ):
                name, value = str(node.slice.value), NEEDED
        if name is not None:
            yield Fact(MONEY if about_money(name) else RUNNING, name, value, node.lineno)


def _keyword(node: ast.Call, name: str) -> ast.expr | None:
    return next((one.value for one in node.keywords if one.arg == name), None)


def _powers(tree: ast.Module) -> Iterator[Fact]:
    said = {id(one.value) for one in ast.walk(tree) if isinstance(one, ast.Expr)}  # descriptions
    for node in ast.walk(tree):
        if id(node) in said and isinstance(node, ast.Constant):
            continue
        what = None
        if isinstance(node, ast.Attribute) and "coldkey" in node.attr and _COLDKEY.search(ast.unparse(node)):
            what = "reads the coldkey"
        elif isinstance(node, ast.Call):
            called = ast.unparse(node.func)
            owner, _, last = called.rpartition(".")
            if called in ("eval", "exec"):
                what = "runs text as code"
            elif (
                last in _COMMANDS
                and owner in ("os", "subprocess")
                or last.startswith("create_subprocess")
                or called == "Popen"
            ):
                command = node.args[0] if node.args else None
                what = f"starts a program: {_program(command)}"
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and "://" in node.value:
            for address in re.findall(r"\b(?:https?|wss?)://[^\s\"'<>{}]+", node.value):
                if (host := _host(address)) and not _LOCAL.search(host):
                    yield Fact(POWERS, f"talks to {host}", None, node.lineno)
        if what:
            yield Fact(POWERS, what, None, node.lineno)


def _program(command: ast.expr | None) -> str:
    if isinstance(command, (ast.List, ast.Tuple)) and command.elts:
        command = command.elts[0]
    if isinstance(command, ast.Constant) and isinstance(command.value, str) and command.value.split():
        return command.value.split()[0][:60]
    return "one that is chosen while it runs"


def _host(address: str) -> str | None:
    try:
        host = urlsplit(address).hostname or ""
        return host if _HOST.fullmatch(host) else None
    except ValueError:
        return None


def _functions(tree: ast.Module, path: str) -> Iterator[Fact]:
    """Every function by what it does. Those that speak of rewards or set weights are about money."""

    money, rules = scoring_file(path), any(about_rules(part) for part in _place(path))

    def body(statements: list[ast.stmt], within: str) -> Iterator[Fact]:
        for one in statements:
            if isinstance(one, ast.ClassDef):
                yield from body(one.body, f"{within}{one.name}.")
            elif isinstance(one, (ast.FunctionDef, ast.AsyncFunctionDef)):
                name = f"{within}{one.name}"
                if money or about_money(one.name) or any(weight_setting(node) for node in ast.walk(one)):
                    topic = MONEY
                else:
                    topic = RULES if rules or about_rules(name) else CODE
                yield Fact(topic, f"{name}()", _meaning(one), one.lineno)

    yield from body(tree.body, "")
    if start := [ast.dump(one) for one in tree.body if _acts(one)]:
        yield Fact(CODE, "its start()", "".join(start), 1)


def _rest(tree: ast.Module) -> str:
    """The whole file without its descriptions, as one sum."""
    for one in ast.walk(tree):
        if (
            isinstance(one, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
            and ast.get_docstring(one, False) is not None
        ):
            one.body = one.body[1:]
    return hashlib.sha256(ast.dump(tree).encode()).hexdigest()


def _acts(statement: ast.stmt) -> bool:
    """Whether it does something when the file is loaded, and no other fact tells of it."""
    if isinstance(
        statement, (ast.Import, ast.ImportFrom, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
    ):
        return False
    if isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Constant):
        return False
    value = statement.value if isinstance(statement, (ast.Assign, ast.AnnAssign)) else None
    return value is None or not _fixed(value)


def _meaning(function: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    """The code without its place, comments and description, so that only a real change differs."""
    statements = function.body
    first = statements[0]
    if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
        statements = statements[1:]
    return ast.dump(function.args) + "".join(ast.dump(one) for one in statements)
