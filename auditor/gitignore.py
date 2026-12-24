"""Whether the root .gitignore keeps wallet files out of the repository, read the way Git reads it."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from auditor.files import Repo, posix
from auditor.model import FAIL, PASS, WARN, Check, evidence, make_check, miss

# bittensor writes a wallet to wallets/NAME/coldkey and wallets/NAME/hotkeys/NAME, in ~/.bittensor by default.
_WALLETS = (".bittensor/wallets/default", "wallets/default")
# Other places and names for a part of it.
_PARTS = tuple(
    f"{folder}{name}"
    for folder in ("", "wallet/", "wallet/default/", "keys/")
    for name in (
        "coldkey", "coldkey.json", "hotkey", "hotkey.json", "hotkeys/default", "wallet.json", "default.wallet",
        "default.coldkey", "default.hotkey",
    )
)  # fmt: skip
_NAMED = re.compile(r"(?i)wallet|coldkey|hotkey|\.bittensor")
_HOME = re.compile(r"!?(?:~|\$HOME|\$\{HOME\})/")
_LONGEST = 200


@dataclass(frozen=True)
class _Rule:
    line: int
    text: str
    pattern: re.Pattern[str]
    again: bool  # "!": the file is wanted after all
    folder: bool
    about: bool  # the comment above names wallets


def check_gitignore_wallet(repo: Repo) -> Check:
    check = ("gitignore_wallet", ".gitignore wallet/hotkey", "security")
    text = repo.text(Path(".gitignore"))
    if text is None:
        nested = [path for path in repo.files if path.name == ".gitignore"]
        if nested:
            summary = "Only a nested .gitignore exists; root should ignore wallets and hotkeys."
            return make_check(*check, WARN, summary, [evidence(posix(nested[0]), 1, "nested gitignore")])
        return miss(*check, "Root .gitignore is missing, so wallets and hotkeys are not ignored.")
    rules = _rules(text)
    for wallet in _WALLETS:
        coldkey, hotkey = _ignored(rules, f"{wallet}/coldkey"), _ignored(rules, f"{wallet}/hotkeys/default")
        if coldkey and hotkey:
            shown = [evidence(".gitignore", max(coldkey, hotkey), "wallet/hotkey ignore pattern")]
            return make_check(*check, PASS, ".gitignore ignores wallet and hotkey material.", shown)
    named = [rule for rule in rules if _NAMED.search(rule.text)]
    if home := next((rule for rule in named if _HOME.match(rule.text)), None):
        summary = (
            "A .gitignore pattern names the wallet folder in the home directory, which Git does not expand."
        )
        return make_check(
            *check, WARN, summary, [evidence(".gitignore", home.line, "pattern that matches nothing")]
        )
    files = [f"{wallet}/{name}" for wallet in _WALLETS for name in ("coldkey", "hotkeys/default")]
    parts = {rule.line for rule in named if any(_ignored([rule], path) for path in (*files, *_PARTS))}
    parts |= {rule.line for rule in rules if rule.about}
    if parts:
        summary = ".gitignore covers only part of wallet and hotkey paths."
        return make_check(
            *check, WARN, summary, [evidence(".gitignore", min(parts), "partial wallet/hotkey ignore")]
        )
    summary = ".gitignore does not ignore wallets or hotkeys."
    return make_check(*check, FAIL, summary, [evidence(".gitignore", 1, "no wallet or hotkey pattern")])


def _rules(text: str) -> list[_Rule]:
    rules, about = [], False
    for number, raw in enumerate(text.lstrip("\ufeff").splitlines(), start=1):
        line = re.sub(r"(?<!\\)\s+$", "", raw)
        if not line or line.startswith("#"):
            about = bool(re.search(r"(?i)\bwallets?\b|\bcoldkeys?\b", line)) or (about and bool(line))
            continue
        name = line.removeprefix("!")
        if len(name) <= _LONGEST and (pattern := _pattern(name)) is not None:
            rules.append(_Rule(number, line, pattern, line.startswith("!"), name.endswith("/"), about))
    return rules


def _ignored(rules: list[_Rule], path: str) -> int | None:
    """The line of the rule by which Git ignores ``path``: what a folder's rule hides stays hidden."""
    parts = path.split("/")
    for depth in range(1, len(parts) + 1):
        name, folder = "/".join(parts[:depth]), depth < len(parts)
        rule = next(
            (one for one in reversed(rules) if (folder or not one.folder) and one.pattern.fullmatch(name)),
            None,
        )
        if rule is not None and not rule.again:
            return rule.line
    return None


def _pattern(name: str) -> re.Pattern[str] | None:
    """The paths that a pattern of .gitignore matches."""
    name = name.rstrip("/")
    anywhere = "/" not in name
    name = re.sub(r"(?:\*\*/)+", "**/", re.sub(r"\*{3,}", "**", name.lstrip("/")))
    parts = []
    for token in re.findall(r"\*\*/|/\*\*$|\*+|\?|\[!?\]?[^\]/]*\]|\\.|.", name):
        if token == "**/":
            parts.append("(?:.*/)?")
        elif token == "/**":
            parts.append("/.+")
        elif token[0] == "*":
            parts.append("[^/]*")
        elif token == "?":
            parts.append("[^/]")
        elif token[0] == "[" and len(token) > 2:
            inner = token[1:-1].replace("\\", "\\\\").replace("[", "\\[")
            parts.append("[" + ("^/" + inner[1:] if inner[0] == "!" else inner) + "]")
        elif token[0] == "[":  # never closed: Git matches nothing
            return None
        else:
            parts.append(re.escape(token[-1]))
    try:
        return re.compile(("(?:.*/)?" if anywhere else "") + "".join(parts))
    except re.error:
        return None
