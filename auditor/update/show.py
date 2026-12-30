"""The leaflet on one page: three witnesses one below the other."""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import asdict, replace
from typing import NamedTuple

from auditor.update.facts import CODE, MONEY, NEEDED, POWERS, REST, RULES, RUNNING
from auditor.update.leaflet import CHANGED, NO_CODE, SDK, STOP, Item, Leaflet, package
from auditor.update.words import Words

_TITLES = {
    MONEY: "Rewards: names that speak of scores, weights or pay, and code that sets weights",
    RULES: "Rules: names that speak of checks, limits or filters",
    POWERS: "Powers: what the program can do that it could not do before",
    RUNNING: "Settings: what it runs with and needs from your machine",
}
_ON = ("True", "true", "1", "on", "yes", "'1'", "'true'", "'True'", "'yes'", "'on'")
_SAID, _TESTED, _WRITTEN, _FILES, _LINES = 6, 6, 4, 8, 10


def to_dict(found: Leaflet) -> dict:
    items = [{key: value for key, value in vars(one).items() if value not in (None, "", 0) or value is False}
             for one in found.items]  # fmt: skip
    said = {key: value for key, value in asdict(found.words).items() if key != "everything"}
    return {**vars(found), "words": said, "items": items}


def to_json(found: Leaflet) -> str:
    return json.dumps(to_dict(found), indent=2)


def _tame(text: str) -> str:
    """Somebody else's text, for between two backticks: it cannot leave them."""
    return "".join(one if one.isprintable() else " " for one in text).replace("`", "'")


def _spoken(text: str) -> str:
    """Somebody else's sentence, in a page of ours: no link that hides its address, no picture, no HTML."""
    return re.sub(r"\](?=[(\[:])", "] ", _tame(text)).replace("<", "(").replace(">", ")")


def _safe(found: Leaflet) -> Leaflet:
    def items(one: Item) -> Item:
        values = {key: _tame(value) for key in ("before", "after") if (value := getattr(one, key))}
        return replace(one, what=_tame(one.what), path=_tame(one.path), **values)

    words = {key: tuple(map(_spoken, getattr(found.words, key))) for key in ("said", "tested", "written")}
    return replace(
        found,
        target=_spoken(found.target),
        words=replace(found.words, **words),
        items=tuple(map(items, found.items)),
        unread=tuple(map(_tame, found.unread)),
        same=tuple(map(_tame, found.same)),
    )


def sections(found: Leaflet) -> list[tuple[str, list[_Line]]]:
    """What the code does, under its headings: rewards, rules, powers, settings."""
    found = _safe(found)
    groups = [
        (title, _lines([one for one in found.items if one.topic == topic]))
        for topic, title in _TITLES.items()
    ]
    return [(title, lines) for title, lines in groups if lines]


def weighty(found: Leaflet) -> int:
    """How many lines may touch rewards or give the program new powers."""
    return sum(len(lines) for title, lines in sections(found) if title in (_TITLES[MONEY], _TITLES[POWERS]))


def to_markdown(found: Leaflet, everything: bool = False) -> str:
    """One page; `everything` drops the limits."""
    found = _safe(found)
    words = found.words
    commits = f" in {_count(words.commits, 'commit')}" if words.known else ""
    lines = [f"# Update leaflet: {found.verdict}", "",
             f"{found.target}, {found.old[:10]} to {found.new[:10]}: {_count(found.changed, 'file')} changed{commits}.", ""]  # fmt: skip
    groups = sections(found)
    telling = [
        line.told for title, lines_ in groups if title in (_TITLES[MONEY], _TITLES[POWERS]) for line in lines_
    ]
    if found.verdict == STOP:
        lines += ["**A changed file reads the coldkey and talks to a new address. Do not install this before "
                  "somebody you trust has read that file.**", ""]  # fmt: skip
    if telling:
        silent = telling.count(False)
        whom = (
            "it"
            if silent == len(telling) == 1
            else "any of them" if silent == len(telling) else f"{silent} of them"
        )
        untold = f"; the authors do not name {whom}" if silent else ""
        lines += [
            f"**Going by names, {_count(len(telling), 'change')} may touch rewards or give the program new powers{untold}.**",
            "",
        ]
    elif found.verdict == CHANGED:
        lines += ["Code changed, and this tool cannot judge what that does. Read what the authors say, and the places "
                  "named below, before you install it.", ""]  # fmt: skip
    elif not found.changed:
        return "\n".join([*lines, "Nothing changed between these two versions.", ""])
    elif found.verdict == NO_CODE:
        lines += ["Nothing that this tool reads does or needs anything else than before.", ""]
    lines += ["## What the authors say", "", *_authors(words), ""]
    lines += ["## What the code does", ""]
    for title, some in groups:
        lines += [f"### {title}", "", *_section(some, everything), ""]
    if other := [one for one in found.items if one.topic == CODE]:
        lines += ["### Other code that changed, not judged", "", *_other(other, everything), ""]
    if found.unread:
        more = f" and {len(found.unread) - 10} more" if len(found.unread) > 10 else ""
        shown = ", ".join(f"`{name}`" for name in found.unread[:10])
        if any(one.kind == "launch" and one.path in found.unread for one in found.items):
            lines += ["### Not read in full", "", f"Review {shown}{more}. Only the launch targets shown above were compared.", ""]
        else:
            lines += ["### Not read", "", f"These changed too, and only a person can say how: {shown}{more}.", ""]
    lines += [_account(found, "\n".join(lines)), "", "Read from the repository; nothing was run."]
    return "\n".join(lines) + "\n"


