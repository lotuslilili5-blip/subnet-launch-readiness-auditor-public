"""What the README tells a reader: what the subnet is, how to set it up, how to run each role.

A README may say it itself or lead to another document of the repository that does.
Commands are read from code blocks, from inline code and, as subnets also write them,
from plain sentences. A command counts by what it does, not by a word in it: a program
that only checks or prepares a miner does not run one. Commands can hold secrets, so
only their file and line are shown.
"""

from __future__ import annotations

import posixpath
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from urllib.parse import urlsplit

from auditor.documents import DRAWING, Document, documents, led_to, readme
from auditor.files import Repo, posix, vendored
from auditor.launchers import HELPERS, NOT_THE_ROLE, STAND_INS, Reader, Start, Where, words_of
from auditor.model import FAIL, PASS, WARN, Check, evidence, make_check, miss


@dataclass(frozen=True)
class Place:
    """A command that a document shows, and how a reader gets there."""

    document: Document
    line: int
    distance: int  # 0: the README; 1: a document that it leads to; 2: another document
    doubt: int = 0  # how unsure it is that the command does what is looked for
    missing: str = ""  # a file it starts that is not in this repository

    @property
    def path(self) -> str:
        return posix(self.document.rel)

    @property
    def rank(self) -> tuple[bool, bool, int]:
        return bool(self.missing), self.distance == 2, 2 * self.distance + self.doubt


def _best(places: list[Place]) -> Place | None:
    """The surest command; of equals the first, so the README's own before any other document's."""
    return min(places, key=lambda place: place.rank, default=None)


def _verdicts(check_id: str, name: str) -> Callable[[str, str, str, int, str], Check]:
    """Makes the check's verdicts: (status, summary, file, line, what is there)."""

    def say(status: str, summary: str, path: str, line: int, message: str) -> Check:
        return make_check(check_id, name, "docs", status, summary, [evidence(path, line, message)])

    return say


_GUIDE_WORDS = {
    "readme",
    "guide",
    "docs",
    "doc",
    "getting",
    "started",
    "quickstart",
    "quick",
    "start",
    "run",
    "running",
    "how",
    "to",
}


def _reading_order(repo: Repo, role: str | None = None) -> list[tuple[int, Document]]:
    """(distance, document): the README, then first the documents that are named after what is looked for."""

    def off_topic(document: Document) -> int:
        about = {role, f"{role}s"} if role else {"miner", "miners", "validator", "validators"}
        words = words_of(document.rel.stem)
        if words <= _GUIDE_WORDS:
            words |= words_of(document.rel.parent.name)
        named = bool(words & (about | (set() if role else _SETUP_WORDS)))
        return 2 if not named else 1 if words - about - _SETUP_WORDS - _GUIDE_WORDS else 0

    steps = led_to(repo)
    first, *others = documents(repo)
    others.sort(key=lambda document: (off_topic(document), steps.get(document.rel, 9)))
    return [(0, first)] + [(1 if document.rel in steps else 2, document) for document in others]


# --- how to run a role ------------------------------------------------------------------------------

# A command in a sentence or in a file format that is not a shell's: `command: python neurons/miner.py`.
_WRITTEN = {
    role: re.compile(
        rf"(?i)(?:python3?(?:\.\d+)?\s+(?:-m\s+)?[\w./\\-]*{role}[\w./\\-]*\.py\b"
        rf"|python3?(?:\.\d+)?\s+[\w./\\-]*\.py\s+{role}\b"
        rf"|pm2\s+start\b[^\n]*\b{role}\b"
        rf"|docker(?:\s+compose)?\s+(?:run|up)\b[^\n]*\b{role}\b"
        rf"|\./[\w./\\-]*{role}[\w./\\-]*\.sh\b)"
    )
    for role in ("miner", "validator")
}
_MENTION = {role: re.compile(rf"(?i)\b{role}s?\b") for role in ("miner", "validator")}
_RUN_HEADING = re.compile(r"(?i)\b(run|running|usage|start|starting|launch)\b")


