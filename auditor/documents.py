"""The README and the documents behind it: sections, commands and links. Read as text; nothing is run.

``documents`` lists the README, the documents of this repository that it links to,
and the documents whose path names a role (``docs/validator.md``). Each one gives
its lines with the headings above them, and the commands in its code blocks as
``auditor.launchers.Start``: a command without a role of its own takes the role of
the heading above it, then the one of the document.
"""

from __future__ import annotations

import posixpath
import re
from collections.abc import Iterator
from dataclasses import dataclass, replace
from functools import cached_property
from pathlib import Path
from urllib.parse import unquote

from auditor.files import FOREIGN, Repo, posix
from auditor.launchers import Reader, Start, Where, role_in, role_of_path, shell_commands, words_of
from auditor.model import Evidence, evidence

_README = ("readme.md", "readme.rst", "readme.txt", "readme", "readme.markdown", "readme.mdx")
SUFFIXES = {".md", ".markdown", ".mdx", ".rst", ".txt"}
_MAX_CHARS = 1_000_000
_MAX_LINE = 4_000
_MAX_DOCUMENTS = 60

_FENCE = re.compile(r"^\s*(?:[-*>]\s+|\d+[.)]\s+)?(`{3,}|~{3,})\s*([\w+.-]*)")
_HTML_HEADING = re.compile(r"(?i)^\s*<h([1-6])\b[^>]*>(.*?)(?:</h\1\s*>|$)")
_TAG = re.compile(r"<[^<>]*>")
_SHELL = {
    "bash",
    "sh",
    "shell",
    "zsh",
    "console",
    "shellsession",
    "shell-session",
    "terminal",
    "powershell",
    "ps1",
    "cmd",
    "bat",
}
_PLAIN = {"", "text", "txt", "plaintext", "plain", "none"}
_PROMPT = re.compile(r"^(\s*)(?:\((?:[\w.-]+)\)\s*)?(?:[\w.-]+@[\w.-]+[^$#]*)?[$%>]\s+(?=\S)")
_PLACEHOLDER = re.compile(r"<[^<>\n|&;]{1,60}>")
_INLINE = re.compile(r"``([^`]+)``|`([^`]+)`")
_BELONGS = re.compile(r"(?i)\b(?:miner|validator)(?:['’]s|s['’])(?!\w)")
_STARTS = {
    "run", "running", "start", "starting", "launch", "launching", "deploy", "deploying", "install", "installing",
    "set", "setup", "setting", "host", "hosting", "serve", "serving", "operate", "operating", "boot", "up",
}  # fmt: skip


@dataclass(frozen=True)
class Line:
    number: int
    text: str
    kind: str  # "prose", "heading" or "code"
    headings: tuple[str, ...]  # the headings above it, outermost first; its own included
    language: str = ""  # of its code block
    block: int = 0  # which code block it is in


@dataclass(frozen=True)
class Link:
    line: int
    text: str
    target: str
    before: str  # the text in front of it, on its line
    alone: bool  # nothing else stands in its paragraph or list item
    headings: tuple[str, ...]
    plain: bool = False  # an address that only stands in the text


