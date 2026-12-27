"""Values of configuration files (YAML, TOML, JSON, .env), read line by line. No parser of YAML is needed for it."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import PurePosixPath
from typing import Iterator

from auditor.update.facts import CODE, MONEY, REST, SETTING, Fact, about_money, amount, label

_YAML = re.compile(r"^(\s*)((?:- +)*)([\"']?)([\w./ $-]+?)\3\s*:(?:\s+(.*))?$")
_TOML = re.compile(r"^\s*([\w.\"'-]+)\s*=\s*(.+)$")
_ENV = re.compile(r"^\s*(?:export\s+)?([A-Za-z_]\w*)=(.*)$")
_NAMES = ("name", "id", "key")
_NOT = {
    "package.json",
    "package-lock.json",
    "tsconfig.json",
    "pyproject.toml",
    "pnpm-lock.yaml",
    "mkdocs.yml",
}
_LONGEST = 200_000


def is_config(name: str) -> bool:
    path = PurePosixPath(name)
    last = path.name.lower()
    if last in _NOT or last.endswith("lock.json"):
        return False
    return path.suffix.lower() in (".yaml", ".yml", ".toml", ".json") or last.startswith(".env")


def config_facts(text: str, name: str) -> list[Fact]:
    """The plain values by their path; raises ValueError where the file cannot be read."""
    if len(text) > _LONGEST:
        raise ValueError("too large")
    last = PurePosixPath(name).name.lower()
    read = (
        _env
        if last.startswith(".env")
        else {".toml": _toml, ".json": _json}.get(PurePosixPath(last).suffix, _yaml)
    )
    found, everything = [], hashlib.sha256()
    for path, value, line in read(text):
        everything.update(f"{path}={value}\n".encode())
        if value and not label(path):
            money = about_money(" ".join(path.split(".")[-2:])) and amount(value)
            topic = MONEY if money else SETTING
            found.append(Fact(topic, path, value, line))
    return [*found, Fact(CODE, REST, everything.hexdigest(), 1)]


def _plain(value: str) -> str:
    """The value without a remark behind it; quotes decide nothing."""
    value = value.strip()
    if value[:1] in ("'", '"'):
        end = value.find(value[0], 1)
        return value[1:end] if end > 0 else value
    return re.sub(r"\s+#.*$", "", value).strip()


def _yaml(text: str) -> Iterator[tuple[str, str, int]]:
    """Mappings by indentation. An entry of a list goes by its name, if it has one; else the list is one thing."""
    above: list[tuple[int, str]] = []  # (indentation, name) of the mappings that are open
    block = None  # the indentation of a text over several lines
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        indent = len(line) - len(line.lstrip())
        if block is not None:
            if indent > block:
                continue
            block = None
        match = _YAML.match(line)
        dash = re.match(r"\s*(- +|-$)", line)
        if match is None and dash is None:
            continue
        while above and above[-1][0] >= indent + (1 if dash and not above[-1][1].startswith("[") else 0):
            above.pop()
        if dash:
            path = ".".join(name for _, name in above)
            entry = "[]"
            if match is None:
                value = _plain(line.strip()[1:])
                if setting := _ENV.match(value):
                    yield f"{path}.{setting.group(1)}", _plain(setting.group(2)), number
                else:
                    yield f"{path}{entry}", value, number
                continue
            if match.group(4) in _NAMES and match.group(5):
                entry = f"[{_plain(match.group(5))}]"
            above.append((indent, entry))
            indent += len(match.group(2))
        name, value = match.group(4), (match.group(5) or "").strip()
        if value[:1] in ("|", ">"):
            block = indent
        elif value and not value.startswith("#"):
            yield _join([*(one for _, one in above), name]), _plain(value), number
        else:
            above.append((indent, name))


def _join(names: list[str]) -> str:
    return ".".join(names).replace(".[", "[")


def _toml(text: str) -> Iterator[tuple[str, str, int]]:
    table = ""
    for number, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        if match := re.match(r"\[\[([^\]]+)\]\]", stripped):
            table = f"{match.group(1)}[]."
        elif match := re.match(r"\[([^\]\[]+)\]\s*(?:#.*)?$", stripped):
            table = match.group(1) + "."
        elif not stripped.startswith("#") and (match := _TOML.match(line)):
            yield table + match.group(1).strip("\"'"), _plain(match.group(2)), number


def _env(text: str) -> Iterator[tuple[str, str, int]]:
    for number, line in enumerate(text.splitlines(), 1):
        if match := _ENV.match(line):
            yield match.group(1), _plain(match.group(2)), number


def _json(text: str) -> Iterator[tuple[str, str, int]]:
    lines = text.splitlines()

    def place(name: str, value: object) -> int:
        """The first line with both; 0 where they do not stand together."""
        both = re.compile(rf'"{re.escape(name)}"\s*:\s*{re.escape(json.dumps(value))}')
        return next((number for number, line in enumerate(lines, 1) if both.search(line)), 0)

    def inner(value: object, path: str, last: str) -> Iterator[tuple[str, str, int]]:
        if isinstance(value, dict):
            for name, one in value.items():
                yield from inner(one, f"{path}.{name}" if path else name, name)
        elif isinstance(value, list):
            for one in value:
                named = (
                    next((str(one[key]) for key in _NAMES if key in one), None)
                    if isinstance(one, dict)
                    else None
                )
                yield from inner(one, f"{path}[{named or ''}]", last)
        elif value is not None:
            yield path, value if isinstance(value, str) else json.dumps(value), place(last, value)

    yield from inner(json.loads(text), "", "")
