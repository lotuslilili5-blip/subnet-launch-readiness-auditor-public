"""The twenty launch-readiness checks."""

from __future__ import annotations

import ast
import os
import re
import shlex
import subprocess
import time
from pathlib import Path
from urllib.parse import unquote

from auditor.entrypoint import evaluate_entry
from auditor.files import Repo, line_at, posix, read_text
from auditor.model import PASS, WARN, FAIL, Check, evidence, make_check
from auditor.secrets import kind_label, scan_secrets

try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - Python 3.11+ has tomllib
    tomllib = None  # type: ignore[assignment]

CHECK_IDS = (
    "readme_description",
    "readme_setup",
    "readme_miner",
    "readme_validator",
    "deps_versioned",
    "license",
    "links",
    "miner_entrypoint",
    "validator_entrypoint",
    "protocol",
    "reward_logic",
    "tests",
    "ci",
    "mechanism_docs",
    "anti_gaming",
    "set_weights",
    "deployment_netuid",
    "no_hardcoded_keys",
    "gitignore_wallet",
    "activity_hint",
)

_README_NAMES = ("README.md", "README.rst", "README.txt", "README")
_LICENSE_NAMES = ("LICENSE", "LICENSE.md", "LICENSE.txt", "LICENCE", "LICENCE.md", "COPYING")
_DEP_NAMES = {
    "requirements.txt",
    "requirements-dev.txt",
    "requirements_dev.txt",
    "requirements-test.txt",
    "constraints.txt",
    "pyproject.toml",
    "setup.py",
    "setup.cfg",
    "pipfile",
}

_SETUP_HEAD = re.compile(
    r"(?i)^(install|installation|setup|getting started|quick\s*start|quickstart|development setup)\b"
)
_SETUP_CMD = re.compile(
    r"(?i)\b(pip3?\s+install|poetry\s+install|pipenv|conda\s+install|docker(?:\s+|-)"
    r"compose|python3?\s+-m\s+venv|uv\s+pip|pdm\s+install)\b"
)
_MINER_HEAD = re.compile(r"(?i)\bminer\b")
_VALIDATOR_HEAD = re.compile(r"(?i)\bvalidator\b")
_MINER_CMD = re.compile(
    r"(?i)(neurons[/\\]miner|scripts[/\\][^\s]*miner|run_miner|start_miner|"
    r"\bminer\.py\b|--miner\b|pm2[^\n]*\bminer\b)"
)
_VALIDATOR_CMD = re.compile(
    r"(?i)(neurons[/\\]validator|scripts[/\\][^\s]*validator|run_validator|start_validator|"
    r"\bvalidator\.py\b|--validator\b|pm2[^\n]*\bvalidator\b)"
)
_MECH_HEAD = re.compile(r"(?i)\b(mechanism|incentive|rewards?|scoring|emission)\b")
_MECH_FILE = re.compile(r"(?i)(mechanism|incentive|reward|scoring)")
_MECH_MENTION = re.compile(r"(?i)\b(incentive mechanism|reward mechanism|mechanism design|scoring)\b")
_LICENSE_BODY = re.compile(
    r"(?i)\b(mit|apache|gpl|bsd|isc|mpl|mozilla|unlicense|lgpl|agpl|cc0|copyright|"
    r"permission is hereby granted)\b"
)
_REQ_SPLIT = re.compile(r"\s+#")
_REQ_RE = re.compile(
    r"^(?P<name>[A-Za-z0-9][A-Za-z0-9_.\-]*(?:\[[^\]]+\])?)"
    r"(?:\s*(?P<spec>(?:==|>=|<=|!=|~=|>|<)\s*[^,;\s]+"
    r"(?:\s*,\s*(?:==|>=|<=|!=|~=|>|<)\s*[^,;\s]+)*))?\s*$"
)
_ANTI = re.compile(
    r"(?i)(anti[-_ ]?gam|sybil|collusion|commit[-_ ]?reveal|weight[-_ ]?copy|"
    r"copy(?:ing)?\s+weights|plagiar|duplicate[-_ ]?(?:check|detect|submission|response)|"
    r"outlier|rate[-_ ]?limit|replay)"
)
_NETUID_VALUE = re.compile(
    r"(?i)(?:--netuid\s*[:=]?\s*|netuid\s*[:=]\s*|NETUID\s*[:=]\s*|netuid\s+)"
    r"(\$?\{?[A-Za-z_][A-Za-z0-9_]*\}?|\d+)"
)
_NETUID_ENV = re.compile(r"""(?i)(?:getenv|environ(?:\.get)?)\s*[\[\(]\s*['\"]NETUID['\"]""")
_NETUID_WORD = re.compile(r"(?i)\bnetuid\b")
_TEST_CMD = re.compile(
    r"(?i)^(?:\w+=\S+\s+)*(?:(?:poetry|pipenv|uv|pdm)\s+run\s+)?"
    r"(?:(?:\S*/)?python(?:3(?:\.\d+)?)?\s+-m\s+)?"
    r"(?:(?:\S*/)?(?:pytest|unittest|nose2?|tox)|make\s+(?:test|check)|"
    r"cargo\s+test|go\s+test|npm\s+(?:run\s+)?test)(?:\s|$)"
)
_MD_LINK = re.compile(r"\[([^\]]*)\]\(([^)]+)\)")
_AUTO_LINK = re.compile(r"<(https?://[^>\s]+)>")
_BARE_LINK = re.compile(r"https?://[^\s)>\]]+")
_PLACE_URL = re.compile(r"(?i)(example\.com|example\.org|example\.net|localhost|127\.0\.0\.1|0\.0\.0\.0|your[-_]?url|changeme|placeholder|todo)")
_REWARD_NAME = re.compile(r"(?i)(reward|incentive|penaliz|penalt|score_response|calculate_score|scoring|(?:^|_)scores?$)")
_HTTP_ATTR = {"route", "get", "post", "put", "delete", "patch", "api_route", "endpoint"}
_ACTIVITY_DAYS = 45


def run_checks(
    repo: Repo,
    entrypoint: str | Path | None = None,
    role_entrypoints: dict[str, tuple[Path, str | None]] | None = None,
) -> list[Check]:
    roles = role_entrypoints or {}
    readers = (
        check_readme_description,
        check_readme_setup,
        check_readme_miner,
        check_readme_validator,
        check_deps_versioned,
        check_license,
        check_links,
        lambda r: check_miner_entrypoint(r, entrypoint, roles.get("miner")),
        lambda r: check_validator_entrypoint(r, entrypoint, roles.get("validator")),
        check_protocol,
        check_reward_logic,
        check_tests,
        check_ci,
        check_mechanism_docs,
        check_anti_gaming,
        check_set_weights,
        check_deployment_netuid,
        check_no_hardcoded_keys,
        check_gitignore_wallet,
        check_activity_hint,
    )
    checks = [fn(repo) for fn in readers]
    ids = tuple(item.id for item in checks)
    if ids != CHECK_IDS:
        raise RuntimeError(f"check order drifted: {ids}")
    return checks


def check_readme_description(repo: Repo) -> Check:
    found = _readme(repo)
    if found is None:
        return _miss("readme_description", "README description", "docs", "README is missing.")
    rel, lines = found
    for start, text in _paragraphs(lines):
        words = text.split()
        if len(text) >= 40 and len(words) >= 5:
            return make_check(
                "readme_description",
                "README description",
                "docs",
                PASS,
                "README has a project description.",
                [evidence(posix(rel), start, "description paragraph")],
            )
        if len(text) >= 10:
            return make_check(
                "readme_description",
                "README description",
                "docs",
                WARN,
                "README description is too short to explain the subnet.",
                [evidence(posix(rel), start, "short description paragraph")],
            )
    return make_check(
        "readme_description",
        "README description",
        "docs",
        FAIL,
        "README has no descriptive paragraph.",
        [evidence(posix(rel), 1, "no description paragraph")],
    )


def check_readme_setup(repo: Repo) -> Check:
    return _readme_topic(
        repo,
        "readme_setup",
        "README setup",
        _SETUP_HEAD,
        _SETUP_CMD,
        "Setup instructions are documented.",
        "README does not document setup or install.",
    )