def role_command(repo: Repo, role: str) -> Place | None:
    return repo.once(("role command", role), lambda repo: _role_command(repo, role))


def _role_command(repo: Repo, role: str) -> Place | None:
    reader = repo.once("reader", Reader)
    places: list[Place] = []
    for distance, document in _reading_order(repo, role):
        if document.role not in {None, role}:
            continue
        starts = document.starts(repo, reader)
        for start in starts:
            if start.role == role and not start.helper and (doubt := _doubt(start)) is not None:
                inside_text = document.lines[start.line - 1].kind != "code"
                places.append(Place(document, start.line, distance, doubt + inside_text, start.missing))
        if distance == 0:
            read = {start.line for start in starts}
            places.extend(place for place in _written(document, role, reader) if place.line not in read)
    return _best(places)


_START_VERBS = {
    "run", "start", "restart", "serve", "deploy", "up", "launch", "mine", "validate", "submit", "upload", "commit", "push",
}  # fmt: skip
_STARTS_NOTHING = NOT_THE_ROLE | {
    "help", "version", "config", "configure", "setup", "register", "login", "logout", "status", "log", "logs", "list", "ls", "ps",
    "info", "show", "stop", "down", "kill", "delete", "remove", "wallet", "keys", "install", "build", "pull", "lint", "clean",
}  # fmt: skip


def _doubt(start: Start) -> int | None:
    """How unsure it is that a command runs its role; None when it does something else."""
    words = []
    for word in start.args[:3]:
        if word.startswith("-"):
            break
        words.append(word.lower())
    if {"--help", "-h", "--version"} & set(start.args):
        return None
    words = [word for word in words if word not in {"miner", "miners", "validator", "validators"}]
    if words and "/" not in words[0] and words_of(words[0]) & _STARTS_NOTHING:
        return None
    starts = any(words_of(word) & _START_VERBS for word in words[:2]) or start.program.startswith("docker")
    if start.by in {"program", "argument"}:
        return 0 if starts or not words or "/" in words[0] or "." in words[0] else 3
    # Only the heading above it, or its document, is about the role.
    if words:
        return 1 if starts else None
    return 1 if start.target is not None or start.program.endswith((".sh", ".bash", "compose")) else None


def _written(document: Document, role: str, reader: Reader) -> Iterator[Place]:
    for line in document.lines:
        if line.kind == "heading" or not (match := _WRITTEN[role].search(line.text)):
            continue
        if line.kind == "code" and DRAWING.match(line.text):
            continue
        section = line.headings[-1] if line.headings else ""
        if line.kind == "code" or _MENTION[role].search(section) or _RUN_HEADING.search(section):
            if not (HELPERS | STAND_INS) & words_of(match[0].rpartition("/")[2]):
                where = Where(document.rel, line.number, "document", strict=True)
                start = next(reader.text(match[0], where), None)
                yield Place(document, line.number, 0, 1, start.missing if start else "")


def check_readme_role(repo: Repo, role: str) -> Check:
    """Pass only on a documented command for the role.

    A heading, a line of a directory tree or a sentence alone is a warning: that the
    word is there does not prove that a reader can start the program.
    """
    say = _verdicts(f"readme_{role}", f"README {role}")
    first = readme(repo)
    if first is None:
        return miss(f"readme_{role}", f"README {role}", "docs", "README is missing.")
    place = role_command(repo, role)
    if place is not None and place.missing:
        summary = f"The documented command for the {role} starts a file that is not in this repository."
        return say(
            WARN, summary, place.path, place.line, f"starts {_named(place.missing)}, which is not here"
        )
    if place is not None:
        status, summary = (
            (PASS, f"README documents how to run the {role}."),
            (PASS, f"README leads to a document that shows how to run the {role}."),
            (WARN, f"Another document shows how to run the {role}, but the README does not link to it."),
        )[place.distance]
        return say(status, summary, place.path, place.line, f"documented {role} command")
    if (found := _mention(documents(repo)[0], role)) is not None:
        summary = (
            f"README mentions the {role} but shows no run command for it "
            "(heading/tree/prose mention is not run documentation)."
        )
        return say(WARN, summary, posix(first), *found)
    summary = f"README does not document the {role} entrypoint."
    return say(FAIL, summary, posix(first), 1, f"no {role} mention or run command")