def _account(found: Leaflet, page: str) -> str:
    """Every changed file has its place: what is left out is said."""
    ours = list(dict.fromkeys([*(one.path for one in found.items), *found.unread]))
    hidden = [name for name in ours if not re.search(rf"`{re.escape(name)}(?::\d+)?`", page)]
    told = found.changed - found.aside - len(found.same) - len(hidden)
    parts = [f"{told} {'is' if told == 1 else 'are'} named above"]
    if hidden:
        shown = _listed([f"`{name}`" for name in hidden], 12)
        parts += [f'{len(hidden)} {"stands" if len(hidden) == 1 else "stand"} behind "more": {shown}']
    if found.aside:
        parts += [
            f"{found.aside} {'is set aside by its name' if found.aside == 1 else 'are set aside by their names'} "
            "(tests, documents, web pages and the like)"
        ]
    if found.same:
        shown = _listed([f"`{name}`" for name in found.same])
        parts += [f"{len(found.same)} changed in nothing that a program does or needs: {shown}"]
    text = (
        parts[0]
        if len(parts) == 1
        else ", ".join(parts[:-1]) + (", and " if len(parts) > 2 else " and ") + parts[-1]
    )
    return f"Of the {_count(found.changed, 'changed file')}, {text}."


def _count(number: int, noun: str) -> str:
    return f"{number:,} {noun}{'' if number == 1 else 's'}"


def _authors(words: Words) -> Iterator[str]:
    if not words.known:
        yield "The history between the two versions could not be read, so nothing is said about their words."
        return
    if words.dropped:
        yield (f"**This version leaves out {_count(words.dropped, 'commit')} of the version you run.** It goes back, or "
               "the history was written anew.")  # fmt: skip
        yield ""
    if not (words.said or words.tested or words.written):
        yield "Nothing: no message, no new test and no line in a changelog."
    yield from _quoted(words.said, _SAID, "commit messages")
    if words.tested:
        yield f"- Their new tests promise: {'; '.join(words.tested[:_TESTED])}{_more(words.tested, _TESTED)}."
    if words.written:
        yield f"- Their changelog: {'; '.join(words.written[:_WRITTEN])}{_more(words.written, _WRITTEN)}."


def _quoted(texts: tuple[str, ...], most: int, noun: str) -> Iterator[str]:
    yield from (f"- {one}" for one in texts[:most])
    if len(texts) > most:
        yield f"- and {len(texts) - most} more {noun}"


def _more(texts: tuple[str, ...], most: int) -> str:
    return f"; and {len(texts) - most} more" if len(texts) > most else ""


def _listed(names: list[str], most: int = 6) -> str:
    if len(names) > most:
        names = [*names[: most - 1], f"{len(names) - most + 1} more"]
    return ", ".join(names[:-1]) + (" and " if len(names) > 1 else "") + names[-1]


class _Line(NamedTuple):
    order: tuple
    text: str
    told: bool | None
    fresh: bool


def _lines(group: list[Item]) -> list[_Line]:
    """One line for each item; one for what belongs together: the functions or new values of a file, many packages.

    First what the authors do not name, then what changes in files that are already there."""
    folded: dict[tuple, list[Item]] = {}
    packages = [one for one in group if package(one) and not one.what.startswith(SDK)]
    hosts = [one for one in group if one.topic == POWERS and one.what.startswith("talks to ")]
    values = Counter(one.path for one in group if not one.kind and not package(one))
    for number, one in enumerate(group):
        sort: tuple = (number,)
        if one.kind in ("optional", "database"):
            sort = (one.kind,)
        elif package(one):
            sort = ("packages", one.kind) if one in packages and len(packages) > 4 else sort
        elif one in hosts:
            sort = ("hosts",) if len(hosts) > 3 else sort
        elif (
            one.kind in ("code", "gone") or one.kind == "new" and one.topic in (MONEY, RULES) and not _on(one)
        ):
            code = one.what.endswith("()")
            sort = ("files",) if code and one.fresh else (one.kind, one.path, code)
        elif one.kind in ("", "text") and one.topic == RUNNING and values[one.path] > 5:
            sort = ("values", one.path)
        folded.setdefault((*sort, one.told, one.fresh), []).append(one)
    lines = []
    for (sort, *_), found in folded.items():
        first = found[0]
        rank = {"gone": 1, "code": 2, "new": 3, "optional": 4}.get("" if _on(first) else first.kind, 0)
        text = _sentence(first) if isinstance(sort, int) else _together(sort, found)
        lines.append(_Line((first.told is not False, first.fresh, rank), text, first.told, first.fresh))
    return sorted(lines, key=lambda line: line.order)