@dataclass(frozen=True)
class Document:
    rel: Path
    lines: tuple[Line, ...]
    role: str | None = None  # the role it is written for

    def starts(self, repo: Repo, reader: Reader | None = None) -> list[Start]:
        """The programs that the document's commands start."""
        reader = reader or Reader(repo)
        found: list[Start] = []
        for number, text, sure, headings in self._texts():
            heading = next((title for title in reversed(headings) if _is_for(title)), "")
            where = Where(self.rel, number, "document", heading, role=self.role, strict=not sure)
            found.extend(reader.text(text, where))
        return found

    def commands(self) -> Iterator[tuple[int, list[str], bool]]:
        """(line, words, whether it is surely a command) of each line of shell in the document."""
        for number, text, sure, _headings in self._texts():
            for line, words in shell_commands(text, None, number):
                yield line, words, sure

    def _texts(self) -> Iterator[tuple[int, str, bool, tuple[str, ...]]]:
        """(first line, text, whether it is surely shell, headings) of code blocks and of code in sentences."""
        block: list[Line] = []
        for line in (*self.lines, None):
            if block and (line is None or line.kind != "code" or line.block != block[0].block):
                for number, text, prompt in _commands(block):
                    sure = prompt or block[0].language in _SHELL
                    yield number, _PLACEHOLDER.sub("VALUE", text), sure, block[0].headings
                block = []
            if line is None:
                return
            if line.kind == "code" and line.language in _SHELL | _PLAIN:
                block.append(line)
            elif line.kind == "prose" and "`" in line.text and len(line.text) <= _MAX_LINE:
                for match in _INLINE.finditer(line.text):
                    text = (match[1] or match[2]).strip()
                    if " " in text or text.startswith("./"):  # otherwise the name of something
                        yield line.number, _PLACEHOLDER.sub("VALUE", text), False, line.headings

    @cached_property
    def links(self) -> tuple[Link, ...]:
        """Links and pictures in the text, not those in code: Markdown, HTML and plain addresses."""
        found = []
        for index, line in enumerate(self.lines):
            if line.kind == "code" or len(line.text) > _MAX_LINE or not _LINK_SIGN.search(line.text):
                continue
            rst = (
                self.rel.suffix.lower() == ".rst"
            )  # there, code stands in double backticks and links in single ones
            text = _RST_CODE.sub(lambda m: " " * len(m[0]), line.text) if rst else without_code(line.text)
            own = bool(re.match(r"\s*(?:[-*+]|\d+[.)])\s", text)) or (
                self._ends(index - 1) and self._ends(index + 1)
            )
            for start, end, words, target, plain in _links(text):
                before = text[:start]
                around = re.sub(r"^\s*\d+[.)]", "", before) + text[end:]
                alone = own and not re.search(r"\w", around)
                found.append(Link(line.number, words, target, before, alone, line.headings, plain))
        return tuple(found)

    def _ends(self, index: int) -> bool:
        """Whether the line at this index parts two paragraphs."""
        inside = 0 <= index < len(self.lines)
        return not inside or self.lines[index].kind != "prose" or not self.lines[index].text.strip()


_LINK_SIGN = re.compile(r"(?i)\]\(|\]:|://|\b(?:href|src)\s*=")
_TITLE = r"""(?:\s+(?:"[^"]*"|'[^']*'|\([^()]*\)))?"""
_LINK = re.compile(
    rf"""\[(?P<text>(?:[^\[\]]|\[[^\[\]]{{0,300}}\]){{0,300}})\]
          \(\s*(?:<(?P<angle>[^<>]*)>|(?P<target>(?:[^\s()<>]|\([^\s()<>]*\))*)){_TITLE}\s*\)
    |<(?P<auto>https?://[^<>\s]+)>
    |(?P<bare>https?://[^\s<>()\[\]"'`]+)
    |(?i:<(?P<tag>a|img)\b[^<>]*?\b(?:href|src)\s*=\s*(?:"(?P<double>[^"<>]*)"|'(?P<single>[^'<>]*)')[^<>]*>)""",
    re.X,
)
# A link's target, given apart from the text: [scores]: docs/scores.md "Title". [^1]: is a footnote.
_DEFINITION = re.compile(rf"\s{{0,3}}\[(?!\^)([^\[\]]+)\]:\s+(?:<([^<>]+)>|(\S+)){_TITLE}\s*$")


_RST_CODE = re.compile(r"``[^`]*``")


