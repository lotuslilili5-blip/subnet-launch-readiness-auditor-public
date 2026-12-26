"""Whether the declared dependencies say which version they need, themselves or in a lock file."""

from __future__ import annotations

import ast
import json
import posixpath
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from auditor.files import Repo, beside, posix, vendored
from auditor.model import FAIL, PASS, WARN, Check, evidence, make_check, miss
from auditor.signs import mainly_native
from auditor.testsuite import is_test_path

_MANIFESTS = {"constraints.txt", "pyproject.toml", "setup.py", "setup.cfg", "pipfile"}
_REQUIREMENTS = re.compile(r"(?:^|[-_.])requirements(?:[-_.]|$)")
_MOST_FILES = 200  # that one requirements file may lead to
_LOCKS = ("uv.lock", "poetry.lock", "pdm.lock", "pylock.toml", "Pipfile.lock")
_NAMED = re.compile(r"(?P<name>[A-Za-z0-9][\w.-]*)\s*(?:\[[^\]]*\])?\s*(?P<rest>.*)")
_ADDRESS = re.compile(r"(?:\w+\+)?\w+://")
_REVISION = re.compile(r"(?:\w+\+)?\w+://[^/\s]+/[^@#\s]+@([^#\s]+)")
_ONE_FILE = re.compile(r"(?i)\.(?:whl|zip|tgz|tar\.\w+)(?:[#?]|$)")
_BRANCH = re.compile(
    r"(?i)refs/heads/.*|(?:origin/)?(?:main|master|dev|devel|develop|development|trunk|staging|latest|head|nightly|next)"
)


@dataclass(frozen=True)
class Requirement:
    name: str
    path: str
    line: int
    versioned: bool
    branch: bool = False


@dataclass
class _Found:
    """What one manifest declares, and the places that cannot be read."""

    requirements: list[Requirement] = field(default_factory=list)
    unclear: list[tuple[str, int, str]] = field(default_factory=list)
    own: set[str] = field(default_factory=set)  # the names under which this repository is a package itself


def check_deps_versioned(repo: Repo) -> Check:
    check = ("deps_versioned", "Dependencies versioned", "structure")
    manifests, declared, unclear, own = _declared(repo)
    requirements = [one for one in declared.values() if one.name not in own]
    if not requirements:
        if unclear:
            message = "A dependency manifest exists but versions could not be confirmed."
            return make_check(*check, WARN, message, [evidence(*unclear[0])])
        if native := mainly_native(repo):
            summary = (
                f"No Python dependencies are declared. The repository has {native.count} {native.language} "
                "source files, whose dependencies are not analysed; verify manually."
            )
            return make_check(*check, WARN, summary, [native.evidence])
        if not manifests:
            return miss(*check, "No requirements.txt, pyproject.toml, setup.py, setup.cfg, or Pipfile.")
        message = "Dependency manifests declare no third-party requirements."
        return make_check(*check, FAIL, message, [evidence(posix(manifests[0]), 1, "no requirements parsed")])

    requirements.sort(key=lambda one: (_order(Path(one.path)), one.line))
    count = len(requirements)
    locked = {one: lock for one in requirements if not one.versioned and (lock := _lock(repo, one))}
    loose = [one for one in requirements if not one.versioned and one not in locked]
    if loose:
        reason = "follows a branch, not a version" if loose[0].branch else "without version"
        shown = [evidence(loose[0].path, loose[0].line, f"requirement {reason}")]
        if len(loose) == count:
            return make_check(*check, FAIL, "Dependencies are declared without version specifiers.", shown)
        message = f"{len(loose)} of {count} declared requirements carry no version."
        return make_check(*check, WARN, message, shown)
    shown = [evidence(requirements[0].path, requirements[0].line, "versioned requirement")]
    if not locked:
        return make_check(
            *check, PASS, f"All {count} declared requirements carry a version specifier.", shown
        )
    files = sorted({posix(lock) for lock in locked.values()})
    message = (
        f"All {count} declared requirements carry a version, {len(locked)} of them in {', '.join(files)}."
    )
    return make_check(
        *check, PASS, message, [*shown, *(evidence(name, 1, "fixes the versions") for name in files)]
    )