def check_readme_miner(repo: Repo) -> Check:
    return _readme_role(repo, "miner")


def check_readme_validator(repo: Repo) -> Check:
    return _readme_role(repo, "validator")


# A run command for a role: an interpreter/process-manager invocation naming
# the role entrypoint, or a shared dispatcher invoked with the role. A bare
# filename (directory tree, prose mention) is not a run command.
_ROLE_RUN_CMD = {
    role: re.compile(
        rf"(?i)(?:python3?\s+(?:-m\s+)?[\w./\\-]*{role}[\w./\\-]*\.py\b"
        rf"|python3?\s+[\w./\\-]*\.py\s+{role}\b"
        rf"|pm2\s+start\b[^\n]*\b{role}\b"
        rf"|docker(?:\s+compose)?\s+(?:run|up)\b[^\n]*\b{role}\b"
        rf"|\./[\w./\\-]*{role}[\w./\\-]*\.sh\b)"
    )
    for role in ("miner", "validator")
}
_RUN_HEAD = re.compile(r"(?i)\b(run|running|usage|start|starting|launch)\b")


def _readme_role(repo: Repo, role: str) -> Check:
    """Pass only on a documented run command for the role.

    Strong evidence: a fenced code block anywhere in the README containing a
    run command for the role, or a run-command line inside a section whose
    heading names the role (or running/usage). A heading, directory-tree
    line, or prose mention alone is warn, not pass: keyword presence does
    not prove a reader can start the neuron.
    """
    check_id = f"readme_{role}"
    name = f"README {role}"
    found = _readme(repo)
    if found is None:
        return _miss(check_id, name, "docs", "README is missing.")
    rel, lines = found
    cmd_re = _ROLE_RUN_CMD[role]
    head_re = _MINER_HEAD if role == "miner" else _VALIDATOR_HEAD
    mention: tuple[int, str] | None = None
    section = ""
    in_fence = False
    for index, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("```") or stripped.startswith("~~~"):
            in_fence = not in_fence
            continue
        is_heading, title, _consumed = _heading_at(lines, index)
        if is_heading and not in_fence:
            section = title
            if mention is None and head_re.search(title):
                mention = (index + 1, f"{role} heading")
            continue
        if cmd_re.search(line) and (
            in_fence or head_re.search(section) or _RUN_HEAD.search(section)
        ):
            return make_check(
                check_id,
                name,
                "docs",
                PASS,
                f"README documents how to run the {role}.",
                [evidence(posix(rel), index + 1, f"documented {role} command")],
            )
        if mention is None and head_re.search(line):
            mention = (index + 1, f"{role} mention")
    if mention is not None:
        return make_check(
            check_id,
            name,
            "docs",
            WARN,
            f"README mentions the {role} but shows no run command for it "
            "(heading/tree/prose mention is not run documentation).",
            [evidence(posix(rel), mention[0], mention[1])],
        )
    return make_check(
        check_id,
        name,
        "docs",
        FAIL,
        f"README does not document the {role} entrypoint.",
        [evidence(posix(rel), 1, f"no {role} mention or run command")],
    )


def check_deps_versioned(repo: Repo) -> Check:
    manifests = _dep_files(repo)
    if not manifests:
        return _miss(
            "deps_versioned",
            "Dependencies versioned",
            "structure",
            "No requirements.txt, pyproject.toml, setup.py, setup.cfg, or Pipfile.",
        )
    specs: list[tuple[bool, str, str, int]] = []
    unclear: list[tuple[str, int, str]] = []
    for rel in manifests:
        text = repo.text(rel)
        if text is None:
            continue
        parsed, unknown = _parse_deps(rel, text, repo)
        specs.extend(parsed)
        unclear.extend(unknown)
    if not specs and unclear:
        path, line, message = unclear[0]
        return make_check(
            "deps_versioned",
            "Dependencies versioned",
            "structure",
            WARN,
            "A dependency manifest exists but versions could not be confirmed.",
            [evidence(path, line, message)],
        )
    if not specs:
        rel = manifests[0]
        return make_check(
            "deps_versioned",
            "Dependencies versioned",
            "structure",
            FAIL,
            "Dependency manifests declare no third-party requirements.",
            [evidence(posix(rel), 1, "no requirements parsed")],
        )
    pinned = [item for item in specs if item[0]]
    loose = [item for item in specs if not item[0]]
    if loose and pinned:
        path, line = loose[0][2], loose[0][3]
        return make_check(
            "deps_versioned",
            "Dependencies versioned",
            "structure",
            WARN,
            f"{len(pinned)} pinned and {len(loose)} unpinned requirements.",
            [evidence(path, line, "requirement without version")],
        )
    if loose:
        path, line = loose[0][2], loose[0][3]
        return make_check(
            "deps_versioned",
            "Dependencies versioned",
            "structure",
            FAIL,
            "Dependencies are declared without version specifiers.",
            [evidence(path, line, "requirement without version")],
        )
    path, line = pinned[0][2], pinned[0][3]
    return make_check(
        "deps_versioned",
        "Dependencies versioned",
        "structure",
        PASS,
        f"All {len(pinned)} declared requirements carry a version specifier.",
        [evidence(path, line, "versioned requirement")],
    )


def check_license(repo: Repo) -> Check:
    for name in _LICENSE_NAMES:
        rel = Path(name)
        text = repo.text(rel)
        if text is None:
            continue
        stripped = text.strip()
        if not stripped:
            return make_check(
                "license",
                "LICENSE",
                "docs",
                WARN,
                "LICENSE file is empty.",
                [evidence(name, 1, "empty license file")],
            )
        if len(stripped) < 40 or not _LICENSE_BODY.search(stripped):
            return make_check(
                "license",
                "LICENSE",
                "docs",
                WARN,
                "LICENSE file does not look like a recognized license.",
                [evidence(name, 1, "short or unrecognized license")],
            )
        return make_check(
            "license",
            "LICENSE",
            "docs",
            PASS,
            "LICENSE file is present.",
            [evidence(name, 1, "license file")],
        )
    return _miss("license", "LICENSE", "docs", "LICENSE file is missing.")


def check_links(repo: Repo) -> Check:
    """Record links and do not fetch them. Relative targets are checked for
    existence on disk; placeholder or missing targets warn."""
    found: list[tuple[str, int, str, str | None]] = []
    for rel in repo.files:
        if rel.suffix.lower() not in {".md", ".rst", ".txt"} and rel.name.upper() != "README":
            continue
        text = repo.text(rel)
        if text is None:
            continue
        found.extend(_links_in(repo, posix(rel), text))
    if not found:
        readme = _readme(repo)
        path = posix(readme[0]) if readme else "."
        line = 1 if readme else 0
        return make_check(
            "links",
            "Links",
            "docs",
            WARN,
            "No documentation links found. Nothing was fetched.",
            [evidence(path, line, "no links; not fetched")],
        )
    issues = [item for item in found if item[3]]
    goods = [item for item in found if not item[3]]
    evidence_items = []
    for path, line, url, issue in (issues or goods)[:8]:
        if issue:
            evidence_items.append(evidence(path, line, f"{issue}: {_redact_url(url)}"))
        elif url.lower().startswith(("http://", "https://", "mailto:", "tel:")):
            evidence_items.append(evidence(path, line, f"external, not fetched: {_redact_url(url)}"))
        else:
            evidence_items.append(evidence(path, line, f"relative target exists: {_redact_url(url)}"))
    if issues:
        return make_check(
            "links",
            "Links",
            "docs",
            WARN,
            "At least one documentation link is a placeholder or points at a "
            "relative target missing on disk. External links were not fetched.",
            evidence_items,
        )
    return make_check(
        "links",
        "Links",
        "docs",
        PASS,
        "Documentation links are well formed and relative targets exist on "
        "disk. External targets were not fetched.",
        evidence_items,
    )


def check_miner_entrypoint(
    repo: Repo,
    entrypoint: str | Path | None = None,
    role_entrypoint: tuple[Path, str | None] | None = None,
) -> Check:
    return _entry_check(repo, "miner", entrypoint, role_entrypoint)


