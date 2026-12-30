"""The second witness: what the code of the newer version does that the older one did not.

Only what git holds is read; no code of the repository is run. A change that this cannot read is named as unread,
and other changed code is named without a judgement: silence never means "safe".
"""

from __future__ import annotations

import ast
import json
import os
import re
import tempfile
import tomllib
import warnings
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, replace
from pathlib import Path, PurePosixPath

from auditor.dependencies import _declared, normalized
from auditor.files import Repo, load_repo
from auditor.launchers import Start, find_starts, launch_kind
from auditor.model import AuditError
from auditor.secrets import has_key_material
from auditor.testsuite import is_test_path
from auditor.update import versions, words
from auditor.update.config import config_facts, is_config
from auditor.update.facts import CODE, MONEY, NEEDED, POWERS, REST, RULES, RUNNING, SETTING, Fact, facts

NO_CODE, CHANGED, LOOK, STOP = "NO CODE CHANGED", "CODE CHANGED", "LOOK FIRST", "STOP"
SDK = ("bittensor", "async-substrate-interface", "scalecodec")
_ASIDE = {
    "docs",
    "doc",
    "examples",
    "example",
    ".github",
    "web",
    "website",
    "dashboard",
    "frontend",
    "static",
    "fixtures",
}
_FOR_AUTHORS = re.compile(r"(?i)requirements.*(?:dev|test|lint|docs)|(?:dev|test|lint|docs).*requirements")
_HARMLESS = re.compile(
    r"(?i)\.(?:mdx?|rst|svg|png|jpe?g|gif|ico|webp|css|scss|html|map|woff2?|ttf|mp4|pdf|csv|lock)$|"
    r"(?:^|/)(?:licen[cs]e|notice|codeowners|makefile|authors|\.git\w*|\.\w+ignore|\.editorconfig|\.pre-commit[\w.-]*)$"
)
_IMAGE = re.compile(r"(?m)^\s*(?:image:|FROM(?:\s+--platform=\S+)?)\s+[\"']?([^\s\"'#]+)")
_DATABASE = re.compile(r"(?i)(?:^|/)(?:migrations?|alembic)/(?:.*/)?[^/]+\.(?:sql|py)$")
_LOCKS = ("uv.lock", "poetry.lock")
_MOST_FILES = 3000
_LONG = 120  # characters of a value that is a text or a table


_LABELS = (
    "version",
    "description",
    "authors",
    "maintainers",
    "keywords",
    "classifiers",
    "urls",
    "readme",
    "license",
)
_THEIR_TOOLS = {
    "black",
    "ruff",
    "isort",
    "mypy",
    "pyright",
    "pytest",
    "coverage",
    "pylint",
    "flake8",
    "codespell",
    "commitizen",
    "bumpversion",
    "semantic_release",
    "towncrier",
}


@dataclass(frozen=True)
class Item:
    topic: str
    what: str
    before: str | None
    after: str | None
    path: str
    line: int
    # "" for a value that changed; "new", "gone", "code", "text", "image", "database"; "optional" is not demanded
    kind: str = ""
    told: bool | None = None  # whether the authors say anything that touches it; None: not asked or not known
    fresh: bool = False  # the whole file is new: it does something only where older code starts it


@dataclass(frozen=True)
class Leaflet:
    target: str
    old: str
    new: str
    changed: int  # files
    words: words.Words
    items: tuple[Item, ...]
    unread: tuple[str, ...]  # what changed and cannot be read here
    same: tuple[str, ...]  # what was read and does and needs the same as before
    aside: int  # tests, documents, pictures, web pages
    verdict: str


class _LaunchTree(Repo):
    """Only committed launcher text and Python paths. Never fall back to the working tree."""

    def text(self, rel: Path) -> str | None:
        return self._cache.get(rel)


