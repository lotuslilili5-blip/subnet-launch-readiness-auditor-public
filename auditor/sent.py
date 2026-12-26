"""What the code tells the chain when it sets weights: the version key and the mechanism of each such call."""

from __future__ import annotations

import ast
import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from auditor.evaluate import Handed, Scope, Unknown, around, program_files, value
from auditor.files import Repo, posix
from auditor.imports import call_name
from auditor.migrate.deps import find_locks, find_pins
from auditor.migrate.notes import V10_VERSION_KEY
from auditor.weights import WEIGHT_WORDS

NUMBER = "number"  # the value stands in the code
CHAIN = "chain"  # the code asks the chain for it
LEFT_OUT = "left out"  # the package fills in its own
UNKNOWN = "unknown"

_READS_CHAIN = re.compile(r"\bWeightsVersionKey\b|\bweights_version(?:_key)?\b")
_CLIENT = re.compile(r"(?i)(?:^|_)(?:subtensor|substrate|sub|st)$")
_SETS = re.compile(r"(?:set|commit)(?:_mechanism)?_weights")
_INTENTS = {"SetWeights": 4, "CommitWeights": 4}  # with the position of version_key
_MECHANISM = ("mechid", "mechanism_id")
_EXACT = re.compile(r"\s*={2,3}\s*(\d+)\.(\d+)\.(\d+)\s*")


@dataclass(frozen=True)
class Sent:
    """One call that sets weights, with the version key that it sends."""

    path: str
    line: int
    kind: str
    key: int | None
    code: str  # how the code writes the key
    settings: tuple[str, ...] = ()  # environment variables that can change it
    mechanism: int | None = 0  # None: not told


def sent_keys(repo: Repo) -> tuple[Sent, ...]:
    """Every call of the program that sets weights on the chain, as far as it can be read."""
    found, handed = [], []
    for rel in program_files(repo):
        text = repo.text(rel)
        if text and ("version_key" in text or WEIGHT_WORDS.search(text)):
            for one, passed_on in _in_file(repo, rel):
                (handed if passed_on else found).append(one)
    # a function that only passes its argument on is judged where it is called
    return tuple(sorted(set(found or handed), key=lambda one: (one.path, one.line, one.mechanism is None)))


def _in_file(repo: Repo, rel: Path) -> Iterator[tuple[Sent, bool]]:
    for node, function in around(repo, rel).items():
        if isinstance(node, ast.Call):
            named = {one.arg: one.value for one in node.keywords if one.arg}
            open_ended = any(one.arg is None for one in node.keywords)
        elif isinstance(node, ast.Dict):  # the arguments of an extrinsic by name
            named = {
                one.value: at for one, at in zip(node.keys, node.values) if isinstance(one, ast.Constant)
            }
            if not {"version_key", "netuid"} <= named.keys():
                continue
            open_ended = False
        else:
            continue
        key = named.get("version_key")
        if isinstance(node, ast.Call):
            name = call_name(node.func)
            if key is None and name in _INTENTS and len(node.args) > _INTENTS[name]:
                key = node.args[_INTENTS[name]]
            if key is None and not _by_the_package(node, name):
                continue
        scope = Scope(repo, rel, function)
        mechanism = _mechanism(scope, named)
        place = (posix(rel), node.lineno)
        if key is None:
            kind = UNKNOWN if open_ended else LEFT_OUT
            number = None if open_ended else _default(repo, call_name(node.func), node)
            yield Sent(*place, kind, number, "", (), mechanism), False
            continue
        code = " ".join(ast.unparse(key).split())[:80]
        try:
            number = value(scope, key)
            if not isinstance(number, int) or number < 0:
                raise Unknown
            yield Sent(*place, NUMBER, number, code, tuple(scope.settings), mechanism), False
        except Handed as argument:
            yield Sent(*place, UNKNOWN, None, code, (), mechanism), True
            for path, line, number, said, settings in _callers(repo, argument.function, argument.name):
                kind = UNKNOWN if number is None else NUMBER
                yield Sent(path, line, kind, number, said, settings, mechanism), number is None
        except Unknown:
            kind = CHAIN if _asks_the_chain(scope, key) else UNKNOWN
            yield Sent(*place, kind, None, code, (), mechanism), False


def _callers(
    repo: Repo, function: ast.AST, name: str
) -> list[tuple[str, int, int | None, str, tuple[str, ...]]]:
    """What the program's own calls of this function give for its argument ``name``."""
    arguments = [one.arg for one in (*function.args.posonlyargs, *function.args.args)]
    if arguments[:1] in (["self"], ["cls"]):
        arguments = arguments[1:]
    name_of_call = function.name
    if name_of_call == "__init__":
        name_of_call = _class_of(repo, function)
    found = []
    for rel in program_files(repo):
        text = repo.text(rel)
        if not text or not name_of_call or name_of_call not in text:
            continue
        for call, inner in around(repo, rel).items():
            if not isinstance(call, ast.Call) or call_name(call.func) != name_of_call:
                continue
            given = next((one.value for one in call.keywords if one.arg == name), None)
            if given is None and name in arguments and len(call.args) > arguments.index(name):
                given = call.args[arguments.index(name)]
            if given is None:
                continue
            scope = Scope(repo, rel, inner)
            try:
                number = value(scope, given)
            except Unknown:
                number = None
            number = number if isinstance(number, int) and number >= 0 else None
            code = " ".join(ast.unparse(given).split())[:80]
            found.append((posix(rel), call.lineno, number, code, tuple(scope.settings)))
    return found


def _class_of(repo: Repo, function: ast.AST) -> str:
    for rel in program_files(repo):
        for node in repo.nodes(rel):
            if isinstance(node, ast.ClassDef) and function in node.body:
                return node.name
    return ""


def _by_the_package(node: ast.Call, name: str) -> bool:
    """Whether bittensor itself is called, so that a key that is left out is the package's."""
    if name in _INTENTS:
        return True
    if not _SETS.fullmatch(name) or not isinstance(node.func, ast.Attribute):
        return False
    owner = call_name(node.func.value)
    return bool(_CLIENT.search(owner)) or owner in {"bt", "bittensor"}


def _default(repo: Repo, name: str, node: ast.Call) -> int:
    """What the package sends: 0 in bittensor 11, its own version in bittensor 10."""
    if name in _INTENTS or call_name(getattr(node.func, "value", node)) in {"bt", "bittensor"}:
        return 0
    exact = [_EXACT.fullmatch(one.spec) for one in find_pins(repo)]
    versions = {tuple(map(int, one.groups())) for one in exact if one}
    versions |= {
        tuple(map(int, one.version.split(".")))
        for one in find_locks(repo)
        if re.fullmatch(r"\d+\.\d+\.\d+", one.version)
    }
    old = {major * 1_000_000 + minor * 1000 + patch for major, minor, patch in versions if major < 11}
    return min(old) if old else V10_VERSION_KEY


def _asks_the_chain(scope: Scope, key: ast.expr) -> bool:
    if _READS_CHAIN.search(ast.unparse(key)):
        return True
    where = scope.function or scope.repo.tree(scope.rel)
    if isinstance(key, ast.Name) and where is not None:
        return any(
            isinstance(one, ast.Assign)
            and any(getattr(target, "id", "") == key.id for target in one.targets)
            and _READS_CHAIN.search(ast.unparse(one.value))
            for one in ast.walk(where)
        )
    return False


def _mechanism(scope: Scope, named: dict[str, ast.expr]) -> int | None:
    for name in _MECHANISM:
        if name in named:
            try:
                number = value(scope, named[name])
            except Unknown:
                return None
            return number if isinstance(number, int) else None
    return 0