def check_validator_entrypoint(
    repo: Repo,
    entrypoint: str | Path | None = None,
    role_entrypoint: tuple[Path, str | None] | None = None,
) -> Check:
    return _entry_check(repo, "validator", entrypoint, role_entrypoint)


def check_protocol(repo: Repo) -> Check:
    hits: list[tuple[str, int, str]] = []
    for rel in repo.py_files():
        if _is_test_path(rel):
            continue
        text = repo.text(rel)
        if text is None:
            continue
        hits.extend(_protocol_hits(posix(rel), text))
    for rel in repo.files:
        if not _looks_like_schema(rel):
            continue
        text = repo.text(rel) or ""
        if re.search(r"(?i)(openapi|swagger|btauth|\"paths\"|^paths:)", text):
            hits.append((posix(rel), 1, "API schema file"))
    if hits:
        # Prefer implementation evidence over docs/examples when both exist.
        hits.sort(key=lambda item: Path(item[0]).parts[0].lower() in {"docs", "doc", "examples", "example"})
        path, line, message = hits[0]
        return make_check(
            "protocol",
            "Protocol",
            "structure",
            PASS,
            "Protocol surface found (Synapse, HTTP/API, schema, btauth/1 "
            "signed requests via bittensor.http_auth or hotkey-signed headers, "
            "or wire-format definitions in a protocol module).",
            [evidence(path, line, message)],
        )
    mention = _docs_mention(repo, re.compile(r"(?i)\b(synapse|btauth|openapi|fastapi|flask)\b"))
    if mention:
        return make_check(
            "protocol",
            "Protocol",
            "structure",
            WARN,
            "Protocol is mentioned in docs but not implemented in code or a schema file.",
            [mention],
        )
    return _miss(
        "protocol",
        "Protocol",
        "structure",
        "No Synapse, HTTP route, API schema, btauth/1 signed request "
        "(bittensor.http_auth or hotkey-signed headers), or protocol "
        "wire-format definition found.",
    )


def _stub_function(node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """A constant or unchanged argument alone is weak implementation evidence."""
    body = [
        s for s in node.body
        if not (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant))
    ]
    if not body or (len(body) == 1 and isinstance(body[0], (ast.Pass, ast.Raise))):
        return True
    if len(body) != 1 or not isinstance(body[0], ast.Return):
        return False
    result = body[0].value
    if isinstance(result, ast.Name):
        return any(arg.arg == result.id for arg in (*node.args.posonlyargs, *node.args.args))
    return result is None or isinstance(result, ast.Constant)


def check_reward_logic(repo: Repo) -> Check:
    candidate = None
    for rel in repo.py_files():
        if _is_test_path(rel):
            continue
        text = repo.text(rel)
        if text is None:
            continue
        try:
            tree = ast.parse(text)
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            named = _REWARD_NAME.search(node.name)
            if named and not _stub_function(node):
                return make_check(
                    "reward_logic",
                    "Reward logic",
                    "structure",
                    PASS,
                    "Reward or scoring function found.",
                    [evidence(posix(rel), node.lineno, f"function {node.name}")],
                )
            if candidate is None and (named or rel.stem.lower() in {
                "reward", "rewards", "incentive", "scoring", "score"
            }):
                candidate = evidence(posix(rel), node.lineno, "candidate scoring function")
    if candidate:
        return make_check("reward_logic", "Reward logic", "structure", WARN,
                          "A candidate was found but scoring logic was not confirmed.",
                          [candidate])
    mention = _docs_mention(repo, re.compile(r"(?i)\b(reward function|incentive|scoring)\b"))
    if mention:
        return make_check(
            "reward_logic",
            "Reward logic",
            "structure",
            WARN,
            "Reward logic is described in docs but no scoring function was found.",
            [mention],
        )
    return _miss("reward_logic", "Reward logic", "structure", "No reward or scoring function found.")


def check_tests(repo: Repo) -> Check:
    files = [rel for rel in repo.py_files() if _is_test_path(rel)]
    if not files:
        return _miss("tests", "Tests", "tests_ci", "No test files found.")
    real: list[tuple[str, int, str]] = []
    empty: list[tuple[str, int, str]] = []
    for rel in files:
        text = repo.text(rel)
        if text is None:
            continue
        try:
            tree = ast.parse(text)
        except SyntaxError as exc:
            empty.append((posix(rel), exc.lineno or 1, "test file does not parse"))
            continue
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_"):
                bucket = real if _test_has_assertion(node.body) else empty
                bucket.append((posix(rel), node.lineno, node.name))
            if isinstance(node, ast.ClassDef) and (
                node.name.startswith("Test") or _bases_testcase(node)
            ):
                for item in node.body:
                    if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name.startswith("test_"):
                        bucket = real if _test_has_assertion(item.body) else empty
                        bucket.append((posix(rel), item.lineno, f"{node.name}.{item.name}"))
    if real:
        path, line, name = real[0]
        return make_check(
            "tests",
            "Tests",
            "tests_ci",
            PASS,
            f"Found {len(real)} test(s) with assertion/validation evidence.",
            [evidence(path, line, f"test {name}")],
        )
    if empty or files:
        path, line, name = empty[0] if empty else (posix(files[0]), 1, "no test functions")
        return make_check(
            "tests",
            "Tests",
            "tests_ci",
            WARN,
            "Test files exist but no test asserts or validates anything "
            "(print/pass-only tests do not count).",
            [evidence(path, line, name)],
        )
    return _miss("tests", "Tests", "tests_ci", "No test files found.")


def check_ci(repo: Repo) -> Check:
    files = [rel for rel in repo.files if _is_ci_path(rel)]
    if not files:
        return _miss("ci", "CI", "tests_ci", "No CI configuration found.")
    runners: list[tuple[str, int]] = []
    for rel in files:
        text = repo.text(rel) or ""
        for command, line in _ci_commands(text, rel):
            if _runs_tests(command):
                runners.append((posix(rel), line))
                break
    if runners:
        path, line = runners[0]
        return make_check(
            "ci",
            "CI",
            "tests_ci",
            PASS,
            "CI declares a test command. Execution was not verified.",
            [evidence(path, line, "test command in CI")],
        )
    return make_check(
        "ci",
        "CI",
        "tests_ci",
        WARN,
        "CI exists but a supported test command was not identified.",
        [evidence(posix(files[0]), 1, "CI file without an executed test command")],
    )


def check_mechanism_docs(repo: Repo) -> Check:
    for rel in repo.files:
        if rel.suffix.lower() not in {".md", ".rst", ".txt"}:
            continue
        if not _MECH_FILE.search(rel.stem):
            continue
        text = repo.text(rel) or ""
        if len(text.strip()) >= 80:
            return make_check(
                "mechanism_docs",
                "Mechanism docs",
                "docs",
                PASS,
                "Dedicated mechanism or incentive document found.",
                [evidence(posix(rel), 1, "mechanism document")],
            )
        return make_check(
            "mechanism_docs",
            "Mechanism docs",
            "docs",
            WARN,
            "Mechanism document is too short.",
            [evidence(posix(rel), 1, "short mechanism document")],
        )
    for rel in _doc_files(repo):
        text = repo.text(rel)
        if text is None:
            continue
        section = _section_body(text, _MECH_HEAD)
        if section is None:
            continue
        line, body = section
        if len(body.strip()) >= 80:
            return make_check(
                "mechanism_docs",
                "Mechanism docs",
                "docs",
                PASS,
                "Mechanism or incentive section explains the scoring design.",
                [evidence(posix(rel), line, "mechanism section")],
            )
        return make_check(
            "mechanism_docs",
            "Mechanism docs",
            "docs",
            WARN,
            "Mechanism section is present but thin.",
            [evidence(posix(rel), line, "short mechanism section")],
        )
    mention = _docs_mention(repo, _MECH_MENTION)
    if mention:
        return make_check(
            "mechanism_docs",
            "Mechanism docs",
            "docs",
            WARN,
            "Mechanism is mentioned without a full explanation.",
            [mention],
        )
    return _miss(
        "mechanism_docs",
        "Mechanism docs",
        "docs",
        "No incentive or mechanism documentation found.",
    )


