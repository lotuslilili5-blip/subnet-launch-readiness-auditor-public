"""Whether an image that is built from a Dockerfile gets the adapter with the code that imports it.

``COPY miner.py ./`` brings the miner and nothing else: once the miner takes its names from
``bittensor_v10.py``, that file has to be copied too, or the image stops at the import. Only the
sources in the repository are looked at. One that is a variable, an address or another stage says
nothing, and a file that one Dockerfile does not copy is not missed.
"""

from __future__ import annotations

import json
import posixpath
import re
import shlex
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

from ..files import Repo, posix
from . import adapter
from .deps import is_dockerfile, joined_lines

_STAGE = re.compile(r"^[ \t]*FROM[ \t].*?[ \t]AS[ \t]+(\S+)", re.I | re.M)
_FROM = re.compile(r"\s*(?:COPY|ADD)\s(?:.*?\s)?--from=(\S+)", re.I)
_COPY = re.compile(r"^\s*(?:ONBUILD\s+)?(?:COPY|ADD)\s+(.*)$", re.I | re.S)


@dataclass(frozen=True)
class Uncopied:
    path: str  # the Dockerfile
    line: int  # where it copies code that imports the adapter
    code: str
    importer: str
    missing: tuple[str, ...]  # the adapter's files that it leaves behind


def uncopied(repo: Repo, importers: Iterable[str], copies: Iterable[str]) -> list[Uncopied]:
    """One for each Dockerfile that brings an importer of the adapter without the copy it uses."""
    needed = {path: files for path in importers if (files := _standing_by(path, tuple(copies)))}
    if not needed:
        return []
    files = [posix(rel) for rel in repo.files]
    found = []
    for rel in repo.files:
        if is_dockerfile(rel) and (text := repo.text(rel)):
            for context in dict.fromkeys((".", posix(rel.parent))):  # what is built is not said in the file
                brought = _brought(repo, rel, text, context, files)
                if brought is not None:
                    problem = _first(needed, brought)
                    if problem is not None:
                        importer, missing = problem
                        found.append(Uncopied(posix(rel), *brought[importer], importer, missing))
                    break
    return found


def _standing_by(path: str, copies: tuple[str, ...]) -> tuple[str, ...]:
    """The adapter's files nearest to ``path``: in its folder or one above it, else all."""
    folder = posixpath.dirname(path)
    while True:
        near = tuple(copy for copy in copies if posixpath.dirname(copy) == folder)
        if near or not folder:
            break
        folder = posixpath.dirname(folder)
    if near:
        return near
    folders = {posixpath.dirname(copy) for copy in copies}
    return copies if len(folders) == 1 else ()  # which of them it is, is not known here


def _first(
    needed: dict[str, tuple[str, ...]], brought: dict[str, tuple[int, str]]
) -> tuple[str, tuple[str, ...]] | None:
    for importer in sorted(set(needed).intersection(brought), key=lambda path: (brought[path][0], path)):
        missing = tuple(copy for copy in needed[importer] if copy not in brought)
        if missing:
            return importer, missing
    return None


def _brought(
    repo: Repo, dockerfile: Path, text: str, context: str, files: list[str]
) -> dict[str, tuple[int, str]] | None:
    """The files that a build in ``context`` copies, with line and text of the instruction.

    None when a source is not there: then another folder is what is built.
    """
    base = "" if context == "." else f"{context}/"
    inside = [path for path in files if path.startswith(base)]
    ignored = _ignored(repo, dockerfile, context, base)
    found: dict[str, tuple[int, str]] = {}
    stages = {match[1].lower() for match in _STAGE.finditer(text)}
    for line, instruction in joined_lines(text):
        beside = _FROM.match(instruction)
        if beside and not beside[1].isdecimal() and beside[1].lower() not in stages:
            # a second folder that the build is given under this name, or a published image
            for path in files:
                if beside[1] in path.split("/")[:-1]:
                    found.setdefault(path, (line, " ".join(instruction.split())))
        for source in _sources(instruction):
            source = posixpath.normpath(source.lstrip("/") or ".")
            if source == ".":
                matched = inside
            else:
                pattern = re.compile(re.escape(base) + _glob(source) + r"(?:/.*)?\Z", re.S)
                matched = [path for path in inside if pattern.match(path)]
                there = (
                    matched or any(mark in source for mark in "*?[") or (repo.root / base / source).exists()
                )
                if not there:
                    return None
            for path in matched:
                if not ignored(path[len(base) :]):
                    found.setdefault(path, (line, " ".join(instruction.split())))
    return found


def _sources(instruction: str) -> Iterator[str]:
    """What a COPY or ADD takes from the folder that is built."""
    match = _COPY.match(instruction)
    if match is None:
        return
    words = match.group(1).strip()
    while option := re.match(r"--([\w-]+)(?:=(\S+))?\s+", words):
        if option.group(1) == "from":
            return
        words = words[option.end() :]
    if words.startswith("<<"):
        return
    try:
        parts = json.loads(words) if words.startswith("[") else shlex.split(words, comments=False)
    except ValueError:
        return
    for part in parts[:-1]:
        if isinstance(part, str) and "$" not in part and "://" not in part and not part.startswith("git@"):
            yield part


def _ignored(repo: Repo, dockerfile: Path, context: str, base: str):  # type: ignore[no-untyped-def]
    """Whether a path is left out by the ignore file: the last line that names it, or a folder above it, decides."""
    known = {posix(rel): rel for rel in repo.files}
    names = (f"{posix(dockerfile)}.dockerignore", f"{base}.dockerignore")
    rel = next((known[name] for name in names if name in known), None)
    rules = []
    for line in ((repo.text(rel) if rel is not None else None) or "").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            keep = line.startswith("!")
            pattern = posixpath.normpath(line.lstrip("!").strip().lstrip("/"))
            rules.append((keep, re.compile(_glob(pattern) + r"(?:/.*)?\Z", re.S)))

    def ignored(path: str) -> bool:
        kept = next((keep for keep, pattern in reversed(rules) if pattern.match(path)), True)
        return not kept

    return ignored


def _glob(pattern: str) -> str:
    """Docker's patterns: ``*`` stays within a folder, ``**`` does not."""
    out, index = "", 0
    while index < len(pattern):
        if pattern.startswith("**/", index):
            out, index = out + "(?:.*/)?", index + 3
        elif pattern.startswith("**", index):
            out, index = out + ".*", index + 2
        elif pattern[index] == "[" and (end := pattern.find("]", index + 2)) > 0:
            inside = pattern[index + 1 : end].replace("\\", "\\\\")
            out, index = f"{out}[{inside}]", end + 1
        else:
            out += {"*": "[^/]*", "?": "[^/]"}.get(pattern[index], re.escape(pattern[index]))
            index += 1
    return out


def names(paths: Iterable[str]) -> str:
    return " and ".join(sorted(paths, key=lambda path: (posixpath.basename(path) != adapter.CORE, path)))
