"""The packages that installing bittensor 10 brought along and installing 11 does not.

Code that imports one of them without declaring it worked by accident, and stops when the pin
moves. So ``migrate apply`` declares them where the pin is, with the ranges that bittensor
10.5.0 and its packages asked for: whatever could be installed beside it still can be. A changed
file is read back, and stays as it was unless nothing but the new requirements is different.
"""

from __future__ import annotations

import copy
import posixpath
import re
import tomllib
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import PurePosixPath

from ..files import Repo, posix
from .deps import Services, pin_file_kind, read_pins, requirement_spec
from .edits import Edit, Source, apply_edits
from .notes import UNDECLARED, V10_ONLY_PACKAGES, local_names
from .rewrite import NOT_UTF8, PIN_CONTINUED, PIN_FORMAT, Change, made_by_a_tool
from .scan import SourceScan, _in_tests

UNREADABLE = "it does not read back as intended"

_RANGES = {
    # what bittensor 10.5.0 requires itself (its package metadata)
    "aiohttp": ">=3.13.4,<4.0",
    "async-substrate-interface": ">=2.0.4,<3.0.0",
    "asyncstdlib": "~=3.13.0",
    "bittensor-drand": ">=2.0.0,<3.0.0",
    "colorama": "~=0.4.6",
    "cyscale": "==0.5.0",
    "fastapi": ">=0.110.1",
    "msgpack-numpy-opentensor": "~=0.5",
    "netaddr": "==1.3.0",
    "numpy": ">=2.0.1,<3.0.0",
    "python-statemachine": "~=2.1",
    "requests": ">=2.33.0,<3.0",
    "retry": "==0.9.2",
    # what those packages require in turn
    "aiosqlite": ">=0.21.0,<1.0.0",
    "anyio": ">=3.4.0,<5",
    "attrs": ">=17.3.0",
    "certifi": ">=2023.5.7",
    "charset-normalizer": ">=2,<4",
    "click": ">=7.0",
    "decorator": ">=3.4.2",
    "h11": ">=0.8",
    "idna": ">=2.5,<4",
    "msgpack": ">=0.5.2",
    "multidict": ">=4.5,<8.0",
    "opentelemetry-api": ">=1.44.0",
    "starlette": ">=0.37.2",
    "urllib3": ">=1.26,<3",
    "yarl": ">=1.17.0,<2.0",
    # they name no version of these, so an old one
    "packaging": ">=20.0",
    "uvicorn": ">=0.20.0",
    "xxhash": ">=2.0.0",
}
_INCLUDES = re.compile(r"^\s*(?:-r|--requirement)[\s=]+([^\s#]+)", re.M)
_ASIDE = re.compile(r"(?:^|[-_.])(?:dev|develop|development|tests?|testing|lint|docs?|ci)(?:[-_.]|$)", re.I)
_TOML = re.compile(
    r"""(?P<skip>\#[^\r\n]*|\"{3}(?:\\.|[^\\])*?\"{3}|'{3}.*?'{3})"""
    r"""|(?P<text>"(?:\\.|[^"\\\r\n])*"|'[^'\r\n]*')|(?P<open>[\[{])|(?P<close>[\]}])""",
    re.S,
)
_TABLE = re.compile(r"[ \t]*\[+[ \t]*([^\]\r\n]*?)[ \t]*\]")
_KEY = re.compile(r"[ \t]*([^=\r\n]+?)[ \t]*=[ \t]*\Z")
_REST = re.compile(r"[ \t]*(,?)[ \t]*(?:#[^\r\n]*)?[\r\n]*\Z")


@dataclass(frozen=True)
class Need:
    """A package that code imports, and the first place that does."""

    module: str
    path: str
    line: int

    @property
    def requirement(self) -> str:
        return requirement(self.module)

    @property
    def why(self) -> str:
        return f"{self.path}:{self.line} needs {self.module}, which bittensor 10 installed and 11.3 does not"


@dataclass(frozen=True)
class ByHand:
    """What a dependency file has to declare that this tool does not write into it, and why not."""

    path: str
    needs: tuple[Need, ...]
    reason: str