def check_anti_gaming(repo: Repo) -> Check:
    for rel in repo.py_files():
        text = repo.text(rel)
        if text is None:
            continue
        match = _ANTI.search(text)
        if match:
            return make_check(
                "anti_gaming",
                "Anti-gaming",
                "security",
                PASS,
                "Anti-gaming control found in code.",
                [evidence(posix(rel), line_at(text, match.start()), "anti-gaming signal")],
            )
    mention = _docs_mention(repo, _ANTI)
    if mention:
        return make_check(
            "anti_gaming",
            "Anti-gaming",
            "security",
            WARN,
            "Anti-gaming is mentioned in docs but not in code.",
            [mention],
        )
    return _miss(
        "anti_gaming",
        "Anti-gaming",
        "security",
        "No sybil, weight-copy, commit-reveal, or similar anti-gaming control found.",
    )


def check_set_weights(repo: Repo) -> Check:
    for rel in repo.py_files():
        text = repo.text(rel)
        if text is None:
            continue
        try:
            tree = ast.parse(text)
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and _call_name(node.func) == "set_weights":
                return make_check(
                    "set_weights",
                    "set_weights",
                    "security",
                    PASS,
                    "Validator calls set_weights.",
                    [evidence(posix(rel), node.lineno, "set_weights call")],
                )
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == "set_weights":
                return make_check(
                    "set_weights",
                    "set_weights",
                    "security",
                    PASS,
                    "Validator defines set_weights.",
                    [evidence(posix(rel), node.lineno, "set_weights definition")],
                )
        match = re.search(r"\bset_weights\b", text)
        if match:
            return make_check(
                "set_weights",
                "set_weights",
                "security",
                WARN,
                "set_weights is mentioned in Python but not called.",
                [evidence(posix(rel), line_at(text, match.start()), "set_weights mention")],
            )
    mention = _docs_mention(repo, re.compile(r"\bset_weights\b"))
    if mention:
        return make_check(
            "set_weights",
            "set_weights",
            "security",
            WARN,
            "set_weights is documented but not implemented.",
            [mention],
        )
    return _miss("set_weights", "set_weights", "security", "No set_weights call found.")


def check_deployment_netuid(repo: Repo) -> Check:
    value_hit: tuple[str, int] | None = None
    word_hit: tuple[str, int] | None = None
    for rel in repo.files:
        if not _netuid_file(rel):
            continue
        text = repo.text(rel)
        if text is None:
            continue
        path = posix(rel)
        match = _NETUID_VALUE.search(text) or _NETUID_ENV.search(text)
        if match and value_hit is None:
            value_hit = (path, line_at(text, match.start()))
            break
        word = _NETUID_WORD.search(text)
        if word and word_hit is None:
            word_hit = (path, line_at(text, word.start()))
    if value_hit:
        path, line = value_hit
        return make_check(
            "deployment_netuid",
            "Deployment NetUID",
            "structure",
            PASS,
            "Deployment configuration names a NetUID value or environment variable.",
            [evidence(path, line, "NetUID value or environment reference")],
        )
    if word_hit:
        path, line = word_hit
        return make_check(
            "deployment_netuid",
            "Deployment NetUID",
            "structure",
            WARN,
            "NetUID is mentioned without a value or environment variable.",
            [evidence(path, line, "netuid without a value")],
        )
    return _miss(
        "deployment_netuid",
        "Deployment NetUID",
        "structure",
        "Deployment docs and code do not mention NetUID.",
    )


def check_no_hardcoded_keys(repo: Repo) -> Check:
    findings = scan_secrets(repo)
    scanned = sum(repo.text(rel) is not None for rel in repo.files)
    skipped = len(repo.files) - scanned
    coverage = evidence(".", 0, f"{scanned} text files scanned, {skipped} skipped in inventory")
    if not findings:
        complete = scanned > 0 and not skipped
        return make_check(
            "no_hardcoded_keys",
            "No hardcoded keys",
            "security",
            PASS if complete else WARN,
            "No matches in scanned text." if complete else
            "No matches in scanned text. Coverage is incomplete or empty.",
            [coverage],
        )
    blocking = []
    review = []
    for item in findings:
        where = _non_runtime_key_location(repo, item.path, item.line)
        (review if where else blocking).append((item, where))
    items = [
        evidence(item.path, item.line, f"hardcoded {kind_label(item.kind)} detected (redacted)")
        for item, _where in blocking
    ] + [
        evidence(item.path, item.line,
                 f"possible {kind_label(item.kind)} in {where} (redacted; review manually)")
        for item, where in review
    ]
    items = items[:20]
    if not blocking:
        return make_check(
            "no_hardcoded_keys",
            "No hardcoded keys",
            "security",
            WARN,
            f"Possible key material in {len(review)} place(s), all in test, fixture or "
            "documentation paths. Values are redacted; review manually. Not a hard fail.",
            [*items, coverage],
        )
    extra = (f"; {len(review)} more in test, fixture or documentation paths (review manually)"
             if review else "")
    return make_check(
        "no_hardcoded_keys",
        "No hardcoded keys",
        "security",
        FAIL,
        f"Hardcoded key material detected in {len(blocking)} place(s) outside test, "
        f"fixture and documentation paths{extra}. Values are redacted.",
        [*items, coverage],
        hard_fail=True,
    )


_FIXTURE_DIRS = {"fixtures", "fixture", "__fixtures__", "testdata", "test_data", "test-data"}
_DOC_DIRS = {"docs", "doc"}
_DOC_SUFFIXES = {".md", ".markdown", ".mdx", ".rst"}


def _non_runtime_key_location(repo: Repo, path: str, line: int) -> str | None:
    """Name the non-runtime location of a key finding, or None for runtime code.

    Test code, fixtures and documentation commonly carry published test
    vectors and placeholder examples. Findings there are reported for manual
    review instead of failing the gate; findings anywhere else still do.
    """
    rel = Path(path)
    dirs = {part.lower() for part in rel.parts[:-1]}
    if _is_test_path(rel):
        return "test code"
    if dirs & _FIXTURE_DIRS:
        return "test fixtures"
    if dirs & _DOC_DIRS or rel.suffix.lower() in _DOC_SUFFIXES:
        return "documentation"
    if rel.suffix.lower() == ".rs":
        text = repo.text(rel) or ""
        before = text.splitlines()[: max(0, line - 1)]
        if any(re.match(r"\s*#\[cfg\(test\)\]", row) for row in before):
            return "Rust test module"
    return None


def check_gitignore_wallet(repo: Repo) -> Check:
    rel = Path(".gitignore")
    text = repo.text(rel)
    if text is None:
        nested = [path for path in repo.files if path.name == ".gitignore"]
        if nested:
            return make_check(
                "gitignore_wallet",
                ".gitignore wallet/hotkey",
                "security",
                WARN,
                "Only a nested .gitignore exists; root should ignore wallets and hotkeys.",
                [evidence(posix(nested[0]), 1, "nested gitignore")],
            )
        return _miss(
            "gitignore_wallet",
            ".gitignore wallet/hotkey",
            "security",
            "Root .gitignore is missing, so wallets and hotkeys are not ignored.",
        )
    patterns = []
    for index, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or stripped.startswith("!"):
            continue
        patterns.append((index, stripped.lower()))
    blob = "\n".join(item[1] for item in patterns)
    has_wallet = re.search(r"wallet|\.bittensor|coldkey", blob) is not None
    has_hotkey = re.search(r"hotkey|\.bittensor", blob) is not None
    has_wallets_dir = re.search(r"wallets", blob) is not None
    if has_wallets_dir or ".bittensor" in blob or (has_wallet and has_hotkey):
        line = next(index for index, value in patterns if re.search(r"wallet|hotkey|\.bittensor|coldkey", value))
        return make_check(
            "gitignore_wallet",
            ".gitignore wallet/hotkey",
            "security",
            PASS,
            ".gitignore ignores wallet and hotkey material.",
            [evidence(".gitignore", line, "wallet/hotkey ignore pattern")],
        )
    if has_wallet or has_hotkey:
        line = next(index for index, value in patterns if re.search(r"wallet|hotkey|\.bittensor|coldkey", value))
        return make_check(
            "gitignore_wallet",
            ".gitignore wallet/hotkey",
            "security",
            WARN,
            ".gitignore covers only part of wallet and hotkey paths.",
            [evidence(".gitignore", line, "partial wallet/hotkey ignore")],
        )
    return make_check(
        "gitignore_wallet",
        ".gitignore wallet/hotkey",
        "security",
        FAIL,
        ".gitignore does not ignore wallets or hotkeys.",
        [evidence(".gitignore", 1, "no wallet or hotkey pattern")],
    )