def _links(text: str) -> Iterator[tuple[int, int, str, str, bool]]:
    """(start, end, text, target, whether it is a plain address) of each link in a line without its code."""
    if definition := _DEFINITION.match(text):
        target = definition[2] or definition[3]
        if re.search(r"[/.#]", target):  # otherwise a word behind a label
            yield 0, len(text), definition[1], target, False
        return
    for match in _LINK.finditer(text):
        words = match["text"] or ""
        if "](" in words:  # a picture that is a link
            for picture in _LINK.finditer(words):
                yield match.start(), match.end(), picture["text"] or "", picture["target"] or "", False
            words = _plain(words)
        target = next((match[name] for name in _TARGETS if match[name] is not None), "")
        end = match.end()
        if (match["tag"] or "").lower() == "a":
            words, close, _rest = text[end:].partition("</a>")
            end += len(words + close)
            words = _plain(words)
        yield match.start(), end, words, target.strip(), match["bare"] is not None


_TARGETS = ("angle", "target", "auto", "bare", "double", "single")


def without_code(text: str) -> str:
    """A line with blanks in place of the code in it. Code ends with as many backticks as it starts with."""
    if "`" not in text:
        return text
    runs = [match.span() for match in re.finditer("`+", text)]
    ends: list[int | None] = [None] * len(runs)
    following: dict[int, int] = {}
    for index in range(len(runs) - 1, -1, -1):
        size = runs[index][1] - runs[index][0]
        ends[index] = following.get(size)
        following[size] = index
    parts, done, index = [], 0, 0
    while index < len(runs):
        end = ends[index]
        if end is not None:
            parts += [text[done : runs[index][0]], " " * (runs[end][1] - runs[index][0])]
            done, index = runs[end][1], end
        index += 1
    return "".join(parts) + text[done:]


# A line of a drawing or a table, not of a command.
DRAWING = re.compile(r"\s*(?:[|+\u2500-\u257f\u2190-\u21ff]|--+[>+|])")


def _commands(block: list[Line]) -> Iterator[tuple[int, str, bool]]:
    """(first line, text, whether it follows a prompt) of a block: one text, or one per prompt."""
    block = [replace(line, text="") if DRAWING.match(line.text) else line for line in block]
    prompts = [bool(_PROMPT.match(line.text)) for line in block]
    if not any(prompts):
        yield block[0].number, "\n".join(line.text for line in block), False
        return
    index = 0
    while index < len(block):
        text, number, prompt = block[index].text, block[index].number, prompts[index]
        if prompt:
            text = _PROMPT.sub(r"\1", text, count=1)
            while text.rstrip().endswith("\\") and index + 1 < len(block):
                index += 1
                text += "\n" + block[index].text
        yield number, text, prompt
        index += 1


def readme(repo: Repo) -> Path | None:
    """The repository's README, whatever the case of its name."""
    own = {rel.name.lower(): rel for rel in reversed(repo.files) if len(rel.parts) == 1}
    return next((own[name] for name in _README if name in own and repo.text(own[name]) is not None), None)


def read(repo: Repo, rel: Path) -> Document:
    """The document's lines, with their headings and code blocks."""
    return repo.once(("document", rel), lambda repo: _read(repo, rel))