def _section(lines: list[_Line], everything: bool) -> Iterator[str]:
    most = len(lines) if everything else _LINES
    for line in lines[:most]:
        yield f"- {line.text}." + (" **The authors do not name it.**" if line.told is False else "")
    if rest := lines[most:]:
        fresh = sum(line.fresh for line in rest)
        more = f", {fresh} of them in files that are new" if fresh else ""
        yield f"- and {len(rest)} more{more}. `--all` shows every line."


def _together(sort: str, found: list[Item]) -> str:
    names = [f"`{one.what}`" for one in found]
    place = f" (`{found[0].path}{f':{found[0].line}' if found[0].line else ''}`)"
    if sort == "database":
        return (
            f"the database is changed when this is installed: {_listed([f'`{one.path}`' for one in found])}"
        )
    if sort == "files":
        files = list(dict.fromkeys(f"`{one.path}`" for one in found))
        return f"new code in {_count(len(files), 'file')} that {'is' if len(files) == 1 else 'are'} new: {_listed(files, 9)}"
    if sort == "hosts":
        return f"talks to {_listed([one.what.removeprefix('talks to ') for one in found], 12)}{place}"
    if sort == "packages":
        does = {"new": "are new", "gone": "are gone"}.get(found[0].kind, "change version")
        return f"{len(found)} packages {does}: {_listed(names, 9)}" if len(found) > 1 else _sentence(found[0])
    if sort == "optional":
        shown = [name + (f" (`{one.after}`)" if one.after else "") for name, one in zip(names, found)]
        files = list(dict.fromkeys(f"`{one.path}`" for one in found))
        return f"New settings, not demanded where they are read: {_listed(shown, 9)}, in {_listed(files)}"
    if sort == "code":
        return f"the code of {_listed(names)} changed{place}"
    if sort == "gone":
        shown = [name + (f" (was `{one.before}`)" if one.before else "") for name, one in zip(names, found)]
        return f"gone: {_listed(shown)}{place}"
    if sort == "values":
        shown = [
            f"{name} `{one.before}` -> `{one.after}`" if one.after else name
            for name, one in zip(names, found)
        ]
        return f"{len(found)} values change: {_listed(shown)}{place}"
    shown = [name + (f" = `{one.after}`" if one.after else "") for name, one in zip(names, found)]
    return f"new: {_listed(shown)}{place}"


def _other(items: list[Item], everything: bool) -> Iterator[str]:
    files: dict[str, list[str]] = {}
    plain = ("its start()", REST, "the whole file()")
    for one in sorted(items, key=lambda one: (one.fresh, one.what in plain)):
        name = one.what.removesuffix("()") if one.what in plain else f"`{one.what}`"
        name += " is gone" if one.what == "the whole file()" else ""
        name = "a new file" if one.what == REST and one.fresh else name
        files.setdefault(one.path, []).append(name)
    most = len(files) if everything else _FILES
    for path, names in list(files.items())[:most]:
        yield f"- `{path}`: {_listed(names, len(names) if everything else 6)}"
    if rest := list(files)[most:]:
        yield f"- and {_count(len(rest), 'more file')}: {_listed([f'`{one}`' for one in rest], 12)}"


def _on(one: Item) -> bool:
    """A new switch that acts although nobody has set it."""
    if one.topic != MONEY or one.kind != "new" or one.after not in _ON:
        return False
    if one.after in ("True", "true"):
        return True
    # A quoted environment default or the integer 1 may also be a UID, rank or threshold.
    tokens = set(re.split(r"[^a-z0-9]+", one.what.lower()))
    return bool(tokens & {"enable", "enabled", "disable", "disabled", "allow", "use", "toggle"}
                or one.what.lower().endswith("burn_all")) and not tokens & {"uid", "id", "count", "threshold"}


def _sentence(one: Item) -> str:
    place = f" (`{one.path}{f':{one.line}' if one.line else ''}`)"
    name = f"`{one.what}`"
    if one.topic == POWERS:
        text = one.what
    elif one.kind == "gone":
        text = f"{name} is gone" + (f" (was `{one.before}`)" if one.before else "")
    elif one.after == NEEDED:
        if one.what.startswith("-"):
            return f"`{one.path}` cannot be started without {name} now (`{one.path}:{one.line}`)"
        text = f"{name} must be set now, or the program stops"
    elif one.kind == "text":
        text = f"the text of {name} changed"
    elif one.kind == "image":
        text = f"another image, whose content is not in this repository: `{one.before}` -> `{one.after}`"
    elif one.kind == "new":
        text = f"{name} is new" + (f": `{one.after}`" if one.after else "")
        if _on(one):
            text += ", so it is on unless you turn it off"
    else:
        text = f"{name}: `{one.before}` -> `{one.after}`"
    return text + place
