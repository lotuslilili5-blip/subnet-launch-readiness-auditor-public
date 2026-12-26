"""Where a project pins bittensor, and whether each pin admits v10 or v11.

Reads ``requirements*.txt`` (and ``*.txt`` under a ``requirements*``
directory), pip-tools ``*.in`` files, ``pyproject.toml`` (PEP 621, PEP 735
dependency groups, Poetry) and string literals in ``setup.py`` and
``setup.cfg``; and, separately, the versions that lock files lock. By default only the distribution named exactly ``bittensor``
counts; ``bittensor-wallet``, ``bittensor-cli`` and the like are other
packages, found by passing their name. Versions are compared for bittensor
only.
"""

from __future__ import annotations

import ast
import json
import os
import re
import tomllib
import warnings
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path, PurePath

from auditor.files import SKIP_DIRS, Repo, read_text
from auditor.secrets import safe_snippet

V10 = "10.5.0"
V11 = "11.3.16"

_NAME = "bittensor"
_REQUIREMENT_RE = re.compile(
    r"^\s*(?P<name>[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?)\s*(?:\[[^\]]*\])?\s*(?P<rest>.*)$"
)
_OPERATORS = ("===", "~=", "==", "!=", ">=", "<=", ">", "<", "^", "~")
LOCK_MAX_BYTES = 16_000_000  # lock files of large projects pass the 1 MB source limit
LOCK_TOOLS = {"uv.lock": "uv lock", "poetry.lock": "poetry lock", "pdm.lock": "pdm lock", "pipfile.lock": "pipenv lock"}
_PYLOCK = re.compile(r"^pylock(?:\.[^.]+)?\.toml$")  # PEP 751
_PYLOCK_AGAIN = "export it again with the tool that wrote it"
_PROJECT = re.compile(r"^\s*\[(?:project|dependency-groups|tool\.poetry|options)\b", re.M)
_NAME_LINE = re.compile(r"""^\s*name\s*=\s*["']([^"']+)["']\s*$""")


@dataclass(frozen=True)
class DependencyPin:
    path: str
    line: int
    raw: str
    spec: str  # "" when unpinned, "?" for a URL or VCS requirement
    admits_v10: bool | None
    admits_v11: bool | None


@dataclass(frozen=True)
class LockedVersion:
    path: str
    line: int
    raw: str  # the lock file's line that names the package
    version: str
    regenerate: str  # the command, or the step, that writes the lock file again


def admits(spec: str, version: str) -> bool | None:
    """Whether a PEP 440 or Poetry specifier admits ``version``; ``None`` if unknown."""
    if spec == "?":
        return None
    release = _release(version)
    if release is None:
        return None
    if not spec.strip():
        return True
    outcomes = []
    for alternative in spec.split("||"):
        results = [_clause(clause, release, version) for clause in alternative.split(",")]
        if any(result is False for result in results):
            outcomes.append(False)
        elif any(result is None for result in results):
            outcomes.append(None)
        else:
            outcomes.append(True)
    if True in outcomes:
        return True
    return None if None in outcomes else False


def generation(spec: str) -> int | None:
    """11 for a specifier that admits only 11 or newer, 10 for one that admits only older versions, else ``None``."""
    named = re.findall(r"\d+(?:\.\d+)*", spec)
    versions = ["0", "10.999999", "11", "11.999999", "999999", *named, *(f"{version}.1" for version in named)]
    sides = {_compare(_release(version) or (), (11,)) >= 0 for version in versions if admits(spec, version) is not False}
    return (11 if sides.pop() else 10) if len(sides) == 1 else None


def find_pins(repo: Repo, name: str = _NAME) -> tuple[DependencyPin, ...]:
    """Every requirement on the distribution ``name`` (bittensor by default)."""
    pins: list[DependencyPin] = []
    for rel in repo.files:
        if pin_file_kind(rel) is None:
            continue
        text = repo.text(rel)
        if text is None:
            continue
        pins.extend(read_pins(rel, text.lstrip("\ufeff"), name))
    return tuple(sorted(pins, key=lambda pin: (pin.path, pin.line)))



_FROM_GIT = re.compile(r"""(?:\bgit\+[a-z]+://|\bgit\s*=\s*["'])(?P<url>[^"'\s,;]+)""")
_GIT_NAMES = (
    re.compile(r"[#&]egg=([A-Za-z0-9._-]+)"),
    re.compile(r"""^\s*["']?([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[^\]]*\])?\s*(?:@|=\s*\{)"""),
)


