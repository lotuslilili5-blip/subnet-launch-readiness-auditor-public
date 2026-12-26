"""The twenty launch-readiness checks."""

from __future__ import annotations

import re
import time
from pathlib import Path

from auditor import gitread
from auditor.dependencies import check_deps_versioned
from auditor.documents import read, readme
from auditor.entrypoint import evaluate_entry
from auditor.files import Repo, posix
from auditor.gaming import check_anti_gaming
from auditor.gitignore import check_gitignore_wallet
from auditor.links import check_links
from auditor.mechanism import check_mechanism_docs
from auditor.missing import missing_imports
from auditor.model import PASS, WARN, FAIL, Check, evidence, make_check, miss
from auditor.netuid import check_deployment_netuid
from auditor.protocol import check_protocol
from auditor.readme import check_readme_description, check_readme_role, check_readme_setup
from auditor.rewards import check_reward_logic
from auditor.secrets import kind_label, scan_secrets
from auditor.testsuite import check_ci, check_tests, is_test_path
from auditor.weights import check_set_weights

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

# LICENSE, License.txt, LICENSE-MIT, COPYING.md, …
_LICENSE_FILE = re.compile(r"(?i)(?:(?:un)?licen[cs]e|copying)(?:[-_.](?!py$)[\w.+-]+?)?(?<!\.py)")
_LICENSE_BODY = re.compile(
    r"(?i)\b(mit|apache|gpl|bsd|isc|mpl|mozilla|unlicense|lgpl|agpl|cc0|copyright|"
    r"permission is hereby granted)\b"
)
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
        lambda r: check_readme_role(r, "miner"),
        lambda r: check_readme_role(r, "validator"),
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


def check_license(repo: Repo) -> Check:
    def say(status: str, summary: str, path: str, line: int, message: str) -> Check:
        return make_check("license", "LICENSE", "docs", status, summary, [evidence(path, line, message)])

    poor: Check | None = None
    for rel in repo.files:
        if len(rel.parts) > 1 or not _LICENSE_FILE.fullmatch(rel.name):
            continue
        text = (repo.text(rel) or "").strip()
        if len(text) >= 40 and _LICENSE_BODY.search(text):
            return say(PASS, "LICENSE file is present.", posix(rel), 1, "license file")
        if not text:
            poor = poor or say(WARN, "LICENSE file is empty.", posix(rel), 1, "empty license file")
        else:
            poor = poor or say(WARN, "LICENSE file does not look like a recognized license.",
                               posix(rel), 1, "short or unrecognized license")
    if poor:
        return poor
    if named := _named_license(repo):
        return say(WARN, "A license is named, but there is no license file with its text.",
                   *named, "names a license")
    return miss("license", "LICENSE", "docs", "LICENSE file is missing.")


def _named_license(repo: Repo) -> tuple[str, int] | None:
    """Where the package data or the README of a repository without a license file names one."""
    for name in ("pyproject.toml", "Cargo.toml", "package.json", "setup.cfg", "setup.py"):
        for number, line in enumerate((repo.text(Path(name)) or "").splitlines(), start=1):
            stated = re.match(r"""\s*["']?license(?:-expression)?["']?\s*[=:](.*)""", line)
            if stated and _LICENSE_BODY.search(stated[1]):
                return name, number
    rel = readme(repo)
    document = read(repo, rel) if rel else None
    for line in document.lines if document else ():
        under = line.headings and re.search(r"(?i)\blicen[cs]e\b", line.headings[-1])
        said = re.search(r"(?i)\blicen[cs]ed under\b", line.text)
        if line.kind == "prose" and (under or said) and _LICENSE_BODY.search(line.text):
            return posix(document.rel), line.number
    return None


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


DEVELOPMENT = "development"  # where a key everybody knows stands in code that runs


