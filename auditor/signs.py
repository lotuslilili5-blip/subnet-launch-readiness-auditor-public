"""What a repository says about the program of a role, besides the program's own file.

``role_starts`` sorts the commands of the launch files and documents that start a
role: those that lead to a Python file here, those whose program is not here or not
Python, and those that name a Python file which is missing. ``unclear_signs`` lists,
the clearest first, what shows that the program exists although static Python
evidence cannot judge it. Such a sign makes a warning, never a pass.

A command can hold secrets: only its file, its line and its kind are shown.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path

from auditor.documents import companion, documents, submission
from auditor.files import Repo, entry_excluded, posix, vendored
from auditor.launchers import ROLES, Reader, Start, find_starts, handed_on, role_in, words_of
from auditor.model import Evidence, evidence

try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - Python 3.11+ has tomllib
    tomllib = None  # type: ignore[assignment]

_CLEAREST = {"program": 0, "argument": 1, "name": 2, "launch file": 3}
# A command under a heading such as "Validators" starts the role only when it starts something at all.
_START_VERBS = {"run", "start", "serve", "deploy", "up", "launch", "mine", "validate"}
# These start something by its name: the file that says what has to be here.
_DEFINED_IN = {
    "docker compose": re.compile(r"(?i)(?:.*[.-])?compose[\w.-]*\.ya?ml"),
    "docker-compose": re.compile(r"(?i)(?:.*[.-])?compose[\w.-]*\.ya?ml"),
    "make": re.compile(r"(?i)(?:gnu)?makefile"),
    "just": re.compile(r"(?i)\.?justfile"),
    "task": re.compile(r"(?i)taskfile\.ya?ml"),
    "npm": re.compile(r"package\.json"),
    "pnpm": re.compile(r"package\.json"),
    "yarn": re.compile(r"package\.json"),
    "honcho": re.compile(r"Procfile[\w.-]*"),
    "foreman": re.compile(r"Procfile[\w.-]*"),
    "overmind": re.compile(r"Procfile[\w.-]*"),
}
# Names that were given on a computer, not in this repository.
_ELSEWHERE = {"pm2", "systemctl", "service", "supervisorctl"}


@dataclass(frozen=True)
class RoleStarts:
    """The commands that start one role, the clearest first."""

    followed: tuple[Start, ...] = ()  # lead to a Python file of this repository
    unfollowed: tuple[Start, ...] = ()  # an image, a binary, another tool's target
    hinted: tuple[Start, ...] = ()  # only the heading above the command names the role
    missing: tuple[Start, ...] = ()  # name a file that is not here


@dataclass(frozen=True)
class Sign:
    """Something that shows a program exists, for a person to look at."""

    summary: str
    evidence: tuple[Evidence, ...]


def all_starts(repo: Repo) -> tuple[Start, ...]:
    """The starts of the launch files, then those of the documents."""
    return repo.once("starts", _all_starts)


def _all_starts(repo: Repo) -> tuple[Start, ...]:
    launch_files = [start for start in find_starts(repo) if not foreign(repo, start.path)]
    reader = Reader(repo)
    written = [start for document in documents(repo) for start in document.starts(repo, reader)]
    clear = [start for start in written if start.by in {"program", "argument"}]
    others = [start for start in written if start.by not in {"program", "argument"}]
    return (*handed_on([*launch_files, *clear]), *others)


def role_starts(repo: Repo, role: str) -> RoleStarts:
    followed: list[Start] = []
    unfollowed: list[Start] = []
    hinted: list[Start] = []
    missing: list[Start] = []
    for start in all_starts(repo):
        written = start.kind == "document"
        if start.role != role or start.helper or (written and start.by == "launch file"):
            continue
        if start.missing:
            missing.append(start)
        elif written and start.by == "name":
            if _starts_something(start):
                hinted.append(start)
        elif start.target is not None:
            followed.append(start)
        elif _has_a_program(repo, start):
            unfollowed.append(start)
    followed.sort(key=lambda start: (_CLEAREST[start.by], start.kind == "document"))
    unfollowed.sort(key=lambda start: start.kind == "document")
    return RoleStarts(tuple(followed), tuple(unfollowed), tuple(hinted), tuple(missing))


def _starts_something(start: Start) -> bool:
    first = start.args[0].lower() if start.args else ""
    if first and not first.startswith("-"):
        return first in _START_VERBS
    return start.target is not None or start.program.endswith((".sh", ".bash"))


def _has_a_program(repo: Repo, start: Start) -> bool:
    """Whether the command says enough to count as a sign without its program."""
    if start.program in _ELSEWHERE:
        return False
    if start.script is not None:
        return start.by != "launch file"
    if needed := _DEFINED_IN.get(start.program):
        names = [name.lower() for name in start.args if role_in(name) == start.role]
        texts = [
            (rel.name + "\n" + (repo.text(rel) or "")).lower()
            for rel in repo.files
            if needed.fullmatch(rel.name)
        ]
        return any(name.rsplit("/", 1)[-1] in text for name in names for text in texts)
    if re.search(r"\.(?:c?js|mjs|json|ya?ml)$", start.program):  # pm2 start apps.config.js
        return any(rel.name == start.program for rel in repo.files)
    return True


# --- projects inside the repository ---------------------------------------------------------------


def foreign(repo: Repo, rel: Path, role: str | None = None) -> bool:
    """Whether the file belongs to a project of its own that is not part of this subnet.

    Independently packaged subprojects must not lend each other a miner or a validator.
    The root's own workspace members and a project folder named after the role belong here.
    """
    projects, members = repo.once("projects", _projects)
    for folder in rel.parents:
        if folder in projects and not _member(folder, members):
            name = folder.name.lower()
            if not any(name in {own, f"{own}s"} for own in ((role,) if role else ROLES)):
                return True
    return False


def _projects(repo: Repo) -> tuple[frozenset[Path], tuple[str, ...]]:
    folders = frozenset(
        rel.parent for rel in repo.files if rel.name == "pyproject.toml" and rel.parent != Path(".")
    )
    members: tuple[str, ...] = ()
    text = repo.text(Path("pyproject.toml"))
    if folders and text and tomllib is not None:
        try:
            table = tomllib.loads(text).get("tool", {}).get("uv", {}).get("workspace", {}).get("members", [])
            members = tuple(item for item in table if isinstance(item, str))
        except (tomllib.TOMLDecodeError, AttributeError, TypeError, RecursionError):
            members = ()
    return folders, members


def _member(folder: Path, patterns: tuple[str, ...]) -> bool:
    for pattern in patterns:
        parts = [part for part in pattern.split("/") if part not in {"", "."}]
        if len(parts) == len(folder.parts) and all(map(fnmatchcase, folder.parts, parts)):
            return True
    return False


# --- signs ------------------------------------------------------------------------------------------


def unfollowed_sign(role: str, starts: RoleStarts) -> Sign | None:
    """A command starts the role, but its program is not Python code of this repository."""
    if not starts.unfollowed:
        return None
    first = starts.unfollowed[0]
    return Sign(
        f"A command starts the {role}, but its program cannot be followed to Python code in this "
        f"repository (an image, a binary, a script or another tool's target); verify manually what "
        f"starts at {posix(first.path)}:{first.line}.",
        tuple(shown(start, role) for start in starts.unfollowed[:3]),
    )


def weak_signs(repo: Repo, role: str, starts: RoleStarts) -> Iterator[Sign]:
    """Native code, a separate repository, or miners who hand in their work; the clearest first."""
    if native := native_sign(repo, role):
        yield native
    if place := companion(repo, role):
        yield Sign(
            f"No {role} program found here. The documentation names a separate repository for the "
            f"{role}, which this audit does not read; verify manually that it holds the {role}.",
            (place,),
        )
    # A documented miner program that is missing is no subnet without a miner program.
    if role == "miner" and not starts.missing and (place := submission(repo)):
        yield Sign(
            "No miner program found here. The documentation says that miners hand in their work instead "
            "of running a program from this repository; verify manually that this is how miners take part.",
            (place,),
        )


def shown(start: Start, role: str) -> Evidence:
    """Where a command stands and what it does, without its text."""
    kind = "documented command" if start.kind == "document" else start.kind
    if start.missing:
        name = start.missing if re.fullmatch(r"[\w./-]{1,120}", start.missing) else "a file"
        return evidence(posix(start.path), start.line, f"{kind} starts {name}, which is not here")
    if start.target is None:
        return evidence(
            posix(start.path), start.line, f"{kind} starts the {role} (its program is not analysed)"
        )
    return evidence(posix(start.path), start.line, f"{kind} starts it for the {role}")


# --- native code --------------------------------------------------------------------------------------

_NATIVE = {
    ".go": ("Go", re.compile(r"(?m)^func main\(\)")),
    ".rs": ("Rust", re.compile(r"(?m)^[ \t]*(?:pub\s+)?(?:async\s+)?fn main\(")),
    ".java": ("Java", re.compile(r"static\s+void\s+main\s*\(")),
    ".kt": ("Kotlin", re.compile(r"(?m)^[ \t]*fun main\(")),
    ".cs": ("C#", re.compile(r"static\s+(?:async\s+)?\S+\s+Main\s*\(")),
    ".cpp": ("C++", re.compile(r"(?m)^[ \t]*int\s+main\s*\(")),
    ".cc": ("C++", re.compile(r"(?m)^[ \t]*int\s+main\s*\(")),
}
_NATIVE_ASIDE = {"tests", "test", "vendor", "examples", "example", "benches", "bench", "fuzz", "xtask"}


def native_code(repo: Repo) -> tuple[dict[str, int], list[tuple[str, Path, int]]]:
    """Source files per language, Python included, and the native programs: (language, file, line)."""
    return repo.once("native", _native_code)


def _counts(rel: Path) -> bool:
    return (
        not entry_excluded(rel)
        and not vendored(rel)
        and not {"tests", "test"} & {p.lower() for p in rel.parts[:-1]}
    )


def _native_code(repo: Repo) -> tuple[dict[str, int], list[tuple[str, Path, int]]]:
    counts: dict[str, int] = {}
    mains: list[tuple[str, Path, int]] = []
    for rel in repo.files:
        if not _counts(rel):
            continue
        folders = {part.lower() for part in rel.parts[:-1]}
        suffix = rel.suffix.lower()
        if suffix == ".py":
            counts["Python"] = counts.get("Python", 0) + 1
            continue
        if suffix not in _NATIVE:
            continue
        language, pattern = _NATIVE[suffix]
        counts[language] = counts.get(language, 0) + 1
        text = repo.text(rel) or ""
        match = pattern.search(text)
        # build.rs prepares the build of a Rust package; it is no program of the subnet.
        if match and rel.name != "build.rs" and not folders & _NATIVE_ASIDE:
            mains.append((language, rel, text.count("\n", 0, match.start()) + 1))
    return counts, mains


@dataclass(frozen=True)
class Native:
    language: str
    count: int
    evidence: Evidence


def mainly_native(repo: Repo) -> Native | None:
    """The other language that more of the source files are written in than in Python."""
    counts, mains = native_code(repo)
    others = {name: count for name, count in counts.items() if name != "Python"}
    if not others:
        return None
    language = max(others, key=lambda name: others[name])
    if others[language] <= counts.get("Python", 0):
        return None
    main = next(((rel, line) for name, rel, line in mains if name == language), None)
    suffixes = {suffix for suffix, (name, _pattern) in _NATIVE.items() if name == language}
    first = next(rel for rel in repo.files if rel.suffix.lower() in suffixes and _counts(rel))
    rel, line = main or (first, 1)
    return Native(
        language, others[language], evidence(posix(rel), line, f"{language} source file (not analysed)")
    )


def native_sign(repo: Repo, role: str, named: bool = False) -> Sign | None:
    """A native program named after the role; without ``named`` also any in a mainly native repository."""
    counts, mains = native_code(repo)
    other = next(name for name in ROLES if name != role)

    def speaks_of(rel: Path, who: str) -> bool:
        return any(role_in(part) == who for part in rel.with_suffix("").parts)

    python = counts.get("Python", 0)
    chosen = []
    for language, rel, line in mains:
        own = speaks_of(rel, role) and not words_of(rel.stem) & {"test", "bench", "mock"}
        mainly = counts[language] > python and counts[language] == max(counts.values())
        if own or (mainly and not named):
            order = (
                not own,
                speaks_of(rel, other),
                rel.stem.lower() not in {"main", "program"},
                len(rel.parts),
            )
            chosen.append((order, posix(rel), language, line, own))
    if not chosen:
        return None
    _order, path, language, line, own = min(chosen)
    why = "a program named after the role" if own else "a native main"
    return Sign(
        f"No Python {role} entrypoint. The repository has {counts[language]} {language} source files with "
        f"{why}; static entrypoint evidence for code that is not Python is not supported; verify manually "
        f"where the {role} starts.",
        (evidence(path, line, f"{language} main (not analysed)"),),
    )