def _read(repo: Repo, rel: Path) -> Document:
    text = repo.text(rel) or ""
    raw = text[:_MAX_CHARS].splitlines()
    lines: list[Line] = []
    headings: list[tuple[int, str]] = []
    fence, language, block, blank, hidden = "", "", 0, True, False
    index = _header(raw)
    for number, line in enumerate(raw[:index], 1):
        if title := _HEADER_TITLE.match(line):
            headings = [(1, title[2])]
            lines.append(Line(number, line, "heading", (title[2],)))
        else:
            lines.append(Line(number, "", "prose", tuple(title for _level, title in headings)))
    while index < len(raw):
        line = raw[index]
        number = index + 1
        index += 1
        if hidden or ("<!--" in line and not fence):
            line, hidden = _shown(line, hidden)
        above = tuple(title for _level, title in headings)
        opened = _FENCE.match(line) if "```" in line or "~~~" in line else None
        if fence:
            if opened and opened[1][0] == fence[0] and len(opened[1]) >= len(fence) and not opened[2]:
                fence = ""
                lines.append(Line(number, "", "prose", above))
            else:
                lines.append(Line(number, line, "code", above, language, block))
            continue
        if opened:
            fence, language, block = opened[1], opened[2].lower(), block + 1
            lines.append(Line(number, "", "prose", above))
            blank = False
            continue
        if (
            (indented := line.startswith(("    ", "\t")))
            and line.strip()
            and (blank or (lines and lines[-1].kind == "code"))
        ):
            block += not (lines and lines[-1].kind == "code")
            lines.append(Line(number, line, "code", above, "", block))
            continue
        level, title = _heading(line, raw[index] if index < len(raw) else "") if not indented else (0, "")
        if level:
            headings = [item for item in headings if item[0] < level] + [(level, title)]
            lines.append(Line(number, line, "heading", tuple(title for _level, title in headings)))
        else:
            lines.append(Line(number, line, "prose", above))
        blank = not line.strip()
    return Document(rel, tuple(lines), role_of_path(rel))


_HEADER_TITLE = re.compile(r"""title:\s*(["']?)(.*\S)\1\s*$""")


def _header(raw: list[str]) -> int:
    """How many lines the header of a documentation page has (``title: ...`` between two ``---``)."""
    if not raw or raw[0].rstrip() != "---":
        return 0
    for index, line in enumerate(raw[1:60], 1):
        if line.rstrip() in {"---", "..."}:
            return index + 1
        if line.strip() and not re.match(r"\s|#|- |[\w.-]+:(?:\s|$)", line):
            return 0
    return 0


def _is_for(heading: str) -> bool:
    """Whether the commands below it can be meant for one role: not with "Why did a miner's pay change?"."""
    about = heading if words_of(heading) & _STARTS else _BELONGS.sub(" ", heading)
    return bool(role_in(heading) and role_in(about))


def _shown(line: str, hidden: bool) -> tuple[str, bool]:
    """What a reader sees of a line with a comment in it, and whether the comment goes on below."""
    parts, at = [], 0
    code = line if hidden else without_code(line)
    while True:
        if hidden:
            end = line.find("-->", at)
            if end < 0:
                return "".join(parts), True
            at, hidden = end + 3, False
        start = code.find("<!--", at)
        if start < 0:
            return "".join(parts) + line[at:], False
        parts.append(line[at:start])
        at, hidden = start + 4, True


def _heading(line: str, following: str) -> tuple[int, str]:
    """(level, text) of a heading, or (0, "")."""
    stripped = line.strip()
    if len(stripped) > _MAX_LINE:
        return 0, ""
    if match := re.match(r"(#{1,6})(?!#)\s*(.*)$", stripped):
        return len(match[1]), _plain(match[2].rstrip("# "))
    if stripped[:2].lower() == "<h" and (match := _HTML_HEADING.match(stripped)):
        return int(match[1]), _plain(match[2])
    if (
        stripped
        and stripped[0] not in "-=|>*`<"
        and re.fullmatch(r"\s{0,3}(={3,}|-{3,}|~{3,}|\^{3,})\s*", following)
    ):
        return (1 if "=" in following else 2), _plain(stripped)
    return 0, ""


def _plain(text: str) -> str:
    text = re.sub(r"\[([^\[\]]*)\]\([^()]*\)", r"\1", _TAG.sub("", text))
    return re.sub(r"[*_`]{1,3}", "", text).strip()


# --- the documents of a repository ----------------------------------------------------------------


def documents(repo: Repo) -> tuple[Document, ...]:
    """The README, what it links to in this repository, and the documents named after a role."""
    return repo.once("documents", _documents)