def check_no_hardcoded_keys(repo: Repo) -> Check:
    search = scan_secrets(repo)
    message = f"{search.scanned} text files scanned, {len(search.unread)} skipped in inventory"
    if search.unread:
        message += f" (first: {search.unread[0]})"
    if search.binary:
        message += f"; {search.binary} binary file{'s' if search.binary > 1 else ''} not searched"
    blocking = []
    review = []
    published = 0
    for item in search.findings:
        where = _non_runtime_key_location(repo, item.path, item.line)
        if item.kind == "key-file":
            where = where or "a binary file"
        if where and item.published:
            published += 1  # //Alice in a test is how such a test is written
        elif item.published:
            review.append((item, DEVELOPMENT))
        else:
            (review if where else blocking).append((item, where))
    if published:
        message += f"; {published} published test key{'s' if published > 1 else ''} in test code or documentation"
    coverage = evidence(".", 0, message)
    if not blocking and not review:
        complete = search.scanned > 0 and not search.unread
        return make_check(
            "no_hardcoded_keys",
            "No hardcoded keys",
            "security",
            PASS if complete else WARN,
            "No matches in scanned text." if complete else
            "No matches in scanned text. Coverage is incomplete or empty.",
            [coverage],
        )
    items = [
        evidence(item.path, item.line, f"hardcoded {kind_label(item.kind)} detected (redacted)")
        for item, _where in blocking
    ] + [
        evidence(item.path, item.line,
                 "public development key in code that runs (redacted): anyone can sign with it"
                 if where == DEVELOPMENT else
                 f"possible {kind_label(item.kind)} in {where} (redacted; review manually)"
                 if item.kind != "key-file" else
                 f"possible {kind_label(item.kind)}, binary and not read (review manually)")
        for item, where in review
    ]
    items = items[:20]
    known = sum(where == DEVELOPMENT for _item, where in review)
    paths = "test, fixture or documentation paths"
    if any(where == "a binary file" for _item, where in review):
        paths = f"binary files or in {paths}"
    if known:
        review = [(item, where) for item, where in review if where != DEVELOPMENT]
    advice = (
        f"{known} public development key(s) in code that runs: no secret leaks, but anyone can sign with such a "
        "key, so read the live one from a wallet or a setting."
    ) if known else ""
    if not blocking and not review:
        return make_check(
            "no_hardcoded_keys", "No hardcoded keys", "security", WARN, f"{advice} Not a hard fail.", [*items, coverage],
        )
    if not blocking:
        return make_check(
            "no_hardcoded_keys",
            "No hardcoded keys",
            "security",
            WARN,
            f"Possible key material in {len(review)} place(s), all in {paths}. "
            f"Values are redacted; review manually. Not a hard fail.{' ' if advice else ''}{advice}",
            [*items, coverage],
        )
    extra = f"; {len(review)} more in {paths} (review manually)" if review else ""
    return make_check(
        "no_hardcoded_keys",
        "No hardcoded keys",
        "security",
        FAIL,
        f"Hardcoded key material detected in {len(blocking)} place(s) outside test, "
        f"fixture and documentation paths{extra}. Values are redacted.{' ' if advice else ''}{advice}",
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
    if is_test_path(rel):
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
    if result.ok and (missing := missing_imports(repo, Path(result.evidence[0].path))):
        names = ", ".join(sorted({one.module for one in missing})[:3])
        summary = (
            f"{result.summary} But it needs {names}, which this repository does not hold and its requirements "
            "do not name: a clone alone cannot start it."
        )
        shown = [evidence(posix(one.path), one.line, f"imports the missing {one.module}") for one in missing[:5]]
        return make_check(check_id, title, "structure", WARN, summary, [*result.evidence, *shown])
    return make_check(
        check_id,
        title,
        "structure",
        status,
        result.summary,
        list(result.evidence),
        hard_fail=status == FAIL,
    )


def _git_activity(root: Path) -> tuple[str, str, str] | None:
    git_dir = root / ".git"
    if not git_dir.exists():
        return None
    timestamp = gitread.head_time(root)
    if timestamp is None:
        return None
    age_days = (time.time() - timestamp) / 86400
    status = PASS if age_days <= _ACTIVITY_DAYS else WARN
    if (git_dir / "shallow").exists():
        # A shallow clone's commit count says nothing about activity;
        # do not present "1 commit" as a maintenance signal.
        summary = (
            f"Git HEAD is {age_days:.0f} days old (shallow clone; commit "
            "count is not meaningful). Unscored local hint; no network lookup."
        )
        return status, summary, f"git HEAD age {age_days:.0f} days (shallow clone)"
    count = gitread.commit_count(root) or 0
    summary = (
        f"Git HEAD is {age_days:.0f} days old ({count} commit(s)). "
        "Unscored local hint; no network lookup."
    )
    return status, summary, f"git HEAD age {age_days:.0f} days"


# Imported constants re-exported for tests that want the status names.
_STATUS = (PASS, WARN, FAIL)