def _named(path: str) -> str:
    return path if re.fullmatch(r"[\w./-]{1,120}", path) else "a file"


def _mention(document: Document, role: str) -> tuple[int, str] | None:
    for line in document.lines:
        if _MENTION[role].search(line.headings[-1] if line.kind == "heading" else line.text):
            return line.number, f"{role} {'heading' if line.kind == 'heading' else 'mention'}"
    return None


# --- how to set it up ---------------------------------------------------------------------------------

_SETUP_HEADING = re.compile(r"(?i)\b(?:install(?:ation|ing)?|set\s?-?up|getting started|quick\s?-?start)\b")
# Tools that other commands need; installing one of them does not set up the subnet.
_TOOLS = {
    "pip",
    "pipx",
    "uv",
    "poetry",
    "pdm",
    "pipenv",
    "setuptools",
    "wheel",
    "virtualenv",
    "build",
    "pm2",
    "btcli",
    "bittensor-cli",
}
_SETUP_WORDS = {
    "install", "installer", "installation", "setup", "bootstrap", "provision", "deps", "dependencies", "requirements", "prepare",
}  # fmt: skip
_TARGET_WORDS = _SETUP_WORDS | {"build", "init", "develop", "dev", "venv", "env", "sync"}
_VERBS = {
    "poetry": {"install", "sync", "add"},
    "pdm": {"install", "sync", "add"},
    "pipenv": {"install", "sync"},
    "rye": {"sync"},
    "pixi": {"install"},
    "uv": {"sync", "venv", "add"},
    "cargo": {"build", "install"},
    "go": {"build", "install", "mod"},
    "dotnet": {"build", "restore"},
    "npm": {"install", "ci", "i"},
    "pnpm": {"install", "i"},
    "yarn": {"install"},
    "bun": {"install", "i"},
    "docker": {"build", "pull", "run"},
    "podman": {"build", "pull", "run"},
    "nix": {"develop", "build"},
    "forge": {"install", "build"},
}
_VALUED = {
    "-r",
    "--requirement",
    "-c",
    "--constraint",
    "-f",
    "--file",
    "-n",
    "--name",
    "-p",
    "--python",
    "-C",
}
_COMPOSE_VERBS = {"up", "build", "pull", "create"}
# What a tool builds from: where no such file is here, the command builds another project.
_BUILT_FROM = {
    "cargo": {"Cargo.toml"},
    "go": {"go.mod"},
    "forge": {"foundry.toml"},
    "make": {"Makefile", "makefile", "GNUmakefile"},
    **dict.fromkeys(("npm", "pnpm", "yarn", "bun"), {"package.json"}),
}
# In plain sentences: the commands that hardly any other text holds.
_SETUP_WRITTEN = re.compile(
    r"(?i)\b(?:pip3?\s+install|poetry\s+install|pipenv\s+(?:install|sync)|conda\s+(?:install|env\s+create)"
    r"|docker(?:\s+|-)compose\s+(?:-\S+\s+(?:[^\s-]\S*\s+)?){0,5}(?:up|build|pull)"
    r"|python3?(?:\.\d+)?\s+-m\s+venv|uv\s+(?:pip\s+install|sync|venv)|pdm\s+(?:install|sync))\b"
)