def requirement(module: str) -> str:
    """The requirement that makes ``module`` importable."""
    distribution = V10_ONLY_PACKAGES[module][0]
    return distribution + _RANGES[distribution]


# --------------------------------------------------------------------------
# what is needed
# --------------------------------------------------------------------------


def needs(repo: Repo, scans: Mapping[str, SourceScan], path: str) -> list[Need]:
    """What the dependency file ``path`` has to declare, once bittensor 11 is installed from it.

    It speaks for the code beside and below it; for all of the repository when it has none.
    """
    services = Services(repo)
    files = [file for file in sorted(scans) if not _in_tests(file)]
    own = [file for file in files if path in services.of(file)]
    local = local_names(repo)
    first: dict[str, Need] = {}
    for file in own or files:
        for module, line in scans[file].packages.items():
            if module in V10_ONLY_PACKAGES and module not in local:
                first.setdefault(module, Need(module, file, line))
    texts = _installed_with(repo, path, services)
    return [need for module, need in sorted(first.items()) if not _declared(module, texts)]


def _declared(module: str, texts: Mapping[str, str]) -> bool:
    return any(
        read_pins(PurePosixPath(path), text, distribution)
        for distribution in V10_ONLY_PACKAGES[module]
        for path, text in texts.items()
    )


def _installed_with(repo: Repo, path: str, services: Services) -> dict[str, str]:
    """The dependency files that are installed together with ``path``, with their texts.

    Those beside it count, and what any of them includes; but neither the ones for tests or
    tools only, nor one that has bittensor itself: that is installed instead of this one.
    """
    known = {posix(rel): rel for rel in repo.files}

    def text(one: str) -> str:
        return (repo.text(known[one]) or "").removeprefix("\ufeff")

    pending, found = [path], dict[str, str]()
    for one in services.of(path):
        name = PurePosixPath(one)
        if not _ASIDE.search(name.stem) and not read_pins(name, text(one)):
            pending.append(one)
    while pending:
        one = pending.pop()
        if one in found or one not in known:
            continue
        found[one] = text(one)
        if pin_file_kind(PurePosixPath(one)) == "requirements":
            folder = posixpath.dirname(one)
            pending += [
                posixpath.normpath(posixpath.join(folder, name)) for name in _INCLUDES.findall(found[one])
            ]
    return found


# --------------------------------------------------------------------------
# adding it
# --------------------------------------------------------------------------


def add_requirements(
    path: str, data: bytes, wanted: Sequence[Need]
) -> tuple[bytes, tuple[Change, ...]] | str:
    """``data``, the dependency file ``path``, with ``wanted`` after its bittensor requirement; or why not."""
    try:
        source = Source.from_bytes(data)
    except UnicodeDecodeError:
        return NOT_UTF8
    kind = pin_file_kind(PurePosixPath(path))
    if kind == "requirements":
        added = _to_requirements(path, source, wanted)
    elif kind == "pyproject":
        added = _to_pyproject(source, wanted)
    else:
        added = PIN_FORMAT
    if isinstance(added, str):
        return added
    text, lines = added
    changes = [Change(UNDECLARED, line, "", need.requirement, need.why) for line in lines for need in wanted]
    return source.to_bytes(text), tuple(changes)


def _to_requirements(path: str, source: Source, wanted: Sequence[Need]) -> tuple[str, list[int]] | str:
    text, name = source.text, PurePosixPath(path)
    tool = made_by_a_tool(text)
    if tool is not None:
        return tool
    pins = read_pins(name, text)
    if not pins:
        return PIN_FORMAT
    if text.splitlines()[pins[0].line - 1].rstrip().endswith("\\"):
        return PIN_CONTINUED
    line, place = pins[0].line, source.line_end(pins[0].line)
    block = "".join(f"{need.requirement}{source.newline}" for need in wanted)
    if not text[:place].endswith(("\n", "\r")):  # the last line, without a line break
        block = source.newline + block.removesuffix(source.newline)
    new = text[:place] + block + text[place:]
    if [pin.raw for pin in read_pins(name, new)] != [pin.raw for pin in pins]:
        return UNREADABLE
    for need in wanted:
        distribution = V10_ONLY_PACKAGES[need.module][0]
        if len(read_pins(name, new, distribution)) != len(read_pins(name, text, distribution)) + 1:
            return UNREADABLE
    return new, [line]


