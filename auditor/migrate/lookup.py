"""What a name of bittensor 10 is in bittensor 11, and how a name of 11 is called: ``migrate lookup NAME``.

An error message, or a whole traceback, stands for the name that it is about.

The answers come from the indexes of both official packages, and the advice from the scanner: it is
given a line of code that uses the name, so a lookup says what a scan of such code would say.
"""

from __future__ import annotations

import ast
import difflib
import json
import re
from collections.abc import Iterator
from dataclasses import dataclass

from . import adapter
from .deps import V10, V11
from .scan import PACKAGE, Finding, Sdk, _signature_text, scan_source
from .sdkindex import SdkIndex, Symbol, class_of

_LONGEST = 500  # characters of a question; a name with its arguments is shorter
_SDK_NAMES = frozenset({"bt", PACKAGE, "bittensor_v10"})
# Where a name that comes without its class is looked for, in this order.
_CLASSES = (
    "Subtensor",
    "Metagraph",
    "Wallet",
    "Balance",
    "Axon",
    "Dendrite",
    "Synapse",
    "Keypair",
    "AsyncSubtensor",
    "SubtensorApi",
    "Client",
)
_OBJECTS = {
    "Subtensor": "subtensor",
    "AsyncSubtensor": "subtensor",
    "Metagraph": "metagraph",
    "Axon": "axon",
    "Dendrite": "dendrite",
    "SubtensorApi": "subtensor",
    "Client": "client",
}
_CALLED = frozenset({"class", "function", "method"})
_UNSEEN = frozenset({"external", "dynamic"})  # the index has no list of what these have
_WALLET = "bittensor_wallet"  # a package of its own beside bittensor 10, part of bittensor 11
_NEAR = 5
_LONGEST_ERROR = 100_000  # characters of a traceback
_MESSAGE = re.compile(r"^\s*(?:[\w.]+(?:Error|Exception):\s|Traceback \()|\bhas no attribute '", re.M)
_ABOUT = tuple(
    re.compile(pattern)
    for pattern in (
        r"(?:type object )?'(?P<owner>\w+)'(?: object)? has no attribute '(?P<name>\w+)'",
        r"\bmodule '(?P<owner>bittensor[\w.]*)' has no attribute '(?P<name>\w+)'",
        r"\b(?P<owner>bittensor)\.(?P<name>\w+) was removed in v11",
        r"No module named '(?P<name>[\w.]+)'",
        r"cannot import name '(?P<name>\w+)' from (?:partially initialized module )?'(?P<owner>[\w.]+)'",
        r"\b(?P<name>\w+)\.__init__\(\) (?:got|missing|takes)\b",
        r"\b(?P<owner>[A-Z]\w+)\.(?P<name>\w+)\(\) (?:got|missing|takes)\b",
    )
)
_INSIDE = {"SyncClient": "Subtensor", "AsyncClient": "AsyncSubtensor"}  # what the package calls them itself
_CHAIN = {
    "IncorrectWeightVersionKey": (
        "Subtensor.set_weights",
        "The chain refuses weights that were sent with a lower version key than the subnet asks for. Where the code names "
        "none, bittensor 10.5.0 sends 10005000 and bittensor 11 sends 0. Pass the subnet's own version_key; "
        "`--netuid` compares the code with the live setting.",
    )
}


@dataclass(frozen=True)
class Answer:
    asked: str
    name: str | None  # the dotted name that is meant; None when neither SDK has it
    in_10: str | None = None  # what it is there, with its arguments
    in_11: str | None = None
    advice: tuple[Finding, ...] = ()
    target: str | None = None  # what 11 has in its place
    notes: tuple[str, ...] = ()
    in_adapter: bool = False
    members: tuple[str, ...] = ()  # what a class, a module or a group of calls has in 11
    near: tuple[str, ...] = ()  # names that look like the one asked for
    is_error: bool = False  # an error message was given, and it names nothing of bittensor


@dataclass(frozen=True)
class Lookup:
    """What ``migrate lookup NAME...`` was asked, answered."""

    answers: tuple[Answer, ...]

    @property
    def exit_code(self) -> int:
        return 0 if all(answer.name for answer in self.answers) else 1

    def to_text(self) -> str:
        return "\n".join(to_text(answer) for answer in self.answers)

    def to_json(self) -> str:
        return (
            json.dumps({"names": [to_dict(answer) for answer in self.answers]}, indent=2, ensure_ascii=False)
            + "\n"
        )