_ROLE_GUARD = re.compile(
    r'(?:if|elif)\s+\[\s+(?P<q>"?)\$(?:\{[A-Za-z_]\w*\}|[A-Za-z_]\w*)(?P=q)\s+==?\s+'
    r"""(?P<quote>["']?)(?P<role>miner|validator)(?P=quote)\s+\]\s*;\s*then"""
)


def _branch(lines: list[str], line: int) -> str | None:
    """Only the first command under a literal role check, optionally after a simple status message."""
    at = line - 2
    if at >= len(lines):
        return None
    if at >= 0 and re.fullmatch(r'echo\s+"[\w .-]+"', lines[at].strip()):
        at -= 1
    guard = _ROLE_GUARD.fullmatch(lines[at].strip()) if at >= 0 else None
    return guard["role"] if guard else None


def _targets(root: Path, version: str, names: list[str]) -> dict[tuple[Path, str], Start]:
    sources = {Path(name): text for name, text in versions.texts(root, version, names).items() if text}
    if not sources:
        return {}
    paths = list(sources)
    for entry in versions.git(root, "ls-tree", "-r", "-z", version).split(b"\0"):
        if entry.startswith(b"100") and entry.endswith(b".py"):
            paths.append(Path(os.fsdecode(entry.partition(b"\t")[2])))
    grouped: dict[tuple[Path, str], list[Start]] = {}
    scripts = {path: text.splitlines() for path, text in sources.items() if text and launch_kind(path) == "shell script"}
    for start in find_starts(_LaunchTree(root, tuple(paths), sources)):
        if start.path in scripts and not start.role and start.line > 0:
            start = replace(start, role=_branch(scripts[start.path], start.line))
        if start.path in sources and start.role in ("miner", "validator"):
            grouped.setdefault((start.path, start.role), []).append(start)
    return {key: group[0] for key, group in grouped.items()
            if len(group) == 1 and group[0].target and not group[0].helper}


def _launch_changes(root: Path, old: str, new: str, changed: list[str]) -> Iterator[Item]:
    names = [name for name in changed if launch_kind(Path(name))]
    if not names:
        return
    before, after = _targets(root, old, names), _targets(root, new, names)
    for key in sorted(before.keys() & after.keys()):
        previous, current = before[key], after[key]
        if previous.name and current.name and previous.name != current.name:
            continue
        if previous.target != current.target:
            yield Item(RUNNING, f"{current.role} launch target", str(previous.target), str(current.target),
                       str(current.path), current.line, "launch")


def read(
    root: str | Path, old: str, new: str = "HEAD", *, target: str = "", history: Path | None = None
) -> Leaflet:
    root = Path(root)
    old, new = versions.commit(root, old), versions.commit(root, new)
    changed = versions.changed(root, old, new)
    if len(changed) > _MOST_FILES:
        raise AuditError(f"{len(changed)} files differ, more than the {_MOST_FILES} that are read at once")
    telling = [name for name in changed if not _aside(name)]
    database = [name for name in telling if _DATABASE.search(name)]
    wanted = [name for name in telling if _readable(name) and name not in database]
    before, after = versions.texts(root, old, wanted), versions.texts(root, new, wanted)
    unread = {name for name in telling if name not in [*wanted, *database] and not _HARMLESS.search(name)}
    unread |= {name for name, text in {**before, **after}.items() if text is None}
    unread |= {*wanted} - {*before, *after}  # a link to another file, or another repository inside this one
    then, now = _facts(before, unread), _facts(after, unread)
    asked = list(_requirements(before, after))
    known = {normalized(one.what) for one in asked}
    items = [Item(RUNNING, "the database", None, None, name, 0, "database") for name in database]
    items += [*asked, *_locked(before, after, known, unread), *_images(before, after), *_compared(then, now)]
    items += _launch_changes(root, old, new, telling)
    items += _other_lines(before, after, {one.path for one in items} | unread)
    told = {one.path for one in items if one.what not in (REST, "the whole file()")}
    items = [one for one in items if one.what not in (REST, "the whole file()") or one.path not in told]
    named = {one.path for one in items} | unread
    same = [name for name in wanted if name not in named]
    said = words.read(root, old, new, changed, history)
    items = [_with_witness(one, said) for one in items]
    order = [MONEY, RULES, POWERS, RUNNING, CODE]
    items.sort(key=lambda one: (order.index(one.topic), one.fresh, one.kind == "code"))
    return Leaflet(target or str(root), old, new, len(changed), said, tuple(items), tuple(sorted(unread)),
                   tuple(same), len(set(changed) - named - set(same)), _verdict(items, unread))  # fmt: skip