@dataclass(frozen=True)
class GitPackage:
    path: str
    line: int
    name: str


def find_git_packages(repo: Repo) -> tuple[GitPackage, ...]:
    """The packages other than bittensor that are installed from a git address, so not from PyPI."""
    found = []
    for rel in repo.files:
        if pin_file_kind(rel) in (None, "setup.py"):
            continue
        for number, line in enumerate((repo.text(rel) or "").lstrip("\ufeff").splitlines(), start=1):
            git = _FROM_GIT.search(line)
            if git is None or line.lstrip().startswith("#"):
                continue
            named = next((match[1] for match in (pattern.search(line) for pattern in _GIT_NAMES) if match), None)
            last = re.split(r"[@#?]", git["url"].rstrip("/").rpartition("/")[2])[0].removesuffix(".git")
            name = named or last
            if re.fullmatch(r"[A-Za-z0-9._-]+", name) and _normalize(name) != _NAME:
                found.append(GitPackage(rel.as_posix(), number, name))
    return tuple(found)


class Services:
    """Whose dependency files are whose: a file belongs with the nearest ones in the folders above it.

    One repository often holds several programs, each installed from its own requirements.
    """

    def __init__(self, repo: Repo) -> None:
        self._folders: dict[PurePath, tuple[str, ...]] = {}
        for rel in repo.files:
            kind = pin_file_kind(rel)
            if kind is None or (kind in ("pyproject", "setup.cfg") and not _PROJECT.search(repo.text(rel) or "")):
                continue  # a pyproject.toml may only configure tools
            folder = _folder(rel)
            self._folders[folder] = (*self._folders.get(folder, ()), rel.as_posix())

    def __bool__(self) -> bool:
        return bool(self._folders)

    def of(self, path: str) -> tuple[str, ...]:
        """The dependency files of the program or package the file ``path`` is part of; none when there are none."""
        folder = _folder(PurePath(path))
        return next((self._folders[one] for one in (folder, *folder.parents) if one in self._folders), ())


def _folder(rel: PurePath) -> PurePath:
    """The folder a file is about: requirements/base.txt is about the folder above."""
    inside = pin_file_kind(rel) == "requirements" and rel.parent.name.lower().startswith("requirements")
    return rel.parent.parent if inside else rel.parent


def find_locks(repo: Repo, name: str = _NAME) -> tuple[LockedVersion, ...]:
    """Every version of ``name`` that a lock file locks: uv, Poetry, PDM, Pipenv and PEP 751.

    The audit leaves lock files out of ``repo.files``, so they are looked for here.
    """
    wanted = _normalize(name)
    found: list[LockedVersion] = []
    for rel in _lock_files(repo.root):
        regenerate = LOCK_TOOLS.get(rel.name.lower(), _PYLOCK_AGAIN)
        text = read_text(repo.abs(rel), max_bytes=LOCK_MAX_BYTES)
        if text is None:
            continue
        text = text.lstrip("\ufeff")
        lines = text.splitlines()
        reader = _pipfile_lock if rel.name.lower() == "pipfile.lock" else _toml_lock
        for line, version in reader(text, lines, wanted):
            found.append(LockedVersion(rel.as_posix(), line, lines[line - 1] if lines else "", version, regenerate))
    return tuple(sorted(found, key=lambda lock: (lock.path, lock.line)))



_OLD_SPEC = re.compile(
    r"""(?<![\w./-])bittensor(?:\[[\w,\s.-]*\])?\s*(?P<spec>(?:===|==|~=|!=|>=|<=|<|>)\s*[\w.*+!-]+"""
    r"""(?:\s*,\s*(?:===|==|~=|!=|>=|<=|<|>)\s*[\w.*+!-]+)*)""", re.I)
_CONDA = re.compile(r"^(?:conda|env|environment)\b.*\.ya?ml$|environment\.ya?ml$", re.I)


def is_dockerfile(rel: PurePath) -> bool:
    name = rel.name.lower()
    return name.endswith((".dockerfile", ".containerfile")) or (
        re.match(r"(?:docker|container)file(?:$|[.\-_])", name) is not None and not name.endswith(".dockerignore"))


