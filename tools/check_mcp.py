"""Does the server for AI coding tools work with the official client of the Model Context Protocol?

usage: python3 tools/check_mcp.py [COMMAND ...]    (default: subnet-auditor-mcp)

The client is the package `mcp` of the protocol's own project. Once with a handshake and once without, it takes
a copy of the example subnet from the scan to the check that nothing is left, as a coding tool would.
"""

from __future__ import annotations

import asyncio
import shutil
import subprocess
import sys
import tempfile
from importlib.metadata import version
from pathlib import Path

from mcp import Client, StdioServerParameters

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "v10-subnet"
GIT = ("git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false")
OLD = "import bittensor as bt\nprint(bt.Subtensor().get_current_block())\n"
WAY = (  # each tool, what it is given besides the folder, and what its answer has to say
    ("scan_migration", {}, "40 findings in 4 files"),
    ("scan_migration", {"file": "neurons/miner.py", "rule": "A-BLOCK"}, "1 of 40 findings is A-BLOCK"),
    ("plan_migration", {"file": "neurons"}, "+from reverse_subnet import bittensor_v10 as bt"),
    ("list_migration_tasks", {"task": "T4"}, "Handlers.reverse"),
    ("verify_migration", {}, "**Result: WORK REMAINS**"),
    ("apply_migration", {}, "The change is made and not committed"),
    ("verify_migration", {}, "**Result: PASSED**"),
    ("list_migration_tasks", {}, "No migration tasks"),
    ("audit_launch_readiness", {}, "Static gate"),
)


async def migrate(command: list[str], folder: Path, mode: str) -> str:
    """The whole way; the revision of the protocol that it was spoken in."""
    server = StdioServerParameters(command=command[0], args=command[1:], cwd=folder)
    async with Client(server, mode=mode, read_timeout_seconds=60) as client:

        async def ask(tool: str, arguments: dict, expected: str, wrong: bool = False) -> None:
            answer = await client.call_tool(tool, arguments)
            text = "".join(part.text for part in answer.content)
            if expected not in text or bool(answer.is_error) != wrong:
                raise SystemExit(
                    f"{tool} {arguments}: NOT AS IT SHOULD BE, {expected!r} is missing in\n{text}"
                )
            print(f"  {tool}: {expected}")

        offered = {tool.name for tool in (await client.list_tools()).tools}
        await ask(
            "lookup_bittensor_name",
            {"names": ["subtensor.get_current_block"]},
            "property bittensor.Subtensor.block",
        )
        await ask("check_bittensor_code", {"code": OLD}, "Line 2: A-BLOCK")
        for tool, arguments, expected in WAY:
            await ask(tool, {"path": ".", **arguments}, expected)
        await ask(
            "apply_migration", {"path": "."}, "uncommitted", wrong=True
        )  # git could not undo this one alone
        nowhere = {"netuid": 1, "path": ".", "network": "http://127.0.0.1:1"}
        await ask(
            "check_launch", nowhere, "the chain cannot be reached", wrong=True
        )  # no part of this is online
        await ask(
            "explain_update", {"path": ".", "old": "HEAD"}, "Nothing changed between these two versions."
        )
        unused = (
            offered
            - {tool for tool, _, _ in WAY}
            - {"lookup_bittensor_name", "check_bittensor_code", "check_launch", "explain_update"}
            - {
                "check_before_joining",
                "check_miner_rewards",
                "check_validators",
                "explain_miner_pay",
                "show_newcomers",
                "show_subnet_rules",
                "show_subnet_timeline",
            }  # they would ask the chain
        )
        if unused:
            raise SystemExit(f"not tried: {', '.join(sorted(unused))}")
        return client.protocol_version


def main(command: list[str]) -> int:
    started = shutil.which(command[0])
    if started is None:
        print(f"{command[0]} is not installed, or its folder is not on the PATH")
        return 1
    print(f"the client: mcp {version('mcp')}")
    for mode in ("legacy", "auto"):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            folder = Path(tmp, "subnet")
            shutil.copytree(EXAMPLE, folder, ignore=shutil.ignore_patterns("__pycache__"))
            for step in (["init", "-q"], ["add", "-A"], ["commit", "-q", "-m", "bittensor 10"]):
                subprocess.run([*GIT, *step], cwd=folder, check=True, capture_output=True)
            print(f"  => all of it in revision {asyncio.run(migrate([started, *command[1:]], folder, mode))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:] or ["subnet-auditor-mcp"]))
