"""The check for links in the documentation: a file they point to has to exist. Nothing is fetched.

Links in the text are judged. Addresses in commands and examples are not: a call
to localhost or to example.com is no mistake there.
"""

from __future__ import annotations

import posixpath
import re
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import unquote

from auditor.documents import Document, Link, documentation, read, readme
from auditor.files import Repo, posix
from auditor.model import PASS, WARN, Check, evidence, make_check

_SHOWN = 8

_SCHEME = re.compile(r"(?i)([a-z][a-z0-9+.-]*):(?!\d+(?:[:-]|$))")
_LOCAL_FILE = re.compile(r"(?i)[a-z]:[\\/]|(?:file|vscode|cursor|cci|idea):|\w+:\d*(?:://)?file:")
# What stands where an address or a file has to be filled in.
_BLANK = r"(?:todo|tbd|fixme|url|link|change[-_]?me|placeholder|xxx+|\.{3}|\u2026|(?:your|my)[-_]?(?:url|link|domain)\b.*)"
_PLACEHOLDER = re.compile(rf"(?i){_BLANK}$")
_PLACEHOLDER_HOST = re.compile(rf"(?i)(?:|example|(?:.*\.)?example\.(?:com|org|net)|{_BLANK})$")
_VARIABLE = re.compile(r"\{\{|\{%|\$\{|\$\(")
_NO_SCHEME = re.compile(
    r"(?i)(?:www\.)?(?:[a-z0-9-]+\.)+(?:com|org|net|io|ai|gg|dev|app|xyz|co|network|cloud|finance|me)(?:[/:?#]|$)"
    r"|localhost(?:[/:?#]|$)|[^/@\s]+@[^/@\s]+\.\w+$"
)
# Pages that GitHub shows next to the files: ../../issues from the README.
_SITE = {
    *(
        "issues",
        "pulls",
        "pull",
        "wiki",
        "releases",
        "discussions",
        "actions",
        "projects",
        "security",
        "tags",
    ),
    *(
        "commits",
        "commit",
        "compare",
        "graphs",
        "network",
        "stargazers",
        "packages",
        "deployments",
        "milestones",
    ),
    *("labels", "blob", "tree", "raw", "edit", "new", "fork", "settings", "contributors"),
}


def check_links(repo: Repo) -> Check:
    """Every link in the documentation, the README first; the first issue decides."""
    good, bad, count = [], [], 0
    for rel in documentation(repo):
        document = read(repo, rel)
        path = posix(rel)
        for link in document.links:
            issue, message = _judge(repo, document, link)
            if message:
                count += 1
                (bad if issue else good).append(evidence(path, link.line, message))
        if not good and (line := _address_in_code(document)):
            good.append(evidence(path, line, "external, not fetched: an address in code"))
    if bad:
        summary = (
            f"Documentation links that lead nowhere (a placeholder, or a file that is not there): {len(bad)} of "
            f"{count}. External links were not fetched."
        )
        return make_check("links", "Links", "docs", WARN, summary, bad[:_SHOWN])
    if good:
        summary = (
            "Documentation links are well formed and relative targets exist on disk. "
            "External targets were not fetched."
        )
        return make_check("links", "Links", "docs", PASS, summary, good[:_SHOWN])
    first = readme(repo)
    where = evidence(posix(first), 1, "no links") if first else evidence(".", 0, "no links")
    return make_check(
        "links", "Links", "docs", WARN, "No documentation links found. Nothing was fetched.", [where]
    )


def _address_in_code(document: Document) -> int | None:
    return next((line.number for line in document.lines if line.kind == "code" and "://" in line.text), None)