def setup_command(repo: Repo) -> Place | None:
    places: list[Place] = []
    here = {rel.name for rel in repo.files if not vendored(rel)}
    for distance, document in _reading_order(repo):
        for line, words, sure in document.commands():
            script = words[0].endswith((".sh", ".bash")) and not words[0].startswith("./")
            if (sure or not script) and (doubt := _setup_doubt(words, here)) is not None:
                places.append(Place(document, line, distance, max(doubt, _place_doubt(document, line))))
        if distance == 0:
            for line in document.lines:
                if line.kind == "prose" and _SETUP_WRITTEN.search(line.text):
                    places.append(Place(document, line.number, 0, _place_doubt(document, line.number)))
    return _best(places)


def _place_doubt(document: Document, number: int) -> int:
    """In a sentence, a command is surely meant as an instruction only under a heading about the setup."""
    line = document.lines[number - 1]
    if line.kind == "code":
        return 0
    return 1 if any(_SETUP_HEADING.search(title) for title in line.headings) else 3


def _setup_doubt(words: list[str], here: set[str]) -> int | None:
    """How unsure it is that a command sets up what is in this repository, with files of these names.

    0 for the repository's own installation or build, 3 for a program or package from
    elsewhere, None when nothing or only a common tool is installed.
    """
    words = _without_prefix(words)
    if not words:
        return None
    program, rest = posixpath.basename(words[0]), words[1:]
    plain = _plain(rest)
    verb = plain[0] if plain else ""
    if program in {"curl", "wget"}:  # an installer that is piped into a shell
        return 3 if any(_installer(word) for word in rest) else None
    if re.fullmatch(r"python[\d.]*|\$?\{?PYTHON\}?", program) and rest[:2] == ["-m", "pip"]:
        return _setup_doubt(rest[1:], here)
    if re.fullmatch(r"pip[\d.]*|pipx", program):
        return _packages(rest, plain[1:]) if verb == "install" else None
    if program == "uv" and verb in {"pip", "tool"}:
        return _packages(rest, plain[2:]) if plain[1:2] in (["install"], ["sync"]) else None
    if program in {"docker", "podman", "nerdctl"} and verb == "run":
        return 3
    if not _builds(program, words[0], rest, plain, verb):
        return None
    return 0 if _BUILT_FROM.get(program, here) & here else 3


def _builds(program: str, first: str, rest: list[str], plain: list[str], verb: str) -> bool:
    if re.fullmatch(r"python[\d.]*|\$?\{?PYTHON\}?", program):
        if rest[:1] == ["-m"]:
            return rest[1:2] in (["venv"], ["virtualenv"])
        own_setup = posixpath.basename(verb) == "setup.py"
        return bool({"install", "develop"} & set(plain)) if own_setup else _prepares(verb)
    if program in {"conda", "mamba", "micromamba", "hatch"}:
        return verb in {"create", "install"} or plain[:2] == ["env", "create"]
    if program == "docker-compose" or verb == "compose":
        return bool(_COMPOSE_VERBS & set(plain))
    if program in {"npm", "pnpm", "bun"} and {"-g", "--global"} & set(rest):
        return False
    if program in _VERBS:
        return verb in _VERBS[program]
    if program in {"make", "just", "task"}:
        return any(_TARGET_WORDS & words_of(word) for word in plain)
    return _prepares(verb if program in {"bash", "sh", "zsh", "source", "."} else first)


def _without_prefix(words: list[str]) -> list[str]:
    index = 0
    while index < len(words) and (
        words[index] in {"sudo", "env", "exec", "time", "$", "%", ">", "then", "do"}
        or re.match(r"[A-Za-z_]\w*=", words[index])
        or (index and words[0] == "sudo" and words[index].startswith("-"))
    ):
        index += 1
    return words[index:]


def _plain(words: list[str]) -> list[str]:
    """The words that are neither options nor the settings of one."""
    return [
        word
        for index, word in enumerate(words)
        if not word.startswith("-") and not (index and words[index - 1] in _VALUED)
    ]