def _documents(repo: Repo) -> tuple[Document, ...]:
    first = readme(repo)
    found: dict[Path, Document] = {}
    if first is not None:
        found[first] = replace(read(repo, first), role=None)
        for link, rel in linked(repo, found[first]):
            if rel not in found and len(found) < _MAX_DOCUMENTS:
                role = role_of_path(rel) or role_of_link(link)
                found[rel] = replace(read(repo, rel), role=role)
    for rel in repo.files:
        if len(found) >= _MAX_DOCUMENTS:
            break
        if rel in found or rel.suffix.lower() not in SUFFIXES - {".txt"} or not role_of_path(rel):
            continue
        if not ASIDE & {part.lower() for part in rel.parts[:-1]} and not any(
            p.startswith(".") for p in rel.parts
        ):
            found[rel] = read(repo, rel)
    return tuple(found.values())


ASIDE = FOREIGN | {"test", "tests", "e2e", "fixtures", "fixture", "testdata", "archive", "legacy"}
_MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*"
DATED = re.compile(
    rf"(?i)\bhistor(?:y|ical)\b|\bchange ?log\b|\brelease notes\b|\b(?:deprecated|obsolete|superseded)\b"
    rf"|\b\d{{1,2}}\.? {_MONTH}\b|\b{_MONTH} \d{{1,2}}\b|\b20\d\d-\d\d\b"
)
# Folders for records of the work: plans, decisions, reports.
_RECORDS = {
    "adr", "adrs", "changelog", "changelogs", "decisions", "history", "meetings", "plans", "proposals", "reports",
    "reviews", "rfcs", "specs", "superpowers",
}  # fmt: skip


def record(rel: Path) -> bool:
    """Whether the document records the work, such as a plan or a dated report, and not what holds now."""
    return any(part.lower() in _RECORDS for part in rel.parts[:-1]) or bool(DATED.search(rel.stem))


def documentation(repo: Repo) -> tuple[Path, ...]:
    """This project's own documents: the README, those it leads to, then the others."""
    return repo.once("documentation", _documentation)


def _documentation(repo: Repo) -> tuple[Path, ...]:
    steps = led_to(repo)
    first = readme(repo)
    found = []
    for rel in repo.files:
        folders = {part.lower() for part in rel.parts[:-1]}
        name = rel.name.lower()
        if rel != first and (
            folders & (ASIDE | {"prompt", "prompts", "templates"})
            or any(part.startswith(".") and part != ".github" for part in folders)
            or (".github" in folders and "template" in posix(rel).lower())  # a form to fill in
        ):
            continue
        written = rel.suffix.lower() in SUFFIXES - {".txt"} or name in {"readme", "readme.txt"}
        if written or rel == first or (rel.suffix.lower() == ".txt" and folders & {"doc", "docs"}):
            found.append(rel)
    return tuple(sorted(found, key=lambda rel: (steps.get(rel, len(steps) + 1), len(rel.parts), posix(rel))))


def mention(repo: Repo, pattern: re.Pattern[str], code: bool = True) -> Evidence | None:
    """Where the documentation says one of the words; with ``code=False`` only what its sentences say."""
    for rel in documentation(repo):
        text = repo.text(rel) or ""
        if not (match := pattern.search(text)):
            continue
        if code:
            return evidence(posix(rel), text.count("\n", 0, match.start()) + 1, "documentation mention")
        for line in read(repo, rel).lines:
            if line.kind != "code" and pattern.search(without_code(line.text)):
                return evidence(posix(rel), line.number, "documentation mention")
    return None


def linked(repo: Repo, document: Document) -> list[tuple[Link, Path]]:
    """The document's links that lead to another document of this repository."""
    files = repo.once("file set", lambda repo: frozenset(repo.files))
    found = []
    for link in document.links:
        rel = target_path(document, link)
        if rel is not None and rel not in files and rel / "README.md" in files:
            rel = rel / "README.md"
        if rel in files and rel != document.rel and _readable(repo, rel):
            found.append((link, rel))
    return found