def _declared(repo: Repo) -> tuple[list[Path], dict[tuple[str, int, str], Requirement], list, set[str]]:
    """The manifests, what they declare, the places that cannot be read, and the repository's own names."""
    manifests = [
        rel for rel in repo.files if _is_manifest(rel) and not vendored(rel) and not is_test_path(rel)
    ]
    declared, unclear, own = {}, [], set()
    for rel in sorted(manifests, key=_order):
        text = (repo.text(rel) or "").lstrip("\ufeff")
        found = _read(repo, rel, text)
        unclear.extend(found.unclear)
        declared.update({(one.path, one.line, one.name): one for one in found.requirements})
        own |= found.own
    return manifests, declared, unclear, own


def declared_names(repo: Repo) -> frozenset[str]:
    """The packages that the repository asks for, by their normalized names."""
    return repo.once("declared names", lambda repo: frozenset(key[2] for key in _declared(repo)[1]))


def _is_manifest(rel: Path) -> bool:
    if rel.name.lower() in _MANIFESTS:
        return True
    named = rel.parent.name.lower() == "requirements" or _REQUIREMENTS.search(rel.stem.lower())
    return rel.suffix.lower() == ".txt" and bool(named)


def _order(rel: Path) -> tuple[bool, int, bool, str]:
    """The manifest of the program itself first."""
    main = rel.name.lower() in {"pyproject.toml", "requirements.txt"}
    return beside(rel), len(rel.parts), not main, posix(rel)


