"""Which code sets weights on the chain: the calls of bittensor 10 and 11, and the extrinsics by name."""

from __future__ import annotations

import ast
import re

from auditor.documents import mention
from auditor.files import Repo, beside, line_at, posix, vendored
from auditor.imports import call_name
from auditor.model import PASS, WARN, Check, evidence, make_check, miss
from auditor.signs import mainly_native
from auditor.testsuite import is_test_path

_CALL = r"(?:batch_)?(?:set|commit)(?:_(?:crv3|timelocked))?(?:_mechanism)?_weights(?:_for|_extrinsic)?"
WEIGHT_WORDS = re.compile(rf"\b(?:SetWeights|{_CALL})\b")
DEFINED = 3


def check_set_weights(repo: Repo) -> Check:
    """Every file counts, not only the first that names set_weights; test code alone does not."""
    check = ("set_weights", "set_weights", "security")
    found, tests, named = [], [], []
    for rel in repo.py_files():
        text = None if vendored(rel) else repo.text(rel)
        match = WEIGHT_WORDS.search(text) if text and ("_weights" in text or "SetWeights" in text) else None
        if match is None:
            continue
        path = posix(rel)
        named.append((path, line_at(text, match.start())))
        for node in repo.nodes(rel):
            if (hit := weight_setting(node)) is None:
                continue
            rank, what = hit
            if is_test_path(rel):
                tests.append((path, node.lineno, what))
            else:
                place = (rank == DEFINED, beside(rel), rank, "valid" not in path.lower())
                found.append((place, path, node.lineno, what))
    if found:
        place, path, line, what = min(found)
        summary = "Validator defines set_weights." if place[0] else "Validator calls set_weights."
        return make_check(*check, PASS, summary, [evidence(path, line, what)])
    if tests:
        path, line, what = tests[0]
        message = f"{what} in test code"
        return make_check(*check, WARN, "Only test code calls set_weights.", [evidence(path, line, message)])
    if named:
        summary = "set_weights is mentioned in Python but not called."
        return make_check(*check, WARN, summary, [evidence(*named[0], "set_weights mention")])
    if native := mainly_native(repo):
        summary = (
            f"No set_weights call found in the Python code. The repository has {native.count} "
            f"{native.language} source files, which are not analysed; verify manually."
        )
        return make_check(*check, WARN, summary, [native.evidence])
    if documented := mention(repo, WEIGHT_WORDS):
        return make_check(*check, WARN, "set_weights is documented but not implemented.", [documented])
    return miss(*check, "No set_weights call found.")


def weight_setting(node: ast.AST) -> tuple[int, str] | None:
    """(rank, what) when the node sets weights on the chain; the lowest rank is the clearest."""
    if isinstance(node, ast.Call):
        name = call_name(node.func)
        if name == "SetWeights":
            return 0, "SetWeights call (bittensor 11)"
        if re.fullmatch(_CALL, name):
            return _directness(node.func), f"{name} call"
        for keyword in node.keywords:
            if (
                keyword.arg == "call_function"
                and isinstance(keyword.value, ast.Constant)
                and re.fullmatch(_CALL, str(keyword.value.value))
            ):
                return 0, f"{keyword.value.value} extrinsic"
    elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        if node.name == "set_weights" and not stub_function(node):
            return DEFINED, "set_weights definition"
    return None


def _directness(called: ast.expr) -> int:
    """0 for a call on the chain's client, 1 on something else, 2 for the program's own set_weights."""
    if not isinstance(called, ast.Attribute):
        return 2
    owner = call_name(called.value.func) if isinstance(called.value, ast.Call) else call_name(called.value)
    if re.search(r"(?i)sub(?:tensor|strate)", owner):
        return 0
    return 2 if owner in {"cls", "self", "super"} else 1


def stub_function(node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """A constant or unchanged argument alone is weak implementation evidence."""
    body = [s for s in node.body if not (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant))]
    if not body or (len(body) == 1 and isinstance(body[0], (ast.Pass, ast.Raise))):
        return True
    if len(body) != 1 or not isinstance(body[0], ast.Return):
        return False
    result = body[0].value
    if isinstance(result, ast.Name):
        return any(arg.arg == result.id for arg in (*node.args.posonlyargs, *node.args.args))
    return result is None or isinstance(result, ast.Constant)