def _packages(rest: list[str], packages: list[str]) -> int | None:
    if {"-r", "--requirement", "-e", "--editable"} & set(rest) or any(
        re.match(r"\.|/|\w+/", package) for package in packages
    ):
        return 0
    names = {re.split(r"[\[=<>~!@ ]", package, maxsplit=1)[0].lower() for package in packages}
    return 3 if names - _TOOLS else None


_TOOL_SITES = re.compile(
    r"(?i)//(?:[\w.-]*\.)?(?:astral\.sh|rustup\.rs|docker\.com|pixi\.sh|bun\.sh|deno\.land|taskfile\.dev|brew\.sh)/|/nvm-sh/|/Homebrew/"
)


def _installer(word: str) -> bool:
    return (
        bool(re.match(r"https?://", word)) and not _TOOL_SITES.search(word) and _prepares(urlsplit(word).path)
    )


def _prepares(path: str) -> bool:
    """Whether a script's name says that it installs or prepares something."""
    name = posixpath.basename(path)
    return name.endswith((".sh", ".bash", ".py", ".ps1", ".bat")) and bool(
        _SETUP_WORDS & words_of(name.rsplit(".", 1)[0])
    )


def check_readme_setup(repo: Repo) -> Check:
    say = _verdicts("readme_setup", "README setup")
    first = readme(repo)
    if first is None:
        return miss("readme_setup", "README setup", "docs", "README is missing.")
    place = setup_command(repo)
    if place is not None:
        status, summary = (
            (PASS, "Setup instructions are documented."),
            (PASS, "README leads to a document with setup instructions."),
            (WARN, "Another document shows how to set it up, but the README does not link to it."),
        )[place.distance]
        return say(status, summary, place.path, place.line, "setup command")
    for line in documents(repo)[0].lines:
        if line.kind == "heading" and _SETUP_HEADING.search(line.headings[-1]):
            summary = "Setup heading found without a recognized setup command."
            return say(WARN, summary, posix(first), line.number, "setup heading only")
    summary = "README does not document setup or install."
    return say(FAIL, summary, posix(first), 1, summary)


# --- what it is -----------------------------------------------------------------------------------------

_OTHER_SECTION = re.compile(
    r"(?i)\b(?:install\w*|set\s?-?up|getting started|quick\s?-?start|usage|run|running|requirements|prerequisites"
    r"|licen[cs]e|contribut\w+|develop\w*|testing|tests|troubleshoot\w*|faq|support|contact|acknowledge?ments?"
    r"|changelog|table of contents|contents|policy|terms|disclaimer|legal|must read)\b"
)
_NO_TEXT = re.compile(r"(?s)<!--.*?-->|!\[[^\]]*\]\([^)]*\)|<[^<>]*>")
_HTML_LINK = re.compile(r"(?is)<a\b[^<>]*>([^<>]*)</a>")
_LINK_TEXT = re.compile(r"\[([^\[\]]*)\]\([^()]*\)")
_BLOCK = re.compile(r"(?i)<(/?)(details|center|div|p|table|h[1-6])\b([^<>]*)>")
_CENTERED = re.compile(r"(?i)\balign\s*[=:]\s*[\"']?center")


@dataclass(frozen=True)
class Paragraph:
    line: int
    text: str
    headings: tuple[str, ...]
    aside: bool  # a notice, a slogan or a folded text beside the text itself, or the line above a list