def normalized(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _lock(repo: Repo, requirement: Requirement) -> Path | None:
    """The nearest lock file, if it holds the package; none for requirements.txt, which pip reads alone."""
    manifest = Path(requirement.path)
    if manifest.suffix.lower() == ".txt":
        return None
    for folder in manifest.parents:
        locks = {folder / name: names for name in _LOCKS if (names := _packages(repo, folder / name))}
        if locks:
            return next((rel for rel, names in locks.items() if requirement.name in names), None)
    return None


def _packages(repo: Repo, rel: Path) -> frozenset[str]:
    """The packages that a lock file names; none when there is no such file."""

    def read(repo: Repo) -> frozenset[str]:
        if repo.abs(rel).is_symlink():
            return frozenset()
        text = repo.text(rel)
        if text is None:
            text = (repo.large(rel) or b"").decode("utf-8", errors="replace")
        if rel.name != "Pipfile.lock":
            return frozenset(map(normalized, re.findall(r'(?m)^name\s*=\s*"([^"\n]+)"', text)))
        try:
            data = json.loads(text or "{}")
        except (ValueError, RecursionError):
            return frozenset()
        groups = [data.get(group) for group in ("default", "develop")] if isinstance(data, dict) else []
        return frozenset(normalized(name) for group in groups if isinstance(group, dict) for name in group)

    return repo.once(("lock file", rel), read)


def _read(repo: Repo, rel: Path, text: str) -> _Found:
    name = rel.name.lower()
    if name == "setup.py":
        return _from_setup_py(repo, rel, text)
    if name == "setup.cfg":
        return _from_setup_cfg(rel, text)
    if name in {"pyproject.toml", "pipfile"}:
        return _from_toml(rel, text)
    return _from_requirements(repo, rel, text, set())


def _requirement(text: str, path: str, line: int) -> Requirement | None:
    """A requirement as pip writes it; None when it is a package beside this one, or no requirement."""
    body = text.split(";", 1)[0].strip()
    if _ADDRESS.match(body):
        return _from_address("", body, path, line)
    match = _NAMED.fullmatch(body)
    if match is None or match["name"].lower() == "python":
        return None
    name, rest = normalized(match["name"]), match["rest"].strip()
    if rest.startswith("@"):
        return _from_address(name, rest[1:].strip(), path, line)
    if rest.startswith("(") and rest.endswith(")"):
        rest = rest[1:-1].strip()
    if rest and rest[0] not in "=<>!~":
        return None
    return Requirement(name, path, line, bool(re.search(r"\d", rest)))


def _from_address(name: str, address: str, path: str, line: int) -> Requirement | None:
    if address.startswith("file:"):
        return None
    if not name:
        egg = re.search(r"[#&]egg=([\w.-]+)", address)
        last = re.split(r"[@#?]", address.rstrip("/").rsplit("/", 1)[-1])[0]
        name = normalized(egg[1] if egg else last.removesuffix(".git"))
    revision = _REVISION.match(address)
    branch = revision is not None and _BRANCH.fullmatch(revision[1]) is not None
    versioned = bool(_ONE_FILE.search(address)) or (revision is not None and not branch)
    return Requirement(name, path, line, versioned, branch)


def _from_requirements(repo: Repo, rel: Path, text: str, seen: set[Path]) -> _Found:
    found, path = _Found(), posix(rel)
    seen.add(rel)
    for number, raw in enumerate(text.splitlines(), start=1):
        line = re.split(r"(?:^|\s)#", raw, maxsplit=1)[0].split(" --", 1)[0].rstrip("\\").strip()
        if include := re.fullmatch(r"(?:-r|--requirement)[\s=]*(\S.*)", line):
            child = Path(posixpath.normpath(posixpath.join(rel.parent.as_posix(), include[1])))
            inside = not child.is_absolute() and ".." not in child.parts
            child_text = repo.text(child) if inside else None
            if child_text is None:
                found.unclear.append((path, number, "unavailable requirements include"))
            elif child not in seen and len(seen) < _MOST_FILES:
                nested = _from_requirements(repo, child, child_text.lstrip("\ufeff"), seen)
                found.requirements += nested.requirements
                found.unclear += nested.unclear
            continue
        line = re.sub(r"^(?:-e|--editable)[\s=]+", "", line)
        if not line or line.startswith(("-", ".", "/")):  # an option, or a folder of the repository
            continue
        requirement = _requirement(line, path, number)
        if requirement is not None:
            found.requirements.append(requirement)
        elif not _ADDRESS.search(line) and not line.lower().startswith("python"):
            found.unclear.append((path, number, "unparsed requirement"))
    return found


def _table(value: object, *keys: str) -> dict:
    for key in keys:
        value = value.get(key) if isinstance(value, dict) else None
    return value if isinstance(value, dict) else {}


def _from_toml(rel: Path, text: str) -> _Found:
    """The requirements of pyproject.toml (standard and Poetry tables) or of a Pipfile."""
    found, path = _Found(), posix(rel)
    try:
        data = tomllib.loads(text)
    except (tomllib.TOMLDecodeError, RecursionError):
        found.unclear.append((path, 1, f"{rel.name} could not be parsed"))
        return found
    places = _Places(text)
    project, poetry = _table(data, "project"), _table(data, "tool", "poetry")
    found.own = {normalized(one["name"]) for one in (project, poetry) if isinstance(one.get("name"), str)}
    sources = {normalized(name): entry for name, entry in _table(data, "tool", "uv", "sources").items()}
    groups = [project.get("dependencies"), *_table(project, "optional-dependencies").values()]
    for given in (one for group in groups if isinstance(group, list) for one in group):
        requirement = _requirement(given, path, places.quoted(given)) if isinstance(given, str) else None
        if requirement is not None and requirement.name in sources:
            requirement = _from_table(requirement, sources[requirement.name])
        if requirement is not None:
            found.requirements.append(requirement)
    tables = [_table(one, "dependencies") for one in (poetry, *_table(poetry, "group").values())]
    if rel.name.lower() == "pipfile":
        tables += [_table(data, "packages"), _table(data, "dev-packages")]
    for name, value in (item for table in tables for item in table.items() if item[0].lower() != "python"):
        version = value.get("version", "") if isinstance(value, dict) else value
        versioned = isinstance(version, str) and bool(re.search(r"\d", version))
        requirement = _from_table(Requirement(normalized(name), path, places.key(name), versioned), value)
        if requirement is not None:
            found.requirements.append(requirement)
    if not found.requirements and re.search(r"(?m)^dependencies\s*=", text):
        found.unclear.append((path, 1, "pyproject dependencies were not parsed"))
    return found


class _Places:
    """The lines on which quoted texts and keys stand; of several places each is given away once."""

    def __init__(self, text: str) -> None:
        self._quoted: dict[str, list[int]] = {}
        self._keys: dict[str, list[int]] = {}
        for number, line in enumerate(text.splitlines(), start=1):
            for match in re.finditer(r"\"([^\"]*)\"|'([^']*)'", line):
                self._quoted.setdefault(match[1] or match[2] or "", []).append(number)
            if match := re.match(r"\s*[\"']?([\w.-]+)[\"']?\s*=", line):
                self._keys.setdefault(match[1], []).append(number)

    def quoted(self, text: str) -> int:
        return self._next(self._quoted, text)

    def key(self, name: str) -> int:
        return self._next(self._keys, name)

    @staticmethod
    def _next(places: dict[str, list[int]], name: str) -> int:
        lines = places.get(name, [1])
        return lines.pop(0) if len(lines) > 1 else lines[0]


def _from_table(requirement: Requirement, entry: object) -> Requirement | None:
    """What ``{ git = …, tag = … }`` and the like say about the version; None for a package beside this one."""
    entries = [one for one in (entry if isinstance(entry, list) else [entry]) if isinstance(one, dict)]
    if any(one.get("workspace") or "path" in one for one in entries):
        return None
    if any("url" in one or ("git" in one and ("tag" in one or "rev" in one)) for one in entries):
        return Requirement(requirement.name, requirement.path, requirement.line, True)
    if any("git" in one for one in entries):
        return Requirement(requirement.name, requirement.path, requirement.line, False, True)
    if len(entries) > 1 and all(re.search(r"\d", str(one.get("version", ""))) for one in entries):
        return Requirement(requirement.name, requirement.path, requirement.line, True)
    return requirement


def _from_setup_py(repo: Repo, rel: Path, text: str) -> _Found:
    found, path = _Found(), posix(rel)
    nodes = repo.nodes(rel)
    if not nodes:
        line, _message = repo.syntax_error(rel) or (1, "")
        found.unclear.append((path, line, "setup.py could not be parsed"))
        return found
    names = {
        target.id: node.value
        for node in nodes
        if isinstance(node, ast.Assign)
        for target in node.targets
        if isinstance(target, ast.Name)
    }
    for keyword in (one for node in nodes if isinstance(node, ast.Call) for one in node.keywords):
        if keyword.arg != "install_requires":
            continue
        value = keyword.value
        value = names.get(value.id, value) if isinstance(value, ast.Name) else value
        for item in value.elts if isinstance(value, (ast.List, ast.Tuple)) else ():
            if isinstance(item, ast.Constant) and isinstance(item.value, str):
                if (requirement := _requirement(item.value, path, item.lineno)) is not None:
                    found.requirements.append(requirement)
    if not found.requirements and "install_requires" in text:
        found.unclear.append((path, 1, "install_requires was not a static list"))
    return found


def _from_setup_cfg(rel: Path, text: str) -> _Found:
    found, inside = _Found(), False
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if match := re.match(r"(?i)install_requires\s*=\s*(.*)", line):
            inside, line = True, match[1]
        elif inside and (not raw.startswith((" ", "\t")) or not line):
            inside = False
        if inside and line and (requirement := _requirement(line, posix(rel), number)) is not None:
            found.requirements.append(requirement)
    return found