def joined_lines(text: str) -> list[tuple[int, str]]:
    """The lines of a Dockerfile or shell script with those that a backslash continues, without comment lines."""
    found: list[tuple[int, str]] = []
    start, held = 0, ""
    for number, line in enumerate(text.splitlines(), start=1):
        if line.lstrip().startswith("#"):
            continue
        start, held = start or number, held + line
        if held.rstrip().endswith("\\"):
            held = held.rstrip()[:-1] + "\n"
            continue
        found.append((start, held))
        start, held = 0, ""
    return [*found, (start, held)] if held else found


def find_installs(repo: Repo) -> tuple[DependencyPin, ...]:
    """The versions of bittensor that are asked for outside the dependency files.

    In a Dockerfile, a shell script or a workflow (where the command says ``install``), in a conda
    environment and in a constraints file. A version there decides, whatever the dependency file says.
    """
    found: list[DependencyPin] = []
    for rel in repo.files:
        name = rel.name.lower()
        if name.startswith("constraints") and name.endswith(".txt") and pin_file_kind(rel) is None:
            found += _from_requirements(rel.as_posix(), (repo.text(rel) or "").lstrip("\ufeff"), _NAME)
            continue
        listed = _CONDA.search(name) is not None
        workflow = name.endswith((".yml", ".yaml")) and (".github" in rel.parts or "compose" in name)
        if not (listed or workflow or is_dockerfile(rel) or name.endswith((".sh", ".bash", ".zsh"))):
            continue
        text = repo.text(rel)
        if text is None or _NAME not in text:
            continue
        lines = text.splitlines()
        for number, command in joined_lines(text):
            if not listed and not re.search(r"\binstall\b", command):
                continue
            for match in _OLD_SPEC.finditer(command):
                spec = re.sub(r"\s+", "", match["spec"])
                place = _find_line(lines[number - 1:], lambda line: match[0] in line, set()) + number - 1
                found.append(_pin(rel.as_posix(), place, lines[place - 1].strip(), spec, _NAME))
    return tuple(sorted(set(found), key=lambda pin: (pin.path, pin.line)))


def overlap(left: str, right: str) -> bool:
    """Whether some version may satisfy both specifiers."""
    named = re.findall(r"\d+(?:\.\d+)*", f"{left} {right}")
    versions = ["0", "999999", *named, *(f"{version}.1" for version in named)]
    return any(admits(left, version) is not False and admits(right, version) is not False for version in versions)


def _lock_files(root: Path) -> list[Path]:
    found: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = [name for name in dirnames if name not in SKIP_DIRS and not name.endswith(".egg-info")]
        for name in filenames:
            lower = name.lower()
            path = Path(dirpath, name)
            if (lower in LOCK_TOOLS or _PYLOCK.match(lower)) and not path.is_symlink():
                found.append(path.relative_to(root))
    return found

def _toml_lock(text: str, lines: list[str], name: str) -> list[tuple[int, str]]:
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return []
    packages = data.get("package") or data.get("packages") or []  # PEP 751 says packages
    found: list[tuple[int, str]] = []
    used: set[int] = set()
    for package in packages if isinstance(packages, list) else []:
        if not (isinstance(package, dict) and isinstance(package.get("name"), str)):
            continue
        if _normalize(package["name"]) != name or not isinstance(package.get("version"), str):
            continue
        line = _find_line(lines, lambda text: _named(text, name), used)
        found.append((line, package["version"]))
    return found


def _named(line: str, name: str) -> bool:
    match = _NAME_LINE.match(line)
    return match is not None and _normalize(match.group(1)) == name


def _pipfile_lock(text: str, lines: list[str], name: str) -> list[tuple[int, str]]:
    try:
        data = json.loads(text)
    except ValueError:
        return []
    found: list[tuple[int, str]] = []
    used: set[int] = set()
    for section in ("default", "develop"):
        packages = data.get(section) if isinstance(data, dict) else None
        for key, entry in packages.items() if isinstance(packages, dict) else ():
            if _normalize(key) != name or not isinstance(entry, dict) or not isinstance(entry.get("version"), str):
                continue
            pattern = re.compile(rf'^\s*"{re.escape(key)}"\s*:')
            line = _find_line(lines, lambda text: bool(pattern.match(text)), used)
            found.append((line, entry["version"].lstrip("=")))
    return found


def read_pins(rel: PurePath, text: str, name: str = _NAME) -> list[DependencyPin]:
    """The requirements on ``name`` in one dependency file's text (byte order mark removed)."""
    kind = pin_file_kind(rel)
    return [] if kind is None else _READERS[kind](rel.as_posix(), text, _normalize(name))


