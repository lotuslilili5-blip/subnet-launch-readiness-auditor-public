"""GitHub Action entry point (see action.yml): run the auditor on the workspace and report.

action.yml hands the inputs over as ``INPUT_*`` environment variables and never
writes them into the shell script, so no input can change the command that runs.
The report lands in the step summary and a file; ``migrate-scan`` also annotates
the findings in the pull request diff.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Mapping

COMMANDS = ("audit", "migrate-scan", "migrate-tasks", "update")
SUMMARY_LIMIT = 1_000_000  # bytes; GitHub accepts 1 MiB of summary per step
MAX_ANNOTATIONS = 10  # GitHub shows 10 warning annotations per step
PACKAGE_PARENT = Path(__file__).resolve().parents[1]
_TITLES = {
    "audit": "Subnet launch readiness",
    "migrate-scan": "Bittensor 11 migration scan",
    "migrate-tasks": "Bittensor 11 migration tasks",
    "update": "What this update changes",
}
_TOOL_EXITS = {"audit": (0, 1, 2), "migrate-scan": (0, 1), "migrate-tasks": (0, 1),
               "update": (0, 1, 2)}


class InputError(Exception):
    """An action input that cannot be used."""


def escape_data(text: str) -> str:
    """Escape text for the message part of a workflow command."""
    return text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def escape_property(text: str) -> str:
    """Escape text for a property value (``file=``, ``title=``) of a workflow command."""
    return escape_data(text).replace(":", "%3A").replace(",", "%2C")


def append_summary(path: Path, title: str, text: str, limit: int = SUMMARY_LIMIT) -> None:
    """Append ``## title`` and ``text`` to the step summary, cutting the text at ``limit`` bytes."""
    data = text.encode("utf-8")
    if len(data) > limit:
        text = data[:limit].decode("utf-8", "ignore").rstrip() + "\n\n*(truncated: see the report file)*"
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(f"## {title}\n\n{text.rstrip()}\n\n")


def _input(env: Mapping[str, str], name: str, default: str) -> str:
    value = env.get(f"INPUT_{name.upper()}", "").strip() or default
    if any(char in value for char in "\r\n\0"):
        raise InputError(f"input {name} must be one line")
    return value


def _threshold(text: str) -> float:
    try:
        value = float(text)
    except ValueError:
        raise InputError(f"threshold must be a number from 0 to 100, not {text!r}") from None
    if not 0 <= value <= 100:  # also refuses nan
        raise InputError(f"threshold must be a number from 0 to 100, not {text!r}")
    return value


def _set_output(path: str | None, name: str, value: str) -> None:
    if path:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(f"{name}={value}\n")


def _tool(args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-m", "auditor", *args], cwd=PACKAGE_PARENT,
                          capture_output=True, text=True)


def _last_line(text: str) -> str:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return lines[-1] if lines else ""


def _annotate(target: Path, workspace: Path) -> None:
    """Print a warning annotation for each of the first MAX_ANNOTATIONS findings."""
    result = _tool(["migrate", "scan", str(target), "--json"])
    try:
        findings = json.loads(result.stdout)["findings"]
    except (ValueError, KeyError, TypeError):
        print("::notice::slra: the findings could not be read for annotations; see the report")
        return
    for finding in findings[:MAX_ANNOTATIONS]:
        properties = []
        file = os.path.relpath(target / str(finding.get("path", "")), workspace).replace(os.sep, "/")
        if not file.startswith("../"):
            properties.append(f"file={escape_property(file)}")
        line, end = finding.get("line"), finding.get("end_line")
        if isinstance(line, int) and line > 0:
            properties.append(f"line={line}")
            if isinstance(end, int) and end > line:
                properties.append(f"endLine={end}")
        properties.append(f"title={escape_property(str(finding.get('rule') or 'migrate'))}")
        print(f"::warning {','.join(properties)}::{escape_data(str(finding.get('message', '')))}")
    if len(findings) > MAX_ANNOTATIONS:
        print(f"::notice::slra: {len(findings) - MAX_ANNOTATIONS} more findings are in the report "
              "but not annotated")