def look_up(sdk: Sdk, asked: str) -> Answer:
    """The answer for one name, written as in code: ``bt.Subtensor``, ``self.subtensor.get_current_block()``."""
    refused = next((said for error, said in _CHAIN.items() if error in asked[-_LONGEST_ERROR:]), None)
    is_error = refused is None and _MESSAGE.search(asked[-_LONGEST_ERROR:]) is not None
    parts = refused[0].split(".") if refused else _of_error(sdk, asked) if is_error else _parts(asked)
    name = _meant(sdk, parts) if parts else None
    if name is None:
        return Answer(asked, None, near=_near(sdk, parts[-1]) if parts else (), is_error=is_error)
    before, now = sdk.r10(name), sdk.r11(name)
    scanned = scan_source(sdk, "lookup.py", _example(sdk, name, before or now))
    last = max((finding.line for finding in scanned.findings), default=0)
    advice = tuple({f.message: f for f in scanned.findings if f.line == last}.values())
    target = next((f.v11_ref for f in advice if f.v11_ref and f.v11_ref != name and sdk.r11(f.v11_ref)), None)
    return Answer(
        asked=asked,
        name=name,
        in_10=_described(name, before),
        in_11=_described(name, now),
        advice=advice,
        target=_described(target, sdk.r11(target)) if target else None,
        notes=(*(refused[1:] if refused else ()), *(note.message for note in scanned.notes)),
        in_adapter=before is not None and adapter.resolve(name.split(".")[1:]) is not None,
        members=_members(sdk.v11, now),
    )


def to_text(answer: Answer) -> str:
    if answer.name is None:
        if answer.is_error:
            return f"{answer.asked.strip()[-_LONGEST:]}\n- This error is not about a name of bittensor {V10} or {V11}.\n"
        lines = [answer.asked.strip()[:_LONGEST], f"- Neither bittensor {V10} nor {V11} has this name."]
        if answer.near:
            lines.append(f"- Names like it: {', '.join(answer.near)}")
        return "\n".join(lines) + "\n"
    lines = [
        answer.name,
        f"- bittensor {V10}: {answer.in_10 or 'not there'}",
        f"- bittensor {V11}: {answer.in_11 or 'not there'}",
    ]
    for finding in answer.advice:
        if finding.message != f"{answer.name} is not in bittensor {V11}.":  # said above
            lines.append(f"- {finding.message}")
        if finding.suggestion and finding.suggestion not in finding.message:
            lines.append(f"- Instead: {finding.suggestion}")
    if answer.target:
        lines.append(f"- In {V11} that is: {answer.target}")
    lines += [f"- Note: {note}" for note in answer.notes]
    if answer.in_adapter:
        lines.append(f"- The adapter {adapter.CORE} has it, as it was in bittensor 10.")
    if answer.members:
        lines.append(f"- It has, in {V11}: {', '.join(answer.members)}")
    return "\n".join(lines) + "\n"


def to_dict(answer: Answer) -> dict:
    return {
        "asked": answer.asked,
        "name": answer.name,
        "in_10": answer.in_10,
        "in_11": answer.in_11,
        "advice": [
            {
                "rule": f.rule,
                "tier": f.tier,
                "message": f.message,
                "suggestion": f.suggestion,
                "v11_ref": f.v11_ref,
            }
            for f in answer.advice
        ],
        "target": answer.target,
        "notes": list(answer.notes),
        "in_adapter": answer.in_adapter,
        "members": list(answer.members),
        "near": list(answer.near),
    }


# --------------------------------------------------------------------------
# which name is meant
# --------------------------------------------------------------------------


def _of_error(sdk: Sdk, text: str) -> list[str]:
    """The name that an error of Python is about; nothing when it is not one of bittensor's."""
    lines = [line for line in text[-_LONGEST_ERROR:].splitlines() if line.strip(" ~^\t")]
    if not lines:
        return []
    found = next((match for line in reversed(lines) for one in _ABOUT if (match := one.search(line))), None)
    code = _parts(lines[-2]) if len(lines) > 1 else []  # the line that failed, where a traceback shows it
    if found is None:
        return (
            code
            if "'module' object is not callable" in lines[-1] and code[:1] and code[0] in _SDK_NAMES
            else []
        )
    named = found.groupdict()
    owner, name = named.get("owner") or "", named["name"]
    if "No module named" in found[0]:
        parts = name.split(".")
        if parts[0] not in (PACKAGE, _WALLET):
            return []
        parts = code if code[: len(parts)] == parts else parts
        return [PACKAGE, parts[-1] if parts[1:] else "wallet"] if parts[0] == _WALLET else parts
    owner, name = _INSIDE.get(owner, owner), _INSIDE.get(name, name)
    if owner.split(".")[0] in (PACKAGE, _WALLET):
        return [PACKAGE, name] if owner.startswith(_WALLET) else [*owner.split("."), name]
    holder = f"{PACKAGE}.{owner or name}"
    if sdk.r10(holder) is None and sdk.r11(holder) is None:
        return []
    return [PACKAGE, *filter(None, (owner, name))]


def _parts(text: str) -> list[str]:
    """The names that the text joins with dots: ``await self.subtensor(x).block`` is self, subtensor, block."""
    if len(text) > _LONGEST:
        return []
    try:
        (stmt,) = ast.parse(text.strip().strip("`").strip()).body
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return []
    if isinstance(stmt, (ast.Import, ast.ImportFrom)):
        module = getattr(stmt, "module", None)
        path = ".".join([*([module] if module else []), stmt.names[0].name])
        return path.split(".") if len(stmt.names) == 1 else []
    node = stmt.value if isinstance(stmt, ast.Expr) else None
    found: list[str] = []
    while not isinstance(node, ast.Name):
        if isinstance(node, ast.Attribute):
            found.append(node.attr)
            node = node.value
        elif isinstance(node, (ast.Await, ast.Subscript)):
            node = node.value
        elif isinstance(node, ast.Call):
            node = node.func
        else:
            return []
    return [node.id, *reversed(found)]


