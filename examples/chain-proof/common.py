"""What the parts of the chain proof share.

Every part runs one script twice, once with an interpreter that has bittensor 10.5.0 and once
with one that has bittensor 11, and compares what they print. `load` gives the script the same
names on both sides: the official bittensor 10 itself, or the adapter on top of bittensor 11.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
ADAPTER = ROOT / "auditor" / "migrate" / "adapter"
SIDES = ("v10", "v11")
NETWORK = "ws://127.0.0.1:9944"
LOCAL = "127.0.0.1,127.0.0.2"  # never through a proxy
CLIENTS = ("blocking", "async")
# The subnets that chain.py makes, and the neurons in them.
OPEN, SEALED, EXAMPLE, PRICED = 2, 3, 4, 5
TEAM = ("owner", "m1", "m2", "val", "m3", "m4", "m5", "m6", "m7", "m8")
SEALERS = tuple(f"sealer{number}" for number in range(1, 9))
EXAMPLES = ("val10", "val11", "miner10", "miner11", "silent")
PRICE = 500_000_000  # what a registration in the subnet PRICED costs, always, in the smallest unit
ROOT_PRICE = 200_000_000  # and one on the root network
FIXED = "//Somebody"  # the one address that both SDKs pay to
# Who pays, and with how much TAO each begins. The poor one cannot pay for a registration.
PURSES = {
    **dict.fromkeys(("payer", "builder"), 2000),
    **dict.fromkeys(("saver", "closer", "leaver", "joiner", "limited", "third", "fourth", "grouper"), 10),
    "poor": 0.4,
}
SAME, WORDS, KNOWN = "same", "same error, other words", "known difference"
DIFFERENT, LOST = "different", "not compared"
STATUSES = (SAME, WORDS, KNOWN, DIFFERENT, LOST)
RESULT = "RESULT "


@dataclass(frozen=True)
class Row:
    """One question or write, and what came of it on each side."""

    part: str
    group: str
    name: str
    status: str
    v10: object = None
    v11: object = None
    why: str = ""


def account(role: str, side: str, client: str) -> str:
    """The wallet that pays in this role: each SDK has one of its own for each of its clients."""
    return f"{role}-{side}-{client}"


def purses() -> dict[str, float]:
    """Every such wallet, and the money it begins with."""
    return {
        account(role, side, client): money
        for side in SIDES
        for client in CLIENTS
        for role, money in PURSES.items()
    }


def load(side: str):
    """The bittensor 10 names on this side."""
    if side == "v11":
        sys.path.insert(0, str(ADAPTER))
        import bittensor_v10 as names
    else:
        import bittensor as names
    major = int(__import__("bittensor").__version__.partition(".")[0])
    if major != int(side[1:]):
        raise SystemExit(f"{sys.executable} has bittensor {major}, not {side[1:]}")
    return names


def give(result: object) -> None:
    """Hand the answers over to the process that compares."""
    print(RESULT + json.dumps(result), flush=True)


class Child:
    """One of our scripts under one of the two interpreters."""

    def __init__(self, python: str, script: Path, *args: object) -> None:
        self.what = " ".join([script.name, *map(str, args)])
        self.log = tempfile.TemporaryFile()
        self.process = subprocess.Popen(
            [python, str(script), *map(str, args)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=self.log,
            text=True,
            encoding="utf-8",
            env={**os.environ, "NO_PROXY": LOCAL, "no_proxy": LOCAL, "PYTHONUTF8": "1"},
        )

    def failed(self, output: str) -> SystemExit:
        self.log.seek(0)
        errors = self.log.read().decode("utf-8", "replace")
        return SystemExit(f"{self.what} failed:\n{output[-2000:]}\n{errors[-4000:]}")

    def result(self, timeout: float) -> object:
        try:
            output, _ = self.process.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            self.process.kill()
            output, _ = self.process.communicate()
            raise self.failed(f"no end after {timeout:g} s\n{output}") from None
        lines = [line for line in output.splitlines() if line.startswith(RESULT)]
        if self.process.returncode or not lines:
            raise self.failed(output)
        return json.loads(lines[-1][len(RESULT) :])

    def first(self, timeout: float) -> object:
        """What a server gives once it runs."""
        timer = threading.Timer(timeout, self.process.kill)
        timer.start()
        try:
            for line in self.process.stdout:
                if line.startswith(RESULT):
                    return json.loads(line[len(RESULT) :])
        finally:
            timer.cancel()
        raise self.failed("")

    def stop(self) -> object:
        """A server ends by itself once nothing can write to it any more. What it gives last, if anything."""
        self.process.stdin.close()
        timer = threading.Timer(10, self.process.kill)
        timer.start()
        said = [line for line in self.process.stdout if line.startswith(RESULT)]
        timer.cancel()
        try:
            self.process.wait(10)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        return json.loads(said[-1][len(RESULT) :]) if said else None


def free_port() -> int:
    with socket.socket() as found:
        found.bind(("127.0.0.1", 0))
        return found.getsockname()[1]


def without_ids(value: object) -> object:
    """Without what differs from run to run in any SDK: request numbers, hashes and round numbers."""
    if isinstance(value, dict):
        return {key: without_ids(item) for key, item in value.items()}
    if isinstance(value, list):
        return [without_ids(item) for item in value]
    if not isinstance(value, str):
        return value
    value = re.sub(r"'jsonrpc': '2\.0', 'id': '\w+', ", "", value)
    return re.sub(r"0x[0-9a-f]{64}\b", "<hash>", value)


def differences(one: object, two: object, place: str = "") -> Iterator[tuple[str, object, object]]:
    """Every place where two answers differ."""
    if isinstance(one, dict) and isinstance(two, dict):
        for key in dict.fromkeys([*one, *two]):
            yield from differences(one.get(key), two.get(key), f"{place}.{key}" if place else key)
    elif isinstance(one, list) and isinstance(two, list) and len(one) == len(two):
        for index, (first, second) in enumerate(zip(one, two)):
            yield from differences(first, second, f"{place}[{index}]")
    elif one != two or type(one) is not type(two):
        yield place, one, two


def arguments(about: str, *, wallets: bool = True, network: bool | None = None) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=about.split("\n")[0])
    if wallets:
        parser.add_argument("wallets", type=Path, help="the folder that chain.py filled")
    if wallets if network is None else network:
        parser.add_argument("--network", default=NETWORK, help=f"default {NETWORK}")
    parser.add_argument(
        "--v10-python", help="a Python with bittensor 10.5.0 (default: made in ~/.cache/slra)"
    )
    parser.add_argument("--v11-python", help="the same with bittensor 11.3 and what the adapter needs")
    parser.add_argument("--out", type=Path, help="write all answers to this file as JSON")
    return parser


def interpreters(args: argparse.Namespace) -> dict[str, str]:
    """The Python of each SDK: the one that was named, or the one that `migrate prove` makes and keeps."""
    sys.path.insert(0, str(ROOT))
    from auditor.migrate.prove import sides

    found = sides(args.v10_python, args.v11_python, own_calls=True)
    return {side: str(one.interpreter) for side, one in zip(SIDES, found)}


def finish(rows: list[Row], out: Path | None) -> int:
    """Print what came of it, and give the exit code: 0 only if everything was compared and is the same."""
    if out:
        text = json.dumps([vars(row) for row in rows], indent=1, ensure_ascii=False)
        out.write_text(text + "\n", encoding="utf-8")
    for group in dict.fromkeys(row.group for row in rows):
        counts = {status: sum(r.group == group and r.status == status for r in rows) for status in STATUSES}
        print(f"{group}: " + ", ".join(f"{count} {status}" for status, count in counts.items() if count))
    for row in rows:
        if row.status in (DIFFERENT, LOST):
            print(f"{row.status}: {row.group}: {row.name}" + (f": {row.why}" if row.why else ""))
            for place, one, two in differences(row.v10, row.v11):
                print(f"    {place}\n      bittensor 10: {one!r}\n      the adapter:  {two!r}"[:1500])
    return 0 if rows and all(row.status in (SAME, WORDS, KNOWN) for row in rows) else 1
