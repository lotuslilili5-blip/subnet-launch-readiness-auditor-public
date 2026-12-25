"""Writes down how each test ended. ``migrate rehearse`` loads it into pytest, in the interpreter of either SDK.

It stands alone (standard library, any Python 3): the auditor itself is not installed there. Each line is
written at once, so that a run that is cut off still says how far it came.
"""

import json
import os
import sys

# Taken now: a test may empty the environment, or put something else in the place of open().
_OUT = os.environ.get("SLRA_OUTCOMES", "")
_OPEN = open


def _write(**what):
    with _OPEN(_OUT, "a", encoding="utf-8") as out:
        out.write(json.dumps(what) + "\n")


def _message(report):
    crash = getattr(report.longrepr, "reprcrash", None)
    text = str(crash.message if crash is not None else report.longrepr or "").strip()
    lines = [line for line in text.splitlines() if line.strip()] or [""]
    return (lines[0] if crash is not None else lines[-1]).strip()[:500]


def pytest_runtest_logstart(nodeid, location):
    _write(start=nodeid)


def pytest_runtest_logreport(report):
    if hasattr(report, "wasxfail"):
        _write(
            test=report.nodeid, outcome="xfailed" if report.outcome == "skipped" else "xpassed", message=""
        )
    elif report.outcome == "failed":
        _write(
            test=report.nodeid,
            outcome="failed" if report.when == "call" else "error",
            message=_message(report),
        )
    elif report.outcome == "skipped" or report.when == "call":
        _write(test=report.nodeid, outcome=report.outcome, message="")


def pytest_collectreport(report):
    if report.outcome == "failed":
        _write(test=report.nodeid, outcome="error", message=_message(report))


def pytest_sessionfinish(session, exitstatus):
    sdk = sys.modules.get("bittensor")
    adapter = sorted(name for name in list(sys.modules) if name.rpartition(".")[2] == "bittensor_v10")
    _write(loaded={"bittensor": str(getattr(sdk, "__version__", "")) if sdk else None, "adapter": adapter})
    if not hasattr(session.config, "workerinput"):  # with pytest-xdist the workers get here as well
        _write(end=int(exitstatus))