def pin_file_kind(rel: PurePath) -> str | None:
    """``requirements``, ``pyproject``, ``setup.py`` or ``setup.cfg`` for a file pins are read from."""
    name = rel.name.lower()
    if name == "pyproject.toml":
        return "pyproject"
    if name in ("setup.py", "setup.cfg"):
        return name
    if name == "manifest.in":
        return None
    if name.endswith(".in") or (name.startswith("requirements") and name.endswith(".txt")):
        return "requirements"
    if name.endswith(".txt") and rel.parent.name.lower().startswith("requirements"):
        return "requirements"
    return None


# --------------------------------------------------------------------------
# specifiers
# --------------------------------------------------------------------------


def _release(text: str) -> tuple[int, ...] | None:
    match = re.match(r"\s*v?(\d+(?:\.\d+)*)", text)
    return tuple(int(part) for part in match.group(1).split(".")) if match else None


def _compare(left: tuple[int, ...], right: tuple[int, ...]) -> int:
    width = max(len(left), len(right))
    left += (0,) * (width - len(left))
    right += (0,) * (width - len(right))
    return (left > right) - (left < right)


def _clause(clause: str, version: tuple[int, ...], raw_version: str) -> bool | None:
    clause = clause.strip()
    if not clause or clause == "*":
        return True
    operator = next((op for op in _OPERATORS if clause.startswith(op)), "")
    target = clause[len(operator) :].strip()
    if not operator:
        operator = "=="  # Poetry: a bare version is an exact pin
    if operator == "===":
        return target == raw_version
    if operator in ("==", "!=") and target.endswith(".*"):
        prefix = _release(target[:-2])
        if prefix is None:
            return None
        same = (version + (0,) * len(prefix))[: len(prefix)] == prefix
        return same if operator == "==" else not same
    wanted = _release(target)
    if wanted is None or not re.fullmatch(r"v?\d+(?:\.\d+)*(?:[a-z0-9.+-]*)", target, re.I):
        return None
    order = _compare(version, wanted)
    if operator == "==":
        return order == 0
    if operator == "!=":
        return order != 0
    if operator == ">=":
        return order >= 0
    if operator == "<=":
        return order <= 0
    if operator == ">":
        return order > 0
    if operator == "<":
        return order < 0
    if operator == "~=":
        if len(wanted) < 2:
            return None
        return order >= 0 and version[: len(wanted) - 1] == wanted[:-1]
    if operator == "^":
        first = next((i for i, part in enumerate(wanted) if part != 0), len(wanted) - 1)
        upper = wanted[:first] + (wanted[first] + 1,)
    else:  # Poetry "~"
        upper = (wanted[0] + 1,) if len(wanted) == 1 else (wanted[0], wanted[1] + 1)
    return order >= 0 and _compare(version, upper) < 0


