"""A report as SARIF 2.1.0, the format that code scanning on GitHub and many editors read.

Each finding of a migration scan, and each scored check of an audit that did not pass, is a
result at its place in the repository. Like the other reports it holds no key-shaped text.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import quote

from auditor import __version__
from auditor.invocation import INSTALLED
from auditor.model import CATEGORIES, FAIL, PASS, Evidence, Report

if TYPE_CHECKING:
    from auditor.migrate.scan import ScanResult

SCHEMA = "https://docs.oasis-open.org/sarif/sarif/v2.1.0/errata01/os/schemas/sarif-schema-2.1.0.json"
SOURCE = "https://github.com/lotuslilili5-blip/subnet-launch-readiness-auditor-public"
GUIDE = "https://www.bittensor.com/docs/migration"
WHOLE = "README.md"  # a result needs a file: what is about the repository as a whole stands here


def scan_to_sarif(result: ScanResult, folder: str = "") -> str:
    """``folder`` is where the scanned directory lies in its repository (see ``in_repository``)."""
    from auditor.migrate.adapted import ADAPTER
    from auditor.migrate.rules import RULES

    known = [_rule(rule.id, rule.title, rule.suggestion, GUIDE) for rule in RULES.values()]
    broken = f"{ADAPTER}.py does not work where it is"
    known.append(
        _rule("ADAPTER", broken, f"`{INSTALLED} migrate verify` names what is wrong with it.", GUIDE)
    )
    results = [
        _result(
            finding.rule,
            "warning" if finding.tier == "U" else "error",
            f"{finding.message} To do: {finding.suggestion}",
            _place(folder, finding.path, finding.line, finding.end_line),
        )
        for finding in result.findings
    ]
    if result.adapter is not None:
        results += [
            _result("ADAPTER", "error", one.message, _at(folder, one)) for one in result.adapter.problems
        ]
    return _file("migrate-scan", folder, known, results, [(one, folder) for one in result.unparseable])


def audit_to_sarif(report: Report, folder: str = "") -> str:
    """``folder`` is where the audited directory lies in its repository (see ``in_repository``)."""
    titles = {name: title for name, title, _points, _scored in CATEGORIES}
    short = [check for check in report.checks if check.scored and check.status != PASS]
    known = [
        _rule(
            check.id,
            check.name,
            f"A launch readiness check of the category {titles[check.category]}.",
            SOURCE,
        )
        for check in short
    ]
    results = []
    for check in short:
        level = "error" if check.status == FAIL else "warning"
        for one in check.evidence or (Evidence(".", 0, ""),):
            detail = "" if one.message in check.summary else f" {one.message}."
            results.append(_result(check.id, level, check.summary + detail, _at(folder, one)))
    return _file("audit", folder, known, results)


def in_repository(directory: Path) -> str:
    """The path of a directory from the root of the git checkout that it lies in, "" for the root itself."""
    directory = directory.resolve()
    for root in (directory, *directory.parents):
        if (root / ".git").exists():
            path = directory.relative_to(root).as_posix()
            return "" if path == "." else path
    return ""


def _file(
    kind: str,
    folder: str,
    known: list[dict],
    results: list[dict],
    unread: Iterable[tuple[Evidence, str]] = (),
) -> str:
    used = {result["ruleId"] for result in results}
    rules = [rule for rule in known if rule["id"] in used]
    index = {rule["id"]: position for position, rule in enumerate(rules)}
    for result in results:
        result["ruleIndex"] = index[result["ruleId"]]
    driver = {"name": INSTALLED, "version": __version__, "informationUri": SOURCE, "rules": rules}
    invocation: dict = {"executionSuccessful": True}
    invocation["toolExecutionNotifications"] = [
        {"level": "warning", "message": {"text": one.message}, "locations": [_at(where, one)]}
        for one, where in unread
    ]
    run = {
        "tool": {"driver": driver},
        # GitHub replaces an analysis by the next one of the same name
        "automationDetails": {"id": "/".join(filter(None, [INSTALLED, kind, quote(folder)])) + "/"},
        "invocations": [invocation],
        "results": results,
    }
    data = {"$schema": SCHEMA, "version": "2.1.0", "runs": [run]}
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def _rule(name: str, title: str, text: str, uri: str) -> dict:
    return {
        "id": name,
        "shortDescription": {"text": title},
        "fullDescription": {"text": text},
        "help": {"text": text},
        "helpUri": uri,
    }


def _result(rule: str, level: str, text: str, location: dict) -> dict:
    return {"ruleId": rule, "level": level, "message": {"text": text}, "locations": [location]}


def _at(folder: str, evidence: Evidence) -> dict:
    return _place(folder, evidence.path, evidence.line)


def _place(folder: str, path: str, line: int, end: int = 0) -> dict:
    whole = path in ("", ".")
    region = {"startLine": max(line, 1)}
    if end >= region["startLine"]:
        region["endLine"] = end
    uri = "/".join(filter(None, [folder, WHOLE if whole else path]))
    return {"physicalLocation": {"artifactLocation": {"uri": quote(uri)}, "region": region}}