def _judge(repo: Repo, document: Document, link: Link) -> tuple[bool, str]:
    """(whether the link leads nowhere, what to say of it); no words for a link that is not judged."""
    target = link.target
    if _VARIABLE.search(target) or target.startswith("#"):
        return False, ""  # filled in elsewhere, or a place on the same page
    if _LOCAL_FILE.match(target):
        return True, "link to a file on one computer (path omitted)"
    if scheme := _SCHEME.match(target):
        name = scheme[1].lower()
        host = re.split(r"[/?#]", target[scheme.end() :].lstrip("/"), maxsplit=1)[0].split("@")[-1]
        if name in {"http", "https"} and not link.plain and _PLACEHOLDER_HOST.match(host.split(":")[0]):
            return True, "placeholder link: address omitted"
        if name in {"javascript", "data"}:
            return True, "unsupported link"
        return False, "external, not fetched: address omitted"
    path = unquote(re.split(r"[?#]", target, maxsplit=1)[0]).strip()
    code = bool(re.search(r"[A-Za-z0-9_\])]$", link.before))  # a call or a formula: calls[name](x), E[x](t)
    if not path:
        return (True, "link without a target") if not target and not code else (False, "")
    places = list(_places(document.rel, path))
    if any(_exists(repo, place) for place in places):
        return False, f"relative target exists: {_short(places[0])}"
    if _PLACEHOLDER.match(path):
        return True, "placeholder link"
    if _NO_SCHEME.match(target):
        return True, "web address without https:// (omitted)"
    if places[0].startswith("../"):
        parts = places[0].split("/")
        if parts[:2] == ["..", ".."] and len(parts) > 2 and parts[2] in _SITE:
            return False, "page of the hosting site, not fetched"
        return True, f"relative link escapes the repository: {_short(path)}"
    if any(places[0] == own or places[0].startswith(own + "/") for own in _submodules(repo)):
        return False, "in a submodule, not checked"
    if code and not re.search(r"[/.]", path):
        return False, ""
    elsewhere = _elsewhere(repo, path)
    hint = f"; the repository has {_short(elsewhere)}" if elsewhere else ""
    return True, f"broken relative link (missing {_short(places[0])}{hint})"


def _places(rel: Path, target: str) -> Iterator[str]:
    """Where a target can lie, from the root of the repository: as GitHub reads it, then as a site of documents does."""
    top = f"{rel.parts[0]}/" if len(rel.parts) > 1 else ""
    starts = ["", top, f"{top}public", f"{top}static"] if target.startswith("/") else [posix(rel.parent)]
    bases = [posixpath.normpath(posixpath.join(start, target.lstrip("/"))) for start in starts]
    yield from bases
    for base in bases:
        if base.endswith(".html"):
            base = base[: -len(".html")]
        for suffix in (".md", ".mdx", ".markdown", ".rst"):
            yield base + suffix
        yield from (f"{base}/index.md", f"{base}/index.mdx")


def _elsewhere(repo: Repo, target: str) -> str | None:
    """The only file whose path ends with the target's: the link was written from the wrong folder."""
    names = repo.once("names", _names)
    parts = [part for part in target.split("/") if part not in {"", ".", ".."}]
    if not parts or parts[-1].lower() in {"readme.md", "index.md", "__init__.py"} and len(parts) == 1:
        return None
    found = [path for path in names.get(parts[-1], ()) if f"/{path}".endswith("/" + "/".join(parts))]
    return found[0] if len(found) == 1 else None


def _names(repo: Repo) -> dict[str, list[str]]:
    names: dict[str, list[str]] = {}
    for rel in repo.files:
        names.setdefault(rel.name, []).append(posix(rel))
    return names


def _exists(repo: Repo, place: str) -> bool:
    if place.startswith(("../", "/")) or place == "..":
        return False
    try:
        return (repo.root / place).exists()
    except (OSError, ValueError):  # a name that no file can have
        return False


def _submodules(repo: Repo) -> tuple[str, ...]:
    """The folders of git submodules: empty in a checkout without them."""
    text = repo.text(Path(".gitmodules")) if (repo.root / ".gitmodules").is_file() else ""
    return tuple(match[1].strip("/") for match in re.finditer(r"(?m)^\s*path\s*=\s*(\S+)\s*$", text or ""))


def _short(path: str) -> str:
    return path if len(path) <= 200 else path[:197] + "..."
