"""The first witness: what the authors say about their update.

Their commit messages, the names of the tests that are new, and what they added to the changelog. No model writes a
summary here; the sentences are the authors' own.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from auditor.chain import plain
from auditor.secrets import has_key_material
from auditor.testsuite import is_test_path
from auditor.update import versions
from auditor.update.facts import about_money, about_rules

_HOUSEKEEPING = re.compile(
    r"(?i)^(?:docs?|ci|chore|tests?|style|build|bump|release)\b(?:\([^)]*\))?!?:?|^merge "
)
_STRONG = re.compile(
    r"(?i)\b(?:never|only|must|no longer|refus\w*|reject\w*|requir\w*|instead|cannot|before|until|fails?|removed?|"
    r"limit\w*|key|wallet|coldkey|hotkey)\b"
)
_CHANGELOG = re.compile(r"(?i)change|release|history|news|upgrad|migrat")
_TESTS = (
    (re.compile(r"\bdef (test_\w+)"), lambda name: name[5:].replace("_", " ")),
    (
        re.compile(r"\bfunc Test(\w+)\("),
        lambda name: re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", name).replace("_", " "),
    ),
    (re.compile(r"\b(?:it|test)\(\s*[\"'`](.+?)[\"'`]\s*,"), str),
)
_DULL = frozenset(
    "validator validators miner miners default defaults config value values score scores scoring reward rewards weight "
    "weights update enabled total count number current name time seconds talks reads starts program with this that from "
    "true false none self init param params settings model models data http https".split()
)
_MOST = 300


@dataclass(frozen=True)
class Words:
    known: bool  # False when the history between the versions is not there
    commits: int = 0
    dropped: int = 0  # commits of the old version that the new one leaves out
    said: tuple[str, ...] = ()  # the subjects of the commits, what sounds important first
    tested: tuple[str, ...] = ()  # the names of new tests, as sentences
    written: tuple[str, ...] = ()  # new lines of a changelog
    everything: str = field(default="", repr=False)  # all of it, to look a change up in


def read(root: Path, old: str, new: str, changed: list[str], history: Path | None = None) -> Words:
    where = history or root
    if not where.is_dir() or (base := versions.run(where, "merge-base", old, new)) is None or base.returncode:
        return Words(False)
    commits = int(versions.git(where, "rev-list", "--count", "--no-merges", f"{old}..{new}"))
    dropped = int(versions.git(where, "rev-list", "--count", "--no-merges", f"{new}..{old}"))
    log = versions.git(
        where,
        "log",
        "--no-show-signature",
        "--no-merges",
        f"--max-count={_MOST}",
        "--format=%s%x00%b%x00",
        f"{old}..{new}",
    ).decode("utf-8", "replace")
    parts = iter(log.split("\0"))  # no message holds this one
    messages = [
        (subject.strip("\n"), body) for subject, body in zip(parts, parts) if (subject + body).strip()
    ]
    documents = [name for name in changed if PurePosixPath(name).suffix.lower() in (".md", ".mdx", ".rst")]
    tests = [name for name in changed if is_test_path(Path(name)) or "_test." in name or ".test." in name]
    before, after = (versions.texts(root, one, [*documents, *tests]) for one in (old, new))
    lines = {name: _added(before.get(name), after.get(name)) for name in documents}
    named = _names(after, tests) - _names(before, tests)
    subjects = [subject for subject, _ in messages]
    telling = [one for one in subjects if not _HOUSEKEEPING.search(one)] or subjects
    written = [
        one for name in documents if _CHANGELOG.search(PurePosixPath(name).stem) for one in lines[name]
    ]
    everything = [subject + "\n" + body for subject, body in messages]
    everything += [*named, *(one for added in lines.values() for one in added)]
    return Words(
        True, commits, dropped, _ordered(telling), _ordered(sorted(named)), _ordered(written), "\n".join(everything).lower()
    )  # fmt: skip


def _names(texts: dict[str, str | None], tests: list[str]) -> set[str]:
    found = set()
    for name in tests:
        for pattern, spoken in _TESTS:
            found |= {spoken(one).strip() for one in pattern.findall(texts.get(name) or "")}
    return {_small(one) for one in found if one}


def _small(sentence: str) -> str:
    """SlowMinerIsRejected reads "slow miner is rejected"; an abbreviation stays as it is."""
    return " ".join(
        one.lower() if one[:1].isupper() and one[1:].islower() else one for one in sentence.split()
    )


def _added(before: str | None, after: str | None) -> list[str]:
    had = set((before or "").splitlines())
    lines = (one.strip().lstrip("-*+> ").strip() for one in (after or "").splitlines() if one not in had)
    return [one for one in lines if len(one) > 15 and not one.startswith(("#", "|", "```"))]


def _ordered(texts: list[str]) -> tuple[str, ...]:
    """What speaks of rewards, keys or a refusal comes first; else the order stays."""
    shown = list(dict.fromkeys(plain(one) for one in texts if one.strip() and not has_key_material(one)))
    return tuple(sorted(shown, key=lambda one: -2 * about_money(one) - bool(_STRONG.search(one))))


def mentions(words: Words, name: str, value: str | None = None) -> bool | None:
    """Whether anything that the authors wrote touches this name. A doubt counts as yes; None: nothing to look in."""
    if not words.known:
        return None
    parts = re.findall(r"[a-z]{3,}", re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", name).lower())
    telling = [one for one in parts if one not in _DULL] or parts
    begins = [re.escape(one[:5] if len(one) > 6 else one[:4]) for one in telling]
    if begins and re.search(rf"(?<![a-z])(?:{'|'.join(begins)})", words.everything):
        return True
    return bool(value and _number_in(value, words.everything))


def _number_in(value: str, text: str) -> bool:
    """0.35 is said as 0.35 or as 35 %. A number of one digit says nothing."""
    try:
        number = float(value)
    except ValueError:
        return False
    spellings = {value, f"{number:g}"} | (
        {f"{number * 100:g}%", f"{number * 100:g} %"} if 0 < number < 1 else set()
    )
    return any(len(one) > 1 and re.search(rf"(?<![\d.]){re.escape(one)}(?![\d])", text) for one in spellings)


def speaks_of_rewards(words: Words) -> bool | None:
    return about_money(words.everything) or about_rules(words.everything) if words.known else None


def speaks_of_updating_itself(words: Words) -> bool | None:
    """Git and pip are what an updater starts."""
    return bool(re.search(r"\b(?:auto|self)[- ]?updat", words.everything)) if words.known else None