def _aside(name: str) -> bool:
    """Tests, documents, examples and web pages: nothing of them decides what a miner or a validator does."""
    path = PurePosixPath(name)
    if _FOR_AUTHORS.search(path.name):
        return True
    return is_test_path(Path(name)) or any(part.lower() in _ASIDE for part in path.parts[:-1])


def _readable(name: str) -> bool:
    return name.endswith(".py") or _manifest(name) or _starts_images(name) or is_config(name) or _lock(name)


def _verdict(items: list[Item], unread: set[str]) -> str:
    """STOP only for what no honest update needs unannounced: the key and a new address in one file."""
    powers: dict[str, set[str]] = {}
    for one in items:
        if one.topic == POWERS:
            powers.setdefault(one.path, set()).add(one.what.partition(" ")[0])
    if any({"reads", "talks"} <= found for found in powers.values()):
        return STOP
    if unread or any(one.topic != CODE and one.kind != "optional" for one in items):
        return LOOK
    return CHANGED if items else NO_CODE


def _with_witness(one: Item, said: words.Words) -> Item:
    """Whether the authors mention it: asked for changes to rewards and powers, and for another image."""
    if one.kind == "image":
        told = words.mentions(said, one.what + " release version digest deploy")
    elif one.topic not in (MONEY, POWERS):
        return one
    elif one.what.endswith("()"):
        if one.kind != "code":
            return one  # a name of a function is too little to say that nobody spoke of it
        told = words.mentions(said, one.what) or words.speaks_of_rewards(said)
    else:
        told = words.mentions(said, one.what, one.after)
        if told is False and one.what.startswith("starts a program"):
            told = words.speaks_of_updating_itself(said)
    return replace(one, told=told)


# --------------------------------------------------------------------------
# values, settings, powers and code
# --------------------------------------------------------------------------


def _facts(texts: dict[str, str | None], unread: set[str]) -> dict[str, list[Fact]]:
    found = {}
    for name, text in texts.items():
        if text is None:
            continue
        try:
            if name.endswith(".py"):
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    tree = ast.parse(text)
                found[name] = facts(tree, name)
            elif is_config(name):
                known = config_facts(text, name)
                if _starts_images(name):  # the image itself is told by _images
                    known = [one for one in known if not one.what.endswith(".image")]
                found[name] = known
        except (SyntaxError, ValueError, RecursionError, MemoryError):
            unread.add(name)
    return found