def _to_pyproject(source: Source, wanted: Sequence[Need]) -> tuple[str, list[int]] | str:
    try:
        data = tomllib.loads(source.text)
    except tomllib.TOMLDecodeError:
        return PIN_FORMAT
    arrays: dict[str, tuple[int, int]] = {}
    for key, start, end in _strings(source.text):
        if _is_sdk(source.text[start + 1 : end - 1]):
            arrays.setdefault(key, (start, end))
    main = "project.dependencies"
    keys = [key for key in arrays if key.startswith(("project.optional-dependencies.", "dependency-groups."))]
    keys = [main] if main in arrays else keys  # what a group adds is installed on top of the dependencies
    edits = [edit for key in keys for edit in _insert(source, *arrays[key], wanted)]
    if not edits:
        return PIN_FORMAT
    new = apply_edits(source.text, edits)
    try:
        read_back = tomllib.loads(new) == _with(data, wanted)
    except tomllib.TOMLDecodeError:
        read_back = False
    lines = [source.text.count("\n", 0, arrays[key][0]) + 1 for key in keys]
    return (new, lines) if read_back else UNREADABLE


def _is_sdk(text: str) -> bool:
    return requirement_spec(text, "bittensor") is not None


def _strings(text: str) -> Iterator[tuple[str, int, int]]:
    """Every string that is directly in an array of a TOML text: the array's full key, and where it is."""
    table, key, depth = "", "", 0
    for token in _TOML.finditer(text):
        if token["open"]:
            before = text[text.rfind("\n", 0, token.start()) + 1 : token.start()]
            if depth == 0 and not before.strip():
                header = _TABLE.match(text, token.start())
                table = _plain(header.group(1)) if header else ""
            elif depth == 0:
                named = _KEY.match(before)
                key = ".".join(filter(None, [table, _plain(named.group(1))])) if named else ""
            depth += 1
        elif token["close"]:
            depth = max(0, depth - 1)
        elif token["text"] and depth == 1 and key:
            yield key, token.start(), token.end()
        if depth == 0:
            key = ""


def _plain(key: str) -> str:
    return re.sub(r"""\s*\.\s*""", ".", key).replace('"', "").replace("'", "")


def _insert(source: Source, start: int, end: int, wanted: Sequence[Need]) -> list[Edit]:
    """Put requirements after the string at ``start:end``, in the way the array is written."""
    text, quote = source.text, source.text[start]
    first = max(line for line in source.line_starts if line <= start)
    last = min((line for line in source.line_starts if line >= end), default=len(text))
    new = [f"{quote}{need.requirement}{quote}" for need in wanted]
    indent, rest = text[first:start], _REST.match(text[end:last])
    if indent.strip() or rest is None:  # it shares its line
        return [Edit(end, end, "".join(f", {one}" for one in new))]
    between = f",{source.newline}"
    lines = between.join(indent + one for one in new)
    if rest.group(1):
        return [Edit(last, last, lines + between)]
    return [Edit(end, end, ","), Edit(last, last, lines + source.newline)]


def _with(data: dict, wanted: Iterable[Need]) -> dict:
    """What the file has to say after the change."""
    data = copy.deepcopy(data)
    project = data.get("project", {})
    groups = [*project.get("optional-dependencies", {}).values(), *data.get("dependency-groups", {}).values()]
    main = [project.get("dependencies", [])]
    for array in main if any(map(_said, main[0])) else groups:
        place = next((index for index, item in enumerate(array) if _said(item)), None)
        if place is not None:
            array[place + 1 : place + 1] = [need.requirement for need in wanted]
    return data


def _said(item: object) -> bool:
    return isinstance(item, str) and _is_sdk(item)