def check_activity_hint(repo: Repo) -> Check:
    """Local activity hint. Unscored, and it never contacts the network."""
    git_line = _git_activity(repo.root)
    if git_line is not None:
        status, summary, when = git_line
        return make_check(
            "activity_hint",
            "Activity hint",
            "activity",
            status,
            summary,
            [evidence(".", 0, when)],
            scored=False,
        )
    newest: tuple[float, Path] | None = None
    for rel in repo.files:
        if rel.suffix.lower() not in {".py", ".md", ".rst", ".txt", ".toml", ".yml", ".yaml"}:
            continue
        try:
            stamp = (repo.root / rel).stat().st_mtime
        except OSError:
            continue
        if newest is None or stamp > newest[0]:
            newest = (stamp, rel)
    if newest is None:
        return make_check(
            "activity_hint",
            "Activity hint",
            "activity",
            WARN,
            "No source files to date. Unscored hint; no network lookup.",
            [evidence(".", 0, "no dated source files")],
            scored=False,
        )
    stamp, rel = newest
    age_days = (time.time() - stamp) / 86400
    status = PASS if age_days <= _ACTIVITY_DAYS else WARN
    summary = (
        f"Newest source file is {age_days:.0f} days old. "
        "Unscored hint from local mtimes; no network lookup."
    )
    return make_check(
        "activity_hint",
        "Activity hint",
        "activity",
        status,
        summary,
        [evidence(posix(rel), 1, f"mtime age {age_days:.0f} days")],
        scored=False,
    )


def _entry_check(
    repo: Repo,
    role: str,
    entrypoint: str | Path | None = None,
    role_entrypoint: tuple[Path, str | None] | None = None,
) -> Check:
    result = evaluate_entry(repo, role, entrypoint, role_entrypoint)
    check_id = f"{role}_entrypoint"
    title = f"{role.capitalize()} entrypoint"
    status = PASS if result.ok else (WARN if result.unsupported else FAIL)
    return make_check(
        check_id,
        title,
        "structure",
        status,
        result.summary,
        list(result.evidence),
        hard_fail=status == FAIL,
    )


def _miss(check_id: str, name: str, category: str, summary: str) -> Check:
    return make_check(check_id, name, category, FAIL, summary, [evidence(".", 0, summary)])


def _readme(repo: Repo) -> tuple[Path, list[str]] | None:
    for name in _README_NAMES:
        rel = Path(name)
        text = repo.text(rel)
        if text is None:
            continue
        return rel, text.splitlines()
    return None


def _paragraphs(lines: list[str]) -> list[tuple[int, str]]:
    paragraphs: list[tuple[int, str]] = []
    index = 0
    in_fence = False
    while index < len(lines):
        line = lines[index]
        stripped = line.strip()
        if stripped.startswith("```") or stripped.startswith("~~~"):
            in_fence = not in_fence
            index += 1
            continue
        heading, _title, consumed = _heading_at(lines, index)
        if heading:
            index += consumed
            continue
        if in_fence or not stripped or _is_badge(stripped) or stripped.startswith("<!--"):
            index += 1
            continue
        start = index + 1
        chunk = [stripped]
        index += 1
        while index < len(lines) and lines[index].strip() and not lines[index].strip().startswith("```"):
            if _heading_at(lines, index)[0]:
                break
            chunk.append(lines[index].strip())
            index += 1
        paragraphs.append((start, " ".join(chunk)))
    return paragraphs


def _heading_at(lines: list[str], index: int) -> tuple[bool, str, int]:
    stripped = lines[index].strip()
    if stripped.startswith("#"):
        return True, stripped.lstrip("#").strip(), 1
    if index + 1 < len(lines) and re.match(r"^[=-~^]{3,}\s*$", lines[index + 1].strip()) and stripped:
        return True, stripped, 2
    return False, "", 1


def _is_badge(line: str) -> bool:
    return "[![" in line or "shields.io" in line or "img.shields.io" in line


def _readme_topic(
    repo: Repo,
    check_id: str,
    name: str,
    heading_re: re.Pattern[str],
    command_re: re.Pattern[str],
    ok_summary: str,
    miss_summary: str,
) -> Check:
    found = _readme(repo)
    if found is None:
        return _miss(check_id, name, "docs", "README is missing.")
    rel, lines = found
    heading_line = None
    for index, line in enumerate(lines):
        is_heading, title, _consumed = _heading_at(lines, index)
        if is_heading and heading_re.search(title) and heading_line is None:
            heading_line = index + 1
        if command_re.search(line):
            return make_check(
                check_id,
                name,
                "docs",
                PASS,
                ok_summary,
                [evidence(posix(rel), index + 1, "setup command")],
            )
    if heading_line is not None:
        return make_check(check_id, name, "docs", WARN,
                          "Setup heading found without a recognized setup command.",
                          [evidence(posix(rel), heading_line, "setup heading only")])
    return make_check(
        check_id,
        name,
        "docs",
        FAIL,
        miss_summary,
        [evidence(posix(rel), 1, miss_summary)],
    )


def _dep_files(repo: Repo) -> list[Path]:
    found = []
    for rel in repo.files:
        name = rel.name.lower()
        if name in _DEP_NAMES or (rel.parent.name.lower() == "requirements" and rel.suffix.lower() == ".txt"):
            found.append(rel)
    return found


def _parse_deps(
    rel: Path, text: str, repo: Repo
) -> tuple[list[tuple[bool, str, str, int]], list[tuple[str, int, str]]]:
    name = rel.name.lower()
    if name == "pyproject.toml":
        return _parse_pyproject(rel, text)
    if name == "setup.py":
        return _parse_setup_py(rel, text)
    if name == "setup.cfg":
        return _parse_setup_cfg(rel, text)
    if name == "pipfile":
        return _parse_pipfile(rel, text)
    return _parse_requirements(rel, text, repo, set())


def _parse_requirements(
    rel: Path, text: str, repo: Repo, seen: set[Path]
) -> tuple[list[tuple[bool, str, str, int]], list[tuple[str, int, str]]]:
    specs: list[tuple[bool, str, str, int]] = []
    unclear: list[tuple[str, int, str]] = []
    if rel in seen:
        return specs, unclear
    seen.add(rel)
    for index, raw in enumerate(text.splitlines(), start=1):
        line = _REQ_SPLIT.split(raw, maxsplit=1)[0].strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith(("-r ", "--requirement ")):
            include = line.split(None, 1)[1].strip()
            child = (rel.parent / include).as_posix()
            child_path = Path(child)
            child_text = repo.text(child_path)
            if child_text is None:
                unclear.append((posix(rel), index, "unavailable requirements include"))
                continue
            nested, nested_unclear = _parse_requirements(child_path, child_text, repo, seen)
            specs.extend(nested)
            unclear.extend(nested_unclear)
            continue
        if line.startswith("-") and not line.startswith("-e"):
            continue
        if line.startswith("-e"):
            target = line[2:].strip()
            if target in {".", "./"} or target.startswith("."):
                continue
            specs.append(("@" in target or re.search(r"@v?\d", target) is not None, target, posix(rel), index))
            continue
        if "://" in line or line.startswith("git+"):
            specs.append((bool(re.search(r"@[A-Za-z0-9_.\-/]+", line)), line, posix(rel), index))
            continue
        body = line.split(";", 1)[0].strip()
        if " @ " in body:
            specs.append((True, body, posix(rel), index))
            continue
        match = _REQ_RE.match(body)
        if not match:
            unclear.append((posix(rel), index, "unparsed requirement"))
            continue
        spec_name = match.group("name")
        if spec_name.lower() == "python":
            continue
        specs.append((match.group("spec") is not None, spec_name, posix(rel), index))
    return specs, unclear