def _run(env: Mapping[str, str]) -> int:
    command = _input(env, "command", "audit")
    if command not in COMMANDS:
        raise InputError(f"command must be one of {', '.join(COMMANDS)}, not {command!r}")
    fail = _input(env, "fail", "true").lower()
    if fail not in ("true", "false"):
        raise InputError(f"fail must be true or false, not {fail!r}")
    threshold = _threshold(_input(env, "threshold", "80")) if command == "audit" else None
    path = _input(env, "path", ".")
    netuid, network = _input(env, "netuid", ""), _input(env, "network", "finney")
    if netuid and not (netuid.isascii() and netuid.isdecimal()):
        raise InputError(f"netuid must be a subnet's number, not {netuid!r}")
    if netuid and command != "audit":
        raise InputError("netuid belongs to the command audit")
    old = _input(env, "from", "")
    if (command == "update") != bool(old) or old.startswith("-"):
        raise InputError("the command update needs from, the version to compare with; the others do not take it")
    report_input = _input(env, "report", "")

    workspace = Path(os.path.abspath(env.get("GITHUB_WORKSPACE") or os.getcwd()))
    target = Path(os.path.abspath(workspace / path))
    if report_input:
        report = Path(os.path.abspath(workspace / report_input))
    else:
        runner_temp = Path(env.get("RUNNER_TEMP") or tempfile.gettempdir())
        report = Path(tempfile.mkdtemp(prefix="slra-", dir=runner_temp)) / "slra-report.md"
    report.parent.mkdir(parents=True, exist_ok=True)
    sarif = f"{report}.sarif"

    if command == "audit":
        args = [str(target), "--threshold", f"{threshold:g}", "--output", str(report), "--sarif", sarif]
        if netuid:
            args += ["--netuid", netuid, f"--network={network}"]
    elif command == "migrate-scan":
        args = ["migrate", "scan", str(target), "--output", str(report), "--sarif", sarif]
    elif command == "update":
        args = ["update", str(target), "--from", old]
    else:
        args = ["migrate", "tasks", str(target), "--out", str(report)]
    result = _tool(args)
    code = result.returncode
    if command == "update":
        report.write_text(result.stdout, encoding="utf-8")
    outputs = env.get("GITHUB_OUTPUT")
    _set_output(outputs, "exit-code", str(code))
    if code not in _TOOL_EXITS[command]:
        detail = _last_line(result.stderr) or f"exit code {code}"
        print(f"::error::slra {command} failed: {escape_data(detail)}")
        return 3
    if result.stderr.strip():
        sys.stderr.write(result.stderr)
    if not report.is_file() or report.stat().st_size == 0:
        print(f"::error::slra {command} wrote no report at {escape_data(str(report))}")
        return 3
    _set_output(outputs, "report", str(report))
    if command == "migrate-tasks":
        _set_output(outputs, "json", str(report.parent / "migration_tasks.json"))
    elif command != "update":
        _set_output(outputs, "sarif", sarif)
    print(f"slra {command} {path}: exit {code}; report {report}")
    if env.get("GITHUB_STEP_SUMMARY"):
        append_summary(Path(env["GITHUB_STEP_SUMMARY"]), f"{_TITLES[command]}: {path}",
                       report.read_text(encoding="utf-8", errors="replace"))
    if command == "migrate-scan":
        _annotate(target, workspace)
    if fail == "true":
        return code
    print(f"::notice::slra exited {code}; the step passes because the input fail is false")
    return 0


def main(env: Mapping[str, str] | None = None) -> int:
    """Run the action; return the step's exit code (3 on an input or tool error)."""
    try:
        return _run(os.environ if env is None else env)
    except (InputError, OSError) as exc:
        print(f"::error::slra: {escape_data(str(exc))}")
        return 3


if __name__ == "__main__":
    sys.exit(main())