def target_path(document: Document, link: Link) -> Path | None:
    """The file or folder of this repository that a link points to."""
    target = unquote(re.split(r"[?#]", link.target, maxsplit=1)[0])
    if match := _OWN_PAGE.match(target):
        path = match[1]
    elif "://" in target or target.startswith(("mailto:", "#")) or not target:
        return None
    else:
        path = target.lstrip("/") if target.startswith("/") else (document.rel.parent / target).as_posix()
    return Path(posixpath.normpath(path))


def _readable(repo: Repo, rel: Path) -> bool:
    return rel.suffix.lower() in SUFFIXES and repo.text(rel) is not None


_OWN_PAGE = re.compile(r"(?i)https?://(?:www\.)?github\.com/[^/]+/[^/]+/(?:blob|tree)/[^/]+/(.+)$")
# A document, or a folder with a slash behind it, that a sentence names.
_NAMED_PATH = re.compile(
    r"(?<![\w:/.-])(?:\./)?((?:[\w.-]+/)*[\w.-]+\.(?:md|markdown|mdx|rst|txt)\b|(?:[\w.-]+/)+(?![\w.*-]))"
)
_MAX_STEPS = 3


def led_to(repo: Repo) -> dict[Path, int]:
    """The documents a reader gets to from the README, with the steps to each.

    A step is a link to the document or its folder, or its path in the text.
    """
    return repo.once("led to", _led_to)


def _led_to(repo: Repo) -> dict[Path, int]:
    first = readme(repo)
    if first is None:
        return {}
    found, pending = {first: 0}, [first]
    while pending and len(found) < 4 * _MAX_DOCUMENTS:
        rel = pending.pop(0)
        for other in _next(repo, read(repo, rel)):
            if other not in found:
                found[other] = found[rel] + 1
                if found[other] < _MAX_STEPS:
                    pending.append(other)
    return found


def _next(repo: Repo, document: Document) -> Iterator[Path]:
    files = repo.once("file set", lambda repo: frozenset(repo.files))
    for _link, rel in linked(repo, document):
        yield rel
    for link in document.links:
        folder = target_path(document, link)
        if folder is not None and folder not in files and folder != Path("."):
            yield from (rel for rel in repo.files if rel.parent == folder and _readable(repo, rel))
    for line in document.lines:
        if line.kind != "code" and len(line.text) <= _MAX_LINE:
            for match in _NAMED_PATH.finditer(line.text):
                for folder in (document.rel.parent, Path(".")):
                    name = match[1] + ("README.md" if match[1].endswith("/") else "")
                    rel = Path(posixpath.normpath((folder / name).as_posix()))
                    if rel in files and _readable(repo, rel):
                        yield rel
                        break


def role_of_link(link: Link) -> str | None:
    """The role that a link is about: its own text, else the nearest heading that names one."""
    if role := role_in(link.text, verbs=True):
        return role
    return next((role for title in reversed(link.headings) if (role := role_in(title))), None)


# --- programs that are not in this repository -------------------------------------------------------