def _parse_pyproject(
    rel: Path, text: str
) -> tuple[list[tuple[bool, str, str, int]], list[tuple[str, int, str]]]:
    specs: list[tuple[bool, str, str, int]] = []
    unclear: list[tuple[str, int, str]] = []
    data = None
    if tomllib is not None:
        try:
            data = tomllib.loads(text)
        except Exception:
            data = None
    if not isinstance(data, dict):
        return _pyproject_regex(rel, text)
    project = data.get("project") if isinstance(data.get("project"), dict) else {}
    for dep in project.get("dependencies") or []:
        if isinstance(dep, str):
            _add_req_string(specs, dep, posix(rel), _line_of_string(text, dep))
    optional = project.get("optional-dependencies") or {}
    if isinstance(optional, dict):
        for group in optional.values():
            if isinstance(group, list):
                for dep in group:
                    if isinstance(dep, str):
                        _add_req_string(specs, dep, posix(rel), _line_of_string(text, dep))
    tool = data.get("tool") if isinstance(data.get("tool"), dict) else {}
    poetry = tool.get("poetry") if isinstance(tool, dict) else None
    if isinstance(poetry, dict):
        _poetry_table(specs, poetry.get("dependencies"), text, rel)
        groups = poetry.get("group")
        if isinstance(groups, dict):
            for group in groups.values():
                if isinstance(group, dict):
                    _poetry_table(specs, group.get("dependencies"), text, rel)
    if not specs and re.search(r"(?im)^dependencies\s*=", text):
        unclear.append((posix(rel), 1, "pyproject dependencies were not parsed"))
    return specs, unclear


def _pyproject_regex(
    rel: Path, text: str
) -> tuple[list[tuple[bool, str, str, int]], list[tuple[str, int, str]]]:
    specs: list[tuple[bool, str, str, int]] = []
    for match in re.finditer(r"[\"']([^\"']+)[\"']", text):
        value = match.group(1)
        if re.match(r"^[A-Za-z0-9_.\-]+(\[[^\]]+\])?\s*(==|>=|<=|~=|!=|>|<)", value):
            _add_req_string(specs, value, posix(rel), line_at(text, match.start()))
    unclear = [] if specs else [(posix(rel), 1, "pyproject.toml could not be parsed")]
    return specs, unclear


def _poetry_table(specs: list[tuple[bool, str, str, int]], table: object, text: str, rel: Path) -> None:
    if not isinstance(table, dict):
        return
    for name, spec in table.items():
        if str(name).lower() == "python":
            continue
        pinned, label = _poetry_spec(str(name), spec)
        specs.append((pinned, label, posix(rel), _line_of_string(text, str(name))))


def _poetry_spec(name: str, spec: object) -> tuple[bool, str]:
    if isinstance(spec, str):
        return spec.strip() not in {"", "*"}, name
    if isinstance(spec, dict):
        version = spec.get("version")
        if isinstance(version, str):
            return version.strip() not in {"", "*"}, name
        return True, name
    return False, name


def _add_req_string(specs: list[tuple[bool, str, str, int]], dep: str, path: str, line: int) -> None:
    body = dep.split(";", 1)[0].strip()
    if " @ " in body:
        specs.append((True, body, path, line))
        return
    match = _REQ_RE.match(body)
    if not match:
        return
    if match.group("name").lower() == "python":
        return
    specs.append((match.group("spec") is not None, match.group("name"), path, line))


def _line_of_string(text: str, snippet: str) -> int:
    index = text.find(snippet)
    return line_at(text, index) if index >= 0 else 1


def _parse_setup_py(
    rel: Path, text: str
) -> tuple[list[tuple[bool, str, str, int]], list[tuple[str, int, str]]]:
    specs: list[tuple[bool, str, str, int]] = []
    try:
        tree = ast.parse(text)
    except SyntaxError as exc:
        return [], [(posix(rel), exc.lineno or 1, "setup.py could not be parsed")]
    lists: list[tuple[ast.AST, int]] = []
    assigned: dict[str, ast.AST] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    assigned[target.id] = node.value
        if isinstance(node, ast.Call):
            for keyword in node.keywords:
                if keyword.arg == "install_requires":
                    lists.append((keyword.value, keyword.value.lineno if hasattr(keyword.value, "lineno") else 1))
    for value, line in lists:
        if isinstance(value, ast.Name) and value.id in assigned:
            value = assigned[value.id]
            line = getattr(value, "lineno", line)
        specs.extend(_strings_from_list(value, posix(rel), line))
    unclear = [] if specs or not re.search(r"install_requires", text) else [
        (posix(rel), 1, "install_requires was not a static list")
    ]
    return specs, unclear


def _strings_from_list(value: ast.AST, path: str, line: int) -> list[tuple[bool, str, str, int]]:
    specs: list[tuple[bool, str, str, int]] = []
    if not isinstance(value, (ast.List, ast.Tuple)):
        return specs
    for elt in value.elts:
        if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
            _add_req_string(specs, elt.value, path, getattr(elt, "lineno", line))
    return specs


def _parse_setup_cfg(
    rel: Path, text: str
) -> tuple[list[tuple[bool, str, str, int]], list[tuple[str, int, str]]]:
    specs: list[tuple[bool, str, str, int]] = []
    capture = False
    for index, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if re.match(r"(?i)^install_requires\s*=", stripped):
            capture = True
            rest = stripped.split("=", 1)[1].strip()
            if rest:
                _add_req_string(specs, rest, posix(rel), index)
            continue
        if capture:
            if not line.startswith((" ", "\t")) or not stripped or stripped.startswith("["):
                capture = False
                continue
            _add_req_string(specs, stripped, posix(rel), index)
    return specs, []


def _parse_pipfile(
    rel: Path, text: str
) -> tuple[list[tuple[bool, str, str, int]], list[tuple[str, int, str]]]:
    specs: list[tuple[bool, str, str, int]] = []
    section = ""
    for index, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if stripped.startswith("["):
            section = stripped.strip("[]").lower()
            continue
        if section not in {"packages", "dev-packages"} or "=" not in stripped or stripped.startswith("#"):
            continue
        name, _, raw = stripped.partition("=")
        name = name.strip().strip("\"'")
        if name.lower() == "python":
            continue
        raw = raw.strip().strip("\"'")
        pinned = raw not in {"", "*"}
        specs.append((pinned, name, posix(rel), index))
    return specs, []


def _links_in(repo: Repo, path: str, text: str) -> list[tuple[str, int, str, str | None]]:
    seen: set[tuple[int, str]] = set()
    found: list[tuple[str, int, str, str | None]] = []

    def add(index: int, url: str) -> None:
        url = url.strip().rstrip(".,;")
        if not url or url.startswith("#"):
            return
        line = line_at(text, index)
        key = (line, url)
        if key in seen:
            return
        seen.add(key)
        found.append((path, line, url, _link_issue(repo, path, url)))

    for match in _MD_LINK.finditer(text):
        add(match.start(2), match.group(2).strip())
    for match in _AUTO_LINK.finditer(text):
        add(match.start(1), match.group(1))
    for match in _BARE_LINK.finditer(text):
        add(match.start(), match.group(0))
    return found