def _normalize(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def requirement_spec(text: str, name: str) -> str | None:
    """The specifier of a requirement on the (normalized) distribution ``name``, else ``None``."""
    text = text.strip()
    if text.startswith(("-e", "--editable")) or re.match(r"^[a-z][a-z0-9+.-]*://", text):
        egg = re.search(r"[#&]egg=([A-Za-z0-9._-]+)", text)
        return "?" if egg and _normalize(egg.group(1)) == name else None
    if text.startswith("-"):
        return None
    match = _REQUIREMENT_RE.match(text)
    if match is None or _normalize(match.group("name")) != name:
        return None
    rest = match.group("rest").split(";", 1)[0].strip()
    if rest.startswith("@"):
        return "?"
    if rest and not re.match(r"^[<>=!~^(]", rest):
        return None  # prose such as "bittensor subnet", not a requirement
    if rest.startswith("(") and rest.endswith(")"):
        rest = rest[1:-1]
    return re.sub(r"\s+", "", rest)


def _poetry_spec(value: object) -> str:
    if isinstance(value, str):
        return re.sub(r"\s+", "", value)
    if isinstance(value, dict):
        if isinstance(value.get("version"), str):
            return re.sub(r"\s+", "", value["version"])
        if any(key in value for key in ("git", "url", "path")):
            return "?"
        return ""
    return "?"


# --------------------------------------------------------------------------
# readers
# --------------------------------------------------------------------------


def _pin(path: str, line: int, raw: str, spec: str, name: str) -> DependencyPin:
    masked = re.sub(r"(?<=://)[^/@\s]+@", "***@", raw)
    if name != _NAME:  # the bittensor versions say nothing about another distribution
        return DependencyPin(path, line, safe_snippet(masked), spec, None, None)
    return DependencyPin(path, line, safe_snippet(masked), spec, admits(spec, V10), admits(spec, V11))


def _from_requirements(path: str, text: str, name: str) -> list[DependencyPin]:
    pins = []
    for number, line in enumerate(text.splitlines(), start=1):
        content = re.sub(r"(^|\s)#.*$", "", line).strip()
        content = content.split(" --", 1)[0].rstrip("\\").strip()
        spec = requirement_spec(content, name) if content else None
        if spec is not None:
            pins.append(_pin(path, number, content, spec, name))
    return pins


def _from_setup_py(path: str, text: str, name: str) -> list[DependencyPin]:
    try:
        with warnings.catch_warnings():  # not this program's code
            warnings.simplefilter("ignore")
            tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return []
    listed = {item for node in ast.walk(tree) if isinstance(node, ast.List) for item in node.elts}
    pins = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            spec = requirement_spec(node.value, name)
            if spec or (spec == "" and node in listed):  # elsewhere a bare name is just a word
                pins.append(_pin(path, node.lineno, node.value, spec, name))
    return pins


def _from_setup_cfg(path: str, text: str, name: str) -> list[DependencyPin]:
    pins = []
    for number, line in enumerate(text.splitlines(), start=1):
        content = line.strip()
        if not content or content.startswith(("#", ";", "[")):
            continue
        keyed = re.match(r"^[A-Za-z_][\w.-]*\s*=(?!=)\s*(.*)$", content)
        if keyed:
            content = keyed.group(1)
        spec = requirement_spec(content, name) if content else None
        if spec is not None:
            pins.append(_pin(path, number, content, spec, name))
    return pins


def _from_pyproject(path: str, text: str, name: str) -> list[DependencyPin]:
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return []
    lines = text.splitlines()
    used: set[int] = set()
    pins = []

    project = data.get("project") if isinstance(data.get("project"), dict) else {}
    strings: list[object] = list(project.get("dependencies", []) or [])
    for group in (project.get("optional-dependencies") or {}).values():
        strings.extend(group or [])
    for group in (data.get("dependency-groups") or {}).values():
        strings.extend(group or [])
    for item in strings:
        if not isinstance(item, str):
            continue
        spec = requirement_spec(item, name)
        if spec is None:
            continue
        quoted = (f'"{item}"', f"'{item}'")
        line = _find_line(lines, lambda text: any(q in text for q in quoted), used)
        pins.append(_pin(path, line, item, spec, name))

    tool = data.get("tool") if isinstance(data.get("tool"), dict) else {}
    poetry = tool.get("poetry") if isinstance(tool.get("poetry"), dict) else {}
    tables = [
        ("tool.poetry.dependencies", poetry.get("dependencies")),
        ("tool.poetry.dev-dependencies", poetry.get("dev-dependencies")),
    ]
    for group_name, group in (poetry.get("group") or {}).items():
        if isinstance(group, dict):
            tables.append((f"tool.poetry.group.{group_name}.dependencies", group.get("dependencies")))
    for header, table in tables:
        if not isinstance(table, dict):
            continue
        for key, value in table.items():
            if _normalize(key) != name:
                continue
            pattern = re.compile(rf"""^\s*["']?{re.escape(key)}["']?\s*=""")
            line = _find_line(lines, lambda text: bool(pattern.match(text)), used, after=header)
            pins.append(_pin(path, line, lines[line - 1].strip(), _poetry_spec(value), name))
    return pins


_READERS: dict[str, Callable[[str, str, str], list[DependencyPin]]] = {
    "requirements": _from_requirements,
    "pyproject": _from_pyproject,
    "setup.py": _from_setup_py,
    "setup.cfg": _from_setup_cfg,
}


def _find_line(
    lines: list[str], matches: Callable[[str], bool], used: set[int], after: str | None = None
) -> int:
    start = 0
    if after is not None:
        header = re.compile(rf"^\s*\[\s*{re.escape(after)}\s*\]")
        start = next((i + 1 for i, text in enumerate(lines) if header.match(text)), 0)
    for first in (start, 0):
        for index in range(first, len(lines)):
            if index + 1 not in used and matches(lines[index]):
                used.add(index + 1)
                return index + 1
    return 1