def paragraphs(document: Document) -> Iterator[Paragraph]:
    """What a reader sees as text: no badges, no lists of links, no tables, no comments."""
    held: list[tuple[int, str]] = []
    headings: tuple[str, ...] = ()
    comment = aside = False
    around: list[tuple[str, bool]] = []  # the HTML blocks that are open, and whether each sets its text aside
    for line in (*document.lines, None):
        text = line.text if line is not None and line.kind == "prose" else ""
        if comment:
            _before, end, text = text.partition("-->")
            comment = not end
        while "<!--" in text:
            before, _start, after = text.partition("<!--")
            _hidden, end, rest = after.partition("-->")
            text, comment = (before + rest, False) if end else (before, True)
            if comment:
                break
        if text.strip():
            headings = line.headings if not held else headings
            within = any(apart for _tag, apart in around)
            for close, tag, attributes in _BLOCK.findall(text):
                tag = tag.lower()
                if not close:
                    apart = tag in {"center", "details"} or bool(_CENTERED.search(attributes))
                    around.append((tag, apart))
                elif tag in (tags := [name for name, _apart in around]):
                    del around[len(tags) - 1 - tags[::-1].index(tag) :]
                within = within or any(apart for _tag, apart in around)
            aside = aside or (within and bool(re.search(r"\w", _NO_TEXT.sub("", text))))
            held.append((line.number, text))
            continue
        if held and (paragraph := _visible(held, headings, aside)) is not None:
            yield paragraph
        held, aside = [], False


def _visible(held: list[tuple[int, str]], headings: tuple[str, ...], aside: bool) -> Paragraph | None:
    rows = _HTML_LINK.sub(
        lambda link: f"[{link[1]}](x)" + "\n" * (link[0].count("\n") - link[1].count("\n")),
        "\n".join(text for _number, text in held),
    )
    rows = _NO_TEXT.sub(lambda gone: "\n" * gone[0].count("\n") or " ", rows)
    seen: list[tuple[int, str]] = []
    quoted = False
    for (number, _text), row in zip(held, rows.split("\n")):
        plain = re.sub(r"^\s*(?:>\s*)*(?:[-*+]|\d+[.)])?\s+", "", f" {row}")
        only_links = "](" in plain and not re.search(r"\w", _LINK_TEXT.sub("", plain))
        words = re.sub(r"[*_`]{1,3}", "", _LINK_TEXT.sub(r"\1", plain)).strip()
        if words and not only_links and not row.lstrip().startswith("|"):
            quoted = quoted or (not seen and row.lstrip().startswith(">"))
            seen.append((number, words))
    text = " ".join(" ".join(words for _number, words in seen).split())
    return Paragraph(seen[0][0], text, headings, aside or quoted or text.endswith(":")) if text else None


def check_readme_description(repo: Repo) -> Check:
    say = _verdicts("readme_description", "README description")
    first = readme(repo)
    if first is None:
        return miss("readme_description", "README description", "docs", "README is missing.")
    document = documents(repo)[0]
    title = next((line.headings[0] for line in document.lines if line.kind == "heading"), "")
    described = aside = short = instructions = 0
    for item in paragraphs(document):
        if len(item.text) < 10 or not re.search(r"[^\W\d_]{2}", item.text):
            continue
        if _about_something_else(item.headings, title):
            instructions = instructions or item.line
        elif len(item.text) < 40 or len(item.text.split()) < 5:
            short = short or item.line
        elif item.aside:
            aside = aside or item.line
        else:
            described = item.line
            break
    if described or aside:
        summary = "README has a project description."
        return say(PASS, summary, posix(first), described or aside, "description paragraph")
    if short:
        summary = "README description is too short to explain the subnet."
        return say(WARN, summary, posix(first), short, "short description paragraph")
    if instructions:
        summary = "README gives instructions but does not say what the subnet is."
        return say(WARN, summary, posix(first), instructions, "instructions only")
    return say(FAIL, "README has no descriptive paragraph.", posix(first), 1, "no description paragraph")


def _about_something_else(headings: tuple[str, ...], title: str) -> bool:
    """Whether a paragraph stands in a section such as the installation; the document's title is no section."""
    sections = headings[1:] if headings and headings[0] == title else headings
    if not sections and headings:
        return bool(_OTHER_SECTION.fullmatch(headings[0].strip()))
    return any(_OTHER_SECTION.search(section) for section in sections)