def _link_issue(repo: Repo, doc_path: str, url: str) -> str | None:
    # Markdown allows [text](<path with spaces>) and [text](path "title").
    raw = url.strip()
    if raw.startswith("<") and ">" in raw:
        raw = raw[1 : raw.index(">")]
    elif " " in raw or "\t" in raw:
        raw = raw.split()[0]
    lowered = raw.lower()
    if lowered.startswith(("mailto:", "tel:")):
        return None
    if "todo" in lowered or "changeme" in lowered or "your-url" in lowered:
        return "placeholder link"
    if lowered.startswith(("http://", "https://")):
        host = lowered.split("://", 1)[1].split("/", 1)[0].split("?", 1)[0].split("#", 1)[0]
        host = host.split("@")[-1].split(":")[0]
        if _PLACE_URL.search(host) or host in {"", "example"}:
            return "placeholder link"
        return None
    if lowered.startswith(("javascript:", "data:")):
        return "unsupported link"
    # Relative documentation link: resolve against the linking file's
    # directory (a leading / means the repo root, GitHub-style) and check
    # existence on disk. Nothing is fetched over the network.
    target = unquote(raw.split("#", 1)[0].split("?", 1)[0].strip())
    if not target:
        return None
    if target.startswith("/"):
        candidate = repo.root / target.lstrip("/")
    else:
        candidate = repo.root / Path(doc_path).parent / target
    candidate = Path(os.path.normpath(candidate))
    try:
        candidate.relative_to(repo.root)
    except ValueError:
        return "relative link escapes the repository"
    if candidate.exists():
        return None
    shown = candidate.relative_to(repo.root).as_posix()
    return f"broken relative link (missing {shown})"


def _redact_url(url: str) -> str:
    # Even innocuous query keys or link titles can carry sensitive values.
    if url.lstrip("<").lower().startswith(("http://", "https://", "mailto:", "tel:")):
        return "external link omitted"
    return re.split(r"[?#\s]", url, maxsplit=1)[0]


def _protocol_hits(path: str, text: str) -> list[tuple[str, int, str]]:
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []
    hits: list[tuple[str, int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            for base in node.bases:
                if _call_name(base) == "Synapse" or (
                    isinstance(base, ast.Name) and base.id == "Synapse"
                ) or (isinstance(base, ast.Attribute) and base.attr == "Synapse"):
                    hits.append((path, node.lineno, f"class {node.name} subclasses Synapse"))
            if "btauth" in node.name.lower():
                hits.append((path, node.lineno, f"class {node.name}"))
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if "btauth" in node.name.lower():
                hits.append((path, node.lineno, f"function {node.name}"))
            for deco in node.decorator_list:
                attr = deco.func if isinstance(deco, ast.Call) else deco
                name = attr.attr if isinstance(attr, ast.Attribute) else getattr(attr, "id", "")
                if name in _HTTP_ATTR:
                    hits.append((path, node.lineno, f"HTTP route {name}"))
        if isinstance(node, ast.Import) and any(
            "btauth" in alias.name.split(".") for alias in node.names
        ):
            hits.append((path, node.lineno, "imports btauth"))
        if isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name == "Synapse":
                    hits.append((path, node.lineno, "imports Synapse"))
                if "btauth" in alias.name.lower() or "btauth" in (node.module or "").lower():
                    hits.append((path, node.lineno, "imports btauth"))
        if isinstance(node, ast.Name) and "btauth" in node.id.lower():
            hits.append((path, node.lineno, "btauth reference"))
        if isinstance(node, ast.Attribute) and "btauth" in node.attr.lower():
            hits.append((path, node.lineno, "btauth reference"))
    hits.extend(_signed_request_hits(path, tree))
    # New-stack communication definition: a protocol module carrying
    # wire-format definitions (dataclass message types, parse_*/format_*
    # codecs, serialize/deserialize, encode/decode) counts even without
    # Synapse/btauth/HTTP. Scoped to protocol-named modules so an unrelated
    # dataclass elsewhere cannot pass this check.
    stem = Path(path).stem.lower()
    if (stem == "protocol" or stem.startswith("protocol_") or stem.endswith("_protocol")
            or Path(path).parent.name.lower() == "protocol"):
        wire: list[tuple[str, int, str]] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                for deco in node.decorator_list:
                    name = _call_name(deco)
                    if name == "dataclass" or (
                        isinstance(deco, ast.Attribute) and deco.attr == "dataclass"
                    ):
                        wire.append((path, node.lineno, f"wire-format @dataclass class {node.name}"))
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if _stub_function(node):
                    continue
                lowered = node.name.lower()
                if lowered.startswith(("parse_", "format_", "serialize", "deserialize", "encode_", "decode_")) or lowered in {
                    "parse", "format", "serialize", "deserialize", "encode", "decode",
                }:
                    wire.append((path, node.lineno, f"wire-format function {node.name}"))
        hits.extend(sorted(wire, key=lambda item: item[1]))
    return hits


def _signed_request_hits(path: str, tree: ast.Module) -> list[tuple[str, int, str]]:
    """Bittensor 11 identity layer: hotkey-signed HTTP requests.

    Counts ``bittensor.http_auth`` (btauth/1) imports and ``sign``/``verify``
    calls on it, and hand-rolled clients that build request headers naming
    both a signature and the signing hotkey in the same function that calls
    ``.sign(...)``. Header names, comments or a signing call alone do not count.
    """
    hits: list[tuple[str, int, str]] = []
    modules = {"http_auth"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "bittensor.http_auth":
                    modules.add(alias.asname or "http_auth")
                    hits.append((path, node.lineno,
                                 "btauth/1 signed request (imports bittensor.http_auth)"))
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            for alias in node.names:
                if module.split(".")[0] == "bittensor" and alias.name == "http_auth":
                    modules.add(alias.asname or alias.name)
                    hits.append((path, node.lineno,
                                 "btauth/1 signed request (imports bittensor.http_auth)"))
                elif module == "bittensor.http_auth" and alias.name in {"sign", "verify"}:
                    hits.append((path, node.lineno,
                                 f"btauth/1 signed request (imports http_auth.{alias.name})"))
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        if node.func.attr not in {"sign", "verify"}:
            continue
        owner = node.func.value
        owner_name = (owner.attr if isinstance(owner, ast.Attribute)
                      else owner.id if isinstance(owner, ast.Name) else "")
        if owner_name in modules:
            hits.append((path, node.lineno,
                         f"btauth/1 signed request (http_auth.{node.func.attr})"))
    for func in ast.walk(tree):
        if not isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)) or _stub_function(func):
            continue
        signs = any(
            isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute)
            and sub.func.attr == "sign"
            for sub in ast.walk(func)
        )
        if not signs:
            continue
        for sub in ast.walk(func):
            if not isinstance(sub, ast.Dict):
                continue
            keys = [k.value.lower() for k in sub.keys
                    if isinstance(k, ast.Constant) and isinstance(k.value, str)]
            if (any("signature" in k for k in keys)
                    and any("hotkey" in k or "signed-by" in k or "signed_by" in k for k in keys)):
                hits.append((path, sub.lineno,
                             f"hotkey-signed request headers in {func.name}"))
                break
    return hits


def _looks_like_schema(rel: Path) -> bool:
    name = rel.name.lower()
    if name in {"openapi.yaml", "openapi.yml", "openapi.json", "swagger.yaml", "swagger.json", "schema.json"}:
        return True
    stem = rel.stem.lower()
    if rel.suffix.lower() in {".yaml", ".yml", ".json"} and (
        "openapi" in stem or "swagger" in stem or "schema" in stem or "btauth" in name
    ):
        return True
    return False


def _docs_mention(repo: Repo, pattern: re.Pattern[str]):
    for rel in _doc_files(repo):
        text = repo.text(rel)
        if text is None:
            continue
        match = pattern.search(text)
        if match:
            return evidence(posix(rel), line_at(text, match.start()), "documentation mention")
    return None


def _doc_files(repo: Repo) -> list[Path]:
    found = []
    for rel in repo.files:
        if rel.suffix.lower() in {".md", ".rst", ".txt"} or rel.name.upper() in {"README", "LICENSE"}:
            found.append(rel)
    return found


def _is_test_path(rel: Path) -> bool:
    parts = {part.lower() for part in rel.parts[:-1]}
    if parts & {"tests", "test", "testing"}:
        return True
    name = rel.name.lower()
    return name.startswith("test_") or name.endswith("_test.py")


def _empty_body(body: list[ast.stmt]) -> bool:
    stmts = []
    for node in body:
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
            continue
        stmts.append(node)
    if not stmts:
        return True
    if len(stmts) == 1 and isinstance(stmts[0], ast.Pass):
        return True
    if len(stmts) == 1 and isinstance(stmts[0], ast.Expr) and isinstance(stmts[0].value, ast.Call):
        name = _call_name(stmts[0].value.func)
        if name in {"skip", "xfail"}:
            return True
    return False