def _meant(sdk: Sdk, parts: list[str]) -> str | None:
    """The dotted name of either SDK that the parts stand for."""
    if parts[0] in _SDK_NAMES:
        parts = parts[1:]
        name = ".".join([PACKAGE, *parts])
        if not parts or sdk.r10(name) or sdk.r11(name):
            return name
    for start in range(len(parts)):  # self.config.subtensor.x: what stands before does not matter
        first, *rest = parts[start:]
        named = [".".join([PACKAGE, adapter.old_names().get(first, first), *rest])]
        for name in (*named, *(f"{PACKAGE}.{owner}.{'.'.join(parts[start:])}" for owner in _CLASSES)):
            if any(
                symbol and (name in named or symbol.kind not in _UNSEEN)
                for symbol in (sdk.r10(name), sdk.r11(name))
            ):
                return name
    return next(iter(sdk.v10.places(parts[-1]) or sdk.v11.places(parts[-1])), None)


def _near(sdk: Sdk, asked: str) -> tuple[str, ...]:
    paths: dict[str, list[str]] = {}
    for index in (sdk.v10, sdk.v11):
        for name in _names(index):
            known = paths.setdefault(name.rpartition(".")[2], [])
            if name not in known:
                known.append(name)
    alike = difflib.get_close_matches(asked, paths, n=_NEAR, cutoff=0.75)
    return tuple(path for name in alike for path in paths[name][:2])[:_NEAR]


def _names(index: SdkIndex) -> Iterator[str]:
    """What a program takes from ``bittensor``, and what the main classes have."""
    for owner in _CLASSES:
        found = index.resolve(f"{PACKAGE}.{owner}")
        for name in index.members(found.qualname) if found else ():
            if not name.startswith("_"):
                yield f"{PACKAGE}.{owner}.{name}"
    for name in index.names(PACKAGE):
        if not name.startswith("_"):
            yield f"{PACKAGE}.{name}"


# --------------------------------------------------------------------------
# what is said of it
# --------------------------------------------------------------------------


def _example(sdk: Sdk, name: str, symbol: Symbol) -> str:
    """Code that uses the name as bittensor 10 let it, or 11 where only that has it."""
    parts = name.split(".")
    size = next(
        size
        for size in range(len(parts), 0, -1)
        if any(index.is_module(".".join(parts[:size])) for index in (sdk.v10, sdk.v11))
    )
    module, rest = ".".join(parts[:size]), parts[size:]
    if not rest:
        return f"import {module}\n"
    lines = ["import bittensor as bt" if module == PACKAGE else f"from {module} import {rest[0]}"]
    use = f"bt.{rest[0]}" if module == PACKAGE else rest[0]
    if len(rest) > 1 and rest[0] in _OBJECTS:
        lines.append(f"{_OBJECTS[rest[0]]} = {use}()")
        use = _OBJECTS[rest[0]]
    use = ".".join([use, *rest[1:]])
    if symbol.kind in _CALLED:
        known = sdk.r10(name) is not None
        given = [
            f"{param.name}={param.name}"
            for param in symbol.params or ()
            if not param.kind.startswith("var_") and (known or not param.has_default)
        ]
        use = f"{use}({', '.join(given)})"
    return "\n".join([*lines, use]) + "\n"


def _described(name: str, symbol: Symbol | None) -> str | None:
    if symbol is None:
        return None
    if symbol.kind == "external":
        return f"{name}, from another package ({symbol.target}), so what it takes and has is not listed here"
    if symbol.kind == "dynamic":
        return f"{name}, in a part of the package that is not listed here"
    if symbol.kind in _CALLED and symbol.params is not None:
        return f"{symbol.kind} {name}({_signature_text(symbol.params, optional=True)})"
    if symbol.kind == "attribute" and symbol.target:
        return f"attribute {name}, an object of {symbol.target}"
    return f"{symbol.kind} {name}"


def _members(index: SdkIndex, symbol: Symbol | None) -> tuple[str, ...]:
    if symbol is None:
        return ()
    if symbol.kind == "module":
        found = {name: index.resolve(f"{symbol.qualname}.{name}") for name in index.names(symbol.qualname)}
        names = {name for name, member in found.items() if member is not None and _of_the_sdk(member)}
    else:
        names = set(index.members(class_of(symbol) or ""))
    if {"op", "signer", "build"} <= names:  # an intent is made and handed over: what counts is what it takes
        return ()
    return tuple(sorted(name for name in names if not name.startswith("_")))


def _of_the_sdk(symbol: Symbol) -> bool:
    """Not what a module imports for its own use: os, Optional and the like."""
    return symbol.kind != "external" or (symbol.target or "").partition(".")[0] == "bittensor_core"
