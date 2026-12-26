"""The check for reward logic: the function that scores the miners.

Many names hold the word: a function that loads, stores, plots or reports
scores does not decide them. The one shown is the clearest of those that do:
it calculates, it stands in a scoring module, and it is about miners.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Iterator
from pathlib import Path

from auditor.documents import mention
from auditor.files import Repo, beside, posix, vendored
from auditor.imports import FUNCTIONS, call_name
from auditor.launchers import role_of_path
from auditor.model import FAIL, PASS, WARN, Check, evidence, make_check, miss
from auditor.signs import mainly_native
from auditor.template import SUMMARY, example_reward
from auditor.testsuite import is_test_path
from auditor.weights import stub_function

_NOUN = r"(?:reward|incentive|penalt|penali[sz]|scor(?:e(?!card|board)|ing)|emission|payout)"
# A file without a function or class of such a name holds nothing the check looks for.
_WORDS = re.compile(rf"(?i)\b(?:def|class)\s+\w*(?:{_NOUN}|weights)")
_CALCULATES = r"(?:aggregate|calc|calculate|combine|compute|derive|determine|evaluate|rank)"
_FORMS = r"(?:allocate|apply|assign|blend|build|distribute|finalize|merge|normali[sz]e|split|sum|update)"
_CALCULATING = re.compile(
    rf"(?i)_*(?:{_CALCULATES}_(?:\w*_)?(?:{_NOUN}|weights)|penali[sz]e|\w+_and_scores?$|(?:re)?score_"
    r"(?!(?:bound|bucket|cache|cutoff|field|file|id|key|label|log|name|path|row|schema|table|threshold|tracker"
    r"|type|url|version)s?(?:_|$))|(?:score|reward|penalty|incentive)s?$)"
)
_FORMING = re.compile(
    rf"(?i)_*{_FORMS}_(?:(?:\w*_)?{_NOUN}|\w+_weights)|\w+_(?:reward|score|penalty|incentive)s?$"
)
_HANDING_ON = re.compile(
    r"(?i)_*(?:cached?|check|clear|collect|create|delete|describe|display|download|draw|dump|emit|ensure|export"
    r"|extract|fake|fetch|filter|filtered|format|handle|init|insert|list|load|log|mark|mock|on|parse|persist|plot"
    r"|post|print|publish|query|read|record|refresh|register|render|report|reset|restore|save|scan|select|send|set"
    r"|show|sort|store|stub|submit|sync|to|upload|validate|wait|write|get_(?:\w*_)?(?:cached|latest|stored))_"
)
_ASKING = re.compile(r"(?i)_*(?:are|can|does|has|is|may|must|needs|should|test|was)_")
# Weights of a model, and files and sizes of weights.
_OTHER_WEIGHTS = re.compile(r"(?i)model|lora|layer|token|adapter|tensor|blob|risk|(?:^|_)(?:init|load|file)_")
_SCORING = re.compile(r"(?i)reward|incentive|scor(?:e|ing)|weight|koth|payout|penalt|(?:^|_)rank")
_TRANSPORT = re.compile(
    r"(?i)(?:^|_)(?:api|client|clients|dao|daos|dashboard|db|models|queries|repository|schemas?|sql)(?:_|$)"
)
_MINERS = re.compile(r"(?i)miner|hotkey|(?:^|_)uids?(?:_|$)|neuron|participant")
_MENTION = re.compile(r"(?i)\b(?:reward functions?|incentives?|scoring)\b")


def check_reward_logic(repo: Repo) -> Check:
    found: list[tuple[int, Path, int, str, bool]] = []
    example: tuple[Path, int] | None = None
    unsure: list[tuple[Path, int, str]] = []
    for rel in repo.py_files():
        if is_test_path(rel) or vendored(rel):
            continue
        text = repo.text(rel)
        module = bool(re.search(_NOUN, rel.stem, re.I))
        if not text or not (module or _WORDS.search(text)):
            continue
        tree = repo.tree(rel)
        functions = list(_functions(tree.body if tree else []))
        if (
            line := next(filter(None, (example_reward(node) for _owner, node in functions)), None)
        ) is not None:
            example = example or (rel, line)
            continue
        for owner, node in functions:
            clear = None if stub_function(node) else _clear(rel, owner, node)
            if clear is not None:
                found.append((clear, rel, node.lineno, node.name, bool(node.decorator_list)))
            elif not _ASKING.match(node.name) and (module or re.search(rf"(?i){_NOUN}", node.name)):
                unsure.append((rel, node.lineno, node.name))
    if example and all("base" in rel.parts for _points, rel, *_rest in found):  # the template's own frame
        summary = (
            f"{SUMMARY} reward was found: it pays for a doubled number. "
            "Replace it with the subnet's own scoring before a launch."
        )
        return _verdict(FAIL, summary, *example, "the template's example reward")
    if found:
        found.sort(key=lambda item: (beside(item[1]), -item[0], len(item[1].parts), posix(item[1]), item[2]))
        used = _used_names(repo, {name for *_place, name, _decorated in found})
        chosen = next((one for one in found if one[4] or one[3] in used), None)
        _points, rel, line, name, _decorated = chosen or found[0]
        if chosen:
            return _verdict(PASS, "Reward or scoring function found.", rel, line, f"function {name}")
        summary = "A scoring function was found, but nothing in the repository uses it; tests do not count."
        return _verdict(WARN, summary, rel, line, f"unused function {name}")
    if native := mainly_native(repo):
        summary = (
            f"No scoring function found in the Python code. The repository has {native.count} {native.language} source "
            "files, which are not analysed; verify manually."
        )
        return make_check("reward_logic", "Reward logic", "structure", WARN, summary, [native.evidence])
    if unsure:
        rel, line, _name = min(
            unsure, key=lambda item: (beside(item[0]), len(item[0].parts), posix(item[0]), item[1])
        )
        summary = "A candidate was found but scoring logic was not confirmed."
        return _verdict(WARN, summary, rel, line, "candidate scoring function")
    if said := mention(repo, _MENTION):
        summary = "Reward logic is described in docs but no scoring function was found."
        return make_check("reward_logic", "Reward logic", "structure", WARN, summary, [said])
    return miss("reward_logic", "Reward logic", "structure", "No reward or scoring function found.")


def _used_names(repo: Repo, names: set[str]) -> set[str]:
    """Those of the names that code outside tests uses, whatever they are bound to."""
    used: set[str] = set()
    for rel in repo.py_files():
        text = repo.text(rel)
        if not text or is_test_path(rel) or not any(name in text for name in names - used):
            continue
        for node in repo.nodes(rel):
            if isinstance(node, ast.Name):
                used.add(node.id)
            elif isinstance(node, ast.Attribute):
                used.add(node.attr)
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                used.add(node.value)
    return names & used


def _verdict(status: str, summary: str, rel: Path, line: int, message: str) -> Check:
    return make_check(
        "reward_logic", "Reward logic", "structure", status, summary, [evidence(posix(rel), line, message)]
    )


def _functions(body: list[ast.stmt], owner: str = "") -> Iterator[tuple[str, ast.FunctionDef]]:
    """Functions, and methods with their class; not a helper inside a function, nor a property."""
    for node in body:
        if isinstance(node, FUNCTIONS):
            if not any(
                call_name(decorator) in {"property", "cached_property"} for decorator in node.decorator_list
            ):
                yield owner, node
        elif isinstance(node, ast.ClassDef):
            yield from _functions(node.body, node.name)
        elif isinstance(node, (ast.If, ast.Try)):
            yield from _functions(node.body, owner)
            yield from _functions(node.orelse, owner)


def _clear(rel: Path, owner: str, node: ast.FunctionDef) -> int | None:
    """How clearly the function decides scores; None when it does not."""
    name = node.name
    parts = rel.with_suffix("").parts
    module = any(_SCORING.search(part) for part in parts)
    if (
        _HANDING_ON.match(name)
        or _ASKING.match(name)
        or ("weights" in name.lower() and _OTHER_WEIGHTS.search(name))
    ):
        return None
    transport = any(_TRANSPORT.search(part) for part in parts)
    if _CALCULATING.match(name) or (
        re.search(_NOUN, owner, re.I) and re.match(rf"(?i)_*{_CALCULATES}(?:_|$)", name)
    ):
        points = 2
    elif transport:
        return None
    elif _FORMING.match(name):
        points = 1
    elif re.search(_NOUN, name, re.I):
        points = 0
    else:
        return None
    named = [name, *(arg.arg for arg in (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs))]
    return (
        points
        + 2 * module
        + 2 * any(_MINERS.search(word) for word in named)
        + (role_of_path(rel) == "validator")
        - 2 * transport
        - 2 * ("base" in parts[:-1])  # the code that every subnet has from the template
    )