_VALIDATION_CALL = re.compile(
    r"(?i)^(assert\w*|expect\w*|validate\w*|verify\w*|check_\w+|raises|fail)$"
)


def _test_has_assertion(body: list[ast.stmt]) -> bool:
    """A test counts only with assertion/validation evidence.

    ``assert`` statements, ``assert*``/``expect*``/``validate*``/``verify*``
    calls, and expected-exception contexts (``pytest.raises``,
    ``assertRaises``) count; a body that only prints or passes does not.
    """
    if _empty_body(body):
        return False
    for stmt in body:
        for node in ast.walk(stmt):
            if isinstance(node, ast.Assert) and not isinstance(node.test, ast.Constant):
                return True
            if isinstance(node, ast.Call) and _VALIDATION_CALL.match(
                _call_name(node.func)
            ):
                return True
    return False


_CI_EXEC_KEY = re.compile(r"^\s*(?:-\s*)?(run|script|command|commands)\s*:\s*(.*)$")
_CI_SH = re.compile(r"""^\s*(?:-\s*)?(?:sh|bat|powershell)\s+['"](.+)['"]\s*$""")


def _runs_tests(command: str) -> bool:
    """Recognize runner positions without executing or expanding the command."""
    lexer = shlex.shlex(command, posix=True, punctuation_chars=";&|")
    lexer.whitespace_split = True
    segment: list[str] = []
    try:
        for word in lexer:
            if word in {"&&", "||", "|", ";", "&"}:
                if _TEST_CMD.match(" ".join(segment)):
                    return True
                segment.clear()
            else:
                segment.append(word)
    except ValueError:
        return False
    return bool(_TEST_CMD.match(" ".join(segment)))


def _strip_yaml_comment(line: str) -> str:
    if line.lstrip().startswith("#"):
        return ""
    # Inline comment: a # preceded by whitespace (quoted # in commands is
    # rare; losing the tail can only weaken, never fabricate, evidence).
    return re.split(r"\s+#", line, maxsplit=1)[0]


def _ci_commands(text: str, rel: Path) -> list[tuple[str, int]]:
    """Executed command strings from a CI file, with 1-based lines.

    Only ``run:``/``script:``/``command:`` values (inline or block scalar),
    list items under ``script:``, tox ``commands =`` lines, and Jenkins
    ``sh '...'`` count. Comments and step ``name:`` values never count, so
    ``# TODO: pytest`` and ``# TODO: tests`` give the same result.
    """
    lines = text.splitlines()
    commands: list[tuple[str, int]] = []
    index = 0
    while index < len(lines):
        raw = _strip_yaml_comment(lines[index])
        line_no = index + 1
        index += 1
        if not raw.strip():
            continue
        sh = _CI_SH.match(raw)
        if sh:
            commands.append((sh.group(1), line_no))
            continue
        if rel.name.lower() == "tox.ini":
            tox = re.match(r"^\s*commands\s*=\s*(.*)$", raw)
            if tox:
                commands.append((tox.group(1), line_no))
                indent = len(raw) - len(raw.lstrip())
                while index < len(lines):
                    nxt = _strip_yaml_comment(lines[index])
                    if nxt.strip() and (len(nxt) - len(nxt.lstrip())) <= indent:
                        break
                    if nxt.strip():
                        commands.append((nxt.strip(), index + 1))
                    index += 1
                continue
        match = _CI_EXEC_KEY.match(raw)
        if not match:
            continue
        indent = len(raw) - len(raw.lstrip())
        value = match.group(2).strip()
        if value and value not in {"|", ">", "|-", ">-", "|+", ">+"}:
            commands.append((value.strip("'\""), line_no))
            continue
        # Block scalar or list under the key: following more-indented lines.
        while index < len(lines):
            nxt = _strip_yaml_comment(lines[index])
            if nxt.strip():
                nxt_indent = len(nxt) - len(nxt.lstrip())
                if nxt_indent <= indent:
                    break
                item = nxt.strip()
                if item.startswith("- "):
                    item = item[2:].strip()
                # Nested mapping keys (name:/working-directory:) are not
                # commands; a bare `command:` inside a CircleCI run block
                # is handled when its own line is reached, so only collect
                # lines that are not mapping entries.
                if not re.match(r"^[\w-]+:\s", item):
                    commands.append((item.strip("'\""), index + 1))
            index += 1
    return commands


def _bases_testcase(node: ast.ClassDef) -> bool:
    for base in node.bases:
        name = _call_name(base)
        if name == "TestCase":
            return True
    return False


def _call_name(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Call):
        return _call_name(node.func)
    return ""


def _is_ci_path(rel: Path) -> bool:
    posix_path = rel.as_posix().lower()
    name = rel.name.lower()
    if posix_path.startswith(".github/workflows/") and rel.suffix.lower() in {".yml", ".yaml"}:
        return True
    if name in {".gitlab-ci.yml", "azure-pipelines.yml", ".travis.yml", "jenkinsfile", "tox.ini"}:
        return True
    if posix_path == ".circleci/config.yml":
        return True
    return False


def _section_body(text: str, heading_re: re.Pattern[str]) -> tuple[int, str] | None:
    lines = text.splitlines()
    for index, line in enumerate(lines):
        is_heading, title, consumed = _heading_at(lines, index)
        if not is_heading or not heading_re.search(title):
            continue
        level = _heading_level(lines, index)
        body: list[str] = []
        cursor = index + consumed
        while cursor < len(lines):
            next_heading, _title, _used = _heading_at(lines, cursor)
            if next_heading and _heading_level(lines, cursor) <= level:
                break
            body.append(lines[cursor])
            cursor += 1
        return index + 1, "\n".join(body)
    return None


def _heading_level(lines: list[str], index: int) -> int:
    stripped = lines[index].strip()
    if stripped.startswith("#"):
        return len(stripped) - len(stripped.lstrip("#"))
    return 1


def _netuid_file(rel: Path) -> bool:
    if rel.suffix.lower() in {
        ".md",
        ".rst",
        ".txt",
        ".yml",
        ".yaml",
        ".toml",
        ".cfg",
        ".ini",
        ".py",
        ".sh",
        ".json",
        ".service",
        ".example",
        ".sample",
        ".env",
    }:
        return True
    name = rel.name.lower()
    return name.startswith(".env") or name in {"dockerfile", "procfile", "netuid"}


def _git_activity(root: Path) -> tuple[str, str, str] | None:
    git_dir = root / ".git"
    if not git_dir.exists():
        return None
    timestamp = _git_output(root, ["git", "-C", str(root), "log", "-1", "--format=%ct"])
    if timestamp is None or not timestamp.strip().isdigit():
        return None
    age_days = (time.time() - int(timestamp.strip())) / 86400
    status = PASS if age_days <= _ACTIVITY_DAYS else WARN
    if (git_dir / "shallow").exists():
        # A shallow clone's commit count says nothing about activity;
        # do not present "1 commit" as a maintenance signal.
        summary = (
            f"Git HEAD is {age_days:.0f} days old (shallow clone; commit "
            "count is not meaningful). Unscored local hint; no network lookup."
        )
        return status, summary, f"git HEAD age {age_days:.0f} days (shallow clone)"
    count = _git_output(root, ["git", "-C", str(root), "rev-list", "--count", "HEAD"]) or "0"
    summary = (
        f"Git HEAD is {age_days:.0f} days old ({count.strip()} commit(s)). "
        "Unscored local hint; no network lookup."
    )
    return status, summary, f"git HEAD age {age_days:.0f} days"


def _git_output(root: Path, command: list[str]) -> str | None:
    env = os.environ.copy()
    env["GIT_TERMINAL_PROMPT"] = "0"
    try:
        result = subprocess.run(
            command,
            cwd=root,
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
            stdin=subprocess.DEVNULL,
            env=env,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    return result.stdout


# Imported constants re-exported for tests that want the status names.
_STATUS = (PASS, WARN, FAIL)