def _compared(then: dict[str, list[Fact]], now: dict[str, list[Fact]]) -> Iterator[Item]:
    """What differs, file by file; what only moved to another file is no change."""
    stood = Counter(one[:3] for found in then.values() for one in found)
    stands = Counter(one[:3] for found in now.values() for one in found)
    names = {one[:2] for one in stands}
    seen = set()
    for path in sorted({*then, *now}):
        old, new = _by_name(then.get(path, ())), _by_name(now.get(path, ()))
        for key, given in new.items():
            topic, what = key
            had = old.get(key, [])
            values, had_values = {one.value for one in given}, {one.value for one in had}
            fresh = [one for one in given if one.value not in had_values and (had or not stood[one[:3]])]
            lost = [one for one in had if one.value not in values]
            if not fresh or (topic, what, fresh[0].value) in seen:
                continue
            code = what.endswith("()")
            kind = ("code" if had else "new") if code else "" if lost else "new"
            if kind == "new" and (topic == SETTING or what.endswith("=)")):
                continue  # the code that uses it is new as well
            if path not in then and what.startswith("--") and topic == RUNNING:
                continue  # an option of a program that nobody starts yet
            seen.add((topic, what, fresh[0].value))
            before = _shown(what, lost) if lost and not code else None
            after = None if code else _shown(what, fresh)
            if topic == RUNNING and kind == "new" and after != NEEDED:
                kind = "optional"
            if not kind and max(len(one.value or "") for one in [*fresh, *lost]) > _LONG:
                kind, before, after = "text", None, None
            shown = RUNNING if topic == SETTING else topic
            yield Item(shown, what, before, after, path, fresh[0].line, kind, fresh=path not in then)
        for key, had in old.items():
            topic, what = key
            if topic in (MONEY, RULES) and key not in names and not what.endswith("=)"):
                value = None if what.endswith("()") else _shown(what, had)
                yield Item(topic, what, value, None, path, 0, "gone")


def _by_name(found: list[Fact]) -> dict[tuple[str, str], list[Fact]]:
    into: dict[tuple[str, str], list[Fact]] = {}
    for one in found:
        into.setdefault(one[:2], []).append(one)
    return into


def _shown(name: str, found: list[Fact]) -> str | None:
    """The value; where one name stands for several, all of them."""
    values = list(dict.fromkeys(one.value for one in found if one.value is not None))
    if not values:
        return None
    value = ", ".join(values)
    named = re.search(r"(?i)key|secret|token|passw|mnemonic|seed", name)
    if has_key_material(value) or named and has_key_material(f"secret_key = {value}"):
        return "<not shown: looks like a key>"
    return value if len(value) <= 80 else value[:77] + "..."


# --------------------------------------------------------------------------
# images and packages
# --------------------------------------------------------------------------


def _starts_images(name: str) -> bool:
    last = PurePosixPath(name).name.lower()
    return "dockerfile" in last or "compose" in last and last.endswith((".yml", ".yaml"))


def _images(before: dict[str, str | None], after: dict[str, str | None]) -> Iterator[Item]:
    """Images by name: what is inside another one cannot be seen from this repository."""
    seen = set()
    for path in sorted(before.keys() & after.keys()):
        if not _starts_images(path):
            continue
        old, new = (
            {_bare(one.group(1)): one for one in _IMAGE.finditer(text or "")}
            for text in (before[path], after[path])
        )
        for name, one in new.items():
            had = old.get(name)
            if had and had.group(1) != one.group(1) and (had.group(1), one.group(1)) not in seen:
                seen.add((had.group(1), one.group(1)))
                line = (after[path] or "").count("\n", 0, one.start(1)) + 1
                yield Item(RUNNING, f"image {name}", had.group(1), one.group(1), path, line, "image")


def _bare(image: str) -> str:
    name = image.partition("@")[0]
    folder, slash, last = name.rpartition("/")
    return folder + slash + last.partition(":")[0]


def _manifest(name: str) -> bool:
    path = PurePosixPath(name)
    return path.name in ("pyproject.toml", "setup.py", "setup.cfg") or (
        path.suffix == ".txt" and ("requirements" in path.name or path.parent.name == "requirements")
    )


def _lock(name: str) -> bool:
    return PurePosixPath(name).name in _LOCKS


def package(one: Item) -> bool:
    """Whether the item is about a package that is installed."""
    return one.topic == RUNNING and (_manifest(one.path) or _lock(one.path))