# A repository's own page, not a file, an issue or a pull request in it.
_REPOSITORY = re.compile(
    r"(?i)https?://(?:www\.)?(?:github|gitlab)\.com/([\w.-]+)/([\w.-]+?)(?:\.git)?/?(?:[?#].*)?$"
)
_CODE = r"(?:code|repo|repos|repository|repositories|source)"
_ROLE_CODE = {
    role: re.compile(
        rf"(?i)\b{role}s?\b(?:[\s/&*_]+(?!uses?\b|and\b)[\w'’]+){{0,2}}[\s/*_]+{_CODE}\b|\b{_CODE}\s+(?:for|of)\s+(?:the\s+|an?\s+)?{role}s?\b"
    )
    for role in ("miner", "validator")
}
_LABEL = {
    role: re.compile(rf"(?i)^[\s*_>•-]*(?:the\s+)?{role}s?(?:\s+\w+)?[\s*_]*[:–-][\s*_]*$")
    for role in ("miner", "validator")
}
_ARTEFACT = (
    r"(?:agents?|models?|checkpoints?|code|scripts?|containers?|docker images?|repositor(?:y|ies)|solutions?|polic(?:y|ies)"
    r"|adapters?|loras?|artifacts?|artefacts?|bundles?|programs?|packages?|notebooks?|algorithms?|strateg(?:y|ies)|kernels?)"
)
_HANDS_IN = r"(?:submit|upload|commit|publish|push|enter|provide|contribute)(?:s|es|ed|ing)?"
_SUBMISSION = re.compile(rf"""(?xi)
      \bminers?\b (?:\s+(?!not\b|never\b|(?:predict|respon|answer|log|signal|result|score)\w*)[\w'’()/-]+){{0,4}}?
      \s+{_HANDS_IN}\b (?:\s+(?!(?:predict|respon|answer|log|signal|result|score)\w*)[\w'’()/-]+){{0,8}}?
      \s+{_ARTEFACT}\b
    | \b{_ARTEFACT} (?:\s+(?:that|which|is|are|was|were))*
      \s+(?:submitted|uploaded|committed|published|pushed|provided|contributed) \s+by \s+(?:the\s+|each\s+)?miners?\b
    """)


def _role_documents(repo: Repo, role: str) -> list[Document]:
    return [document for document in documents(repo) if document.role in {None, role}]


def _own_names(repo: Repo) -> set[str]:
    """Names this repository goes by: its remote's, its folder's, its package's."""
    names = {repo.root.name.lower()}
    try:
        config = (repo.root / ".git" / "config").read_text(encoding="utf-8", errors="replace")[:_MAX_LINE]
    except OSError:
        config = ""
    names.update(
        name.lower() for name in re.findall(r"(?m)^\s*url\s*=\s*\S*?([\w.-]+?)(?:\.git)?/?\s*$", config)
    )
    text = repo.text(Path("pyproject.toml")) or ""
    names.update(
        name.lower() for name in re.findall(r"""(?m)^name\s*=\s*["']([\w.-]+)["']""", text[:_MAX_LINE])[:1]
    )
    return names


def companion(repo: Repo, role: str) -> Evidence | None:
    """Where the documents send this role to a repository of its own."""
    own = _own_names(repo)
    for document in _role_documents(repo, role):
        for link in document.links:
            match = _REPOSITORY.match(link.target.rstrip(".,;:"))
            if not match or match[2].lower() in own:
                continue
            before = re.split(r"[.;|]\s|,\s+and\s", link.before[-300:])[-1]
            heading = link.headings[-1] if link.headings else ""
            if (
                _ROLE_CODE[role].search(f"{before} {link.text}")
                or _LABEL[role].match(link.before)
                or (link.alone and role in {role_in(heading), role_in(match[2])})
            ):
                message = f"names a separate repository for the {role} (address omitted)"
                return evidence(document.rel.as_posix(), link.line, message)
    return None


def submission(repo: Repo) -> Evidence | None:
    """Where the documents say that miners hand in an agent, a model or code instead of running a program."""
    for document in _role_documents(repo, "miner"):
        held: list[Line] = []
        for line in (*document.lines, Line(0, "", "heading", ())):
            if line.kind == "prose" and line.text.strip() and len(line.text) <= _MAX_LINE:
                held.append(line)
                continue
            text = " ".join(item.text for item in held)
            if "iner" in text and (match := _SUBMISSION.search(re.sub(r"[*_`]", " ", text))):
                at, position = held[0], 0
                for item in held:
                    if position <= match.start():
                        at = item
                    position += len(item.text) + 1
                return evidence(
                    document.rel.as_posix(),
                    at.number,
                    "says that miners hand in their work (an agent, a model or code)",
                )
            held = []
    return None