def _requirements(before: dict[str, str | None], after: dict[str, str | None]) -> Iterator[Item]:
    old, new = _asked(before), _asked(after)
    seen = set()
    for key, (spec, line) in new.items():
        path, name = key
        if (name, spec, old.get(key, ("",))[0]) in seen:
            continue
        seen.add((name, spec, old.get(key, ("",))[0]))
        if key not in old:
            yield Item(RUNNING, name, None, spec or "any version", path, line, "new")
        elif old[key][0] != spec:
            yield Item(RUNNING, name, old[key][0] or "any version", spec or "any version", path, line)
    for path, name in sorted(old.keys() - new.keys()):
        if path in after:
            yield Item(RUNNING, name, old[path, name][0] or "any version", None, path, 0, "gone")


def _other_lines(
    before: dict[str, str | None], after: dict[str, str | None], known: set[str]
) -> Iterator[Item]:
    """Files whose values say nothing new although their lines do. Of a program, its own facts tell."""
    for path in sorted({*before, *after} - known):
        old, new = before.get(path, ""), after.get(path, "")
        if path not in after:
            yield Item(CODE, "the whole file()", None, None, path, 0, "gone")
        elif not path.endswith(".py") and None not in (old, new):
            read = _built if PurePosixPath(path).name == "pyproject.toml" else _plain
            if path not in before:
                yield Item(CODE, REST, None, None, path, 0, "new", fresh=True)
            elif read(old or "") != read(new or ""):
                yield Item(CODE, REST, None, None, path, 0, "code")


def _plain(text: str) -> object:
    """The content without remarks and empty lines; of JSON without its layout."""
    try:
        return json.loads(text)
    except ValueError:
        lines = (one.rstrip() for one in text.splitlines())
        return [one for one in lines if one and not one.lstrip().startswith("#")]


def _built(text: str) -> object:
    try:
        found = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return text
    tools = found.pop("tool", None)
    tools = tools if isinstance(tools, dict) else {}
    for table in (found.get("project"), tools.get("poetry")):
        for name in _LABELS if isinstance(table, dict) else ():
            table.pop(name, None)
    return found, {name: one for name, one in tools.items() if name not in _THEIR_TOOLS and one}


def _asked(texts: dict[str, str | None]) -> dict[tuple[str, str], tuple[str, int]]:
    """(manifest, package) -> what it asks for and where. The manifests alone go into an empty folder."""
    manifests = {name: text for name, text in texts.items() if text is not None and _manifest(name)}
    found = {}
    with tempfile.TemporaryDirectory(prefix="auditor-update-") as folder:
        for name, text in manifests.items():
            path = Path(folder, name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        for path, line, name in _declared(load_repo(Path(folder)))[1]:
            lines = manifests.get(path, "").splitlines()
            text = lines[line - 1] if 0 < line <= len(lines) else ""
            spelled = "[-_.]".join(re.escape(part) for part in name.split("-"))
            match = re.search(
                rf"(?i)\b{spelled}\b(?:\[[^\]]*\])?[\"']?\s*(?:=\s*[\"'])?([=<>~!^@ ]*[^\"';#]*)", text
            )
            found[path, name] = (match.group(1).strip().rstrip(",") if match else "", line)
    return found


def _locked(
    before: dict[str, str | None], after: dict[str, str | None], known: set[str], unread: set[str]
) -> Iterator[Item]:
    """Packages whose fixed version changes although no manifest says so."""
    for path in sorted(before.keys() & after.keys()):
        if not _lock(path):
            continue
        try:
            old, new = (_fixed(text or "") for text in (before[path], after[path]))
        except (tomllib.TOMLDecodeError, AttributeError, TypeError, KeyError):
            unread.add(path)
            continue
        for name in sorted(old.keys() & new.keys() - known):
            if old[name] != new[name]:
                known.add(name)
                yield Item(RUNNING, name, old[name], new[name], path, 0)


def _fixed(text: str) -> dict[str, str]:
    versions_: dict[str, set[str]] = {}
    for one in tomllib.loads(text).get("package", []):
        if "version" in one:
            versions_.setdefault(normalized(one["name"]), set()).add(str(one["version"]))
    return {name: ", ".join(sorted(found)) for name, found in versions_.items()}
