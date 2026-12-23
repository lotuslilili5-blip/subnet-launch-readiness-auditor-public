"""The example subnet on a real chain: miner and validator on bittensor 10, on bittensor 11, and mixed.

    python3 subnet.py WALLETS [--out FILE]

It needs the local chain that `chain.py` has filled. Two copies of `examples/v10-subnet` are made,
and one of them is migrated with one command, `migrate apply --adapter --write`. Then a miner and a
validator run from each copy, the first pair on bittensor 10 and the second on bittensor 11, all
four in the same subnet. Each validator asks both miners and a third neuron that never answers,
scores the replies and writes its weights. Both have to come to the same scores and to leave the
same weights on the chain, and each miner has to have answered both validators.

Exit 0: all of that is so, 1: something is not.
"""

from __future__ import annotations

import ast
import difflib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from common import (
    DIFFERENT,
    EXAMPLE,
    EXAMPLES,
    LOCAL,
    ROOT,
    SAME,
    SIDES,
    Child,
    Row,
    arguments,
    finish,
    free_port,
)
from common import give, interpreters, load

SOURCE = ROOT / "examples" / "v10-subnet"
VALIDATORS = {"v10": "val10", "v11": "val11"}
MINERS = {"v10": "miner10", "v11": "miner11"}
HERE = "127.0.0.2"  # the chain refuses 127.0.0.1 as an address
# Two validators that both got no reply would agree as well. So this is what has to come out: 0.1 is what the
# example gives for the first right answer, and 65535 is the most that the chain can store.
EXPECTED = {
    "scores of the validator": {**dict.fromkeys(MINERS.values(), 0.1), "silent": 0.0},
    "weights of the validator on the chain": dict.fromkeys(MINERS.values(), 65535),
    "validators that the miner answered": sorted(VALIDATORS.values()),
}


def read(wallets: str, network: str, seconds: str) -> None:
    """`subnet.py read ...`: what the chain holds for the example's neurons, once both validators wrote."""
    names, end = load("v10"), time.time() + float(seconds)
    with names.Subtensor(network) as s:
        keys = {
            name: names.Wallet(name=name, hotkey="default", path=wallets).hotkey.ss58_address
            for name in EXAMPLES
        }
        uids = {name: s.get_uid_for_hotkey_on_subnet(key, EXAMPLE) for name, key in keys.items()}
        while True:
            rows = {
                side: list(s.query_subtensor("Weights", params=[EXAMPLE, uids[name]]) or [])
                for side, name in VALIDATORS.items()
            }
            if all(rows.values()) or time.time() > end:
                break
            time.sleep(0.5)
        axons = {
            side: s.query_subtensor("Axons", params=[EXAMPLE, keys[name]]).value
            for side, name in MINERS.items()
        }
    give({"keys": keys, "uids": uids, "weights": rows, "axons": axons})


class Neuron:
    """A miner or a validator that runs until it is stopped, with its log in a file."""

    def __init__(self, python: str, folder: Path, script: str, log: Path, *options: object) -> None:
        self.log, self.what = log, f"{script} in {folder.name}"
        environment = {**os.environ, "PYTHONPATH": str(folder), "PYTHONUNBUFFERED": "1", "PYTHONUTF8": "1"}
        environment |= {"NO_PROXY": LOCAL, "no_proxy": LOCAL}
        environment["BT_NO_PARSE_CLI_ARGS"] = "false"  # bittensor 10 ignores the command line without it
        with log.open("wb") as output:
            self.process = subprocess.Popen(
                [python, str(folder / script), *map(str, options)],
                cwd=folder,
                env=environment,
                stdin=subprocess.DEVNULL,
                stdout=output,
                stderr=subprocess.STDOUT,
            )

    def text(self) -> str:
        """The log without its colours."""
        return re.sub(r"\x1b\[\d+m", "", self.log.read_text(encoding="utf-8", errors="replace"))

    def wait_for(self, words: str, seconds: float) -> str:
        """The rest of the first line of the log that has these words."""
        end = time.time() + seconds
        while time.time() < end:
            if found := re.search(re.escape(words) + "(.*)", self.text()):
                return found[1]
            if self.process.poll() is not None:
                break
            time.sleep(0.3)
        raise SystemExit(f"{self.what}: no {words!r} in its log:\n{self.text()[-4000:]}")

    def stop(self) -> None:
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(5)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()


def migrate(folder: Path) -> list[str]:
    """The one command, and the lines of the subnet's own files that it changed."""
    command = [
        sys.executable,
        "-m",
        "auditor",
        "migrate",
        "apply",
        str(folder),
        "--adapter",
        "--write",
        "--force",
    ]
    done = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
    if done.returncode:
        raise SystemExit(f"migrate apply left something to do:\n{done.stdout}\n{done.stderr}")
    changes = []
    for old in sorted(path for path in SOURCE.rglob("*") if path.suffix in (".py", ".txt")):
        name = old.relative_to(SOURCE)
        before, after = (path.read_text(encoding="utf-8").splitlines() for path in (old, folder / name))
        lines = [line for line in difflib.ndiff(before, after) if line[0] in "+-"]
        changes += [f"{name.as_posix()}: {line}" for line in lines]
    return changes


def judge(name: str, one: object, two: object) -> Row:
    """`one` is what came of it on bittensor 10."""
    right = EXPECTED.get(name, one)
    good = one == two == right and bool(one)
    why = f"both should be {right}" if name in EXPECTED and not good else ""
    return Row("subnet", "example subnet", name, SAME if good else DIFFERENT, one, two, why)


def run(pythons: dict[str, str], wallets: Path, network: str) -> tuple[list[Row], list[str]]:
    neurons: dict[str, Neuron] = {}
    with tempfile.TemporaryDirectory(prefix="slra-subnet-") as made:
        work = Path(made)
        folders = {side: work / side for side in SIDES}
        for folder in folders.values():
            shutil.copytree(SOURCE, folder, ignore=shutil.ignore_patterns("__pycache__"))
        changes = migrate(folders["v11"])

        def start(kind: str, side: str, wallet: str, *options: object) -> None:
            neurons[wallet] = Neuron(
                pythons[side],
                folders[side],
                f"neurons/{kind}.py",
                work / f"{wallet}.log",
                *("--netuid", EXAMPLE, "--subtensor.network", network, "--logging.debug"),
                *("--wallet.path", wallets.resolve(), "--wallet.name", wallet, "--wallet.hotkey", "default"),
                *options,
            )

        try:
            for side, wallet in MINERS.items():
                address = ("--axon.ip", "0.0.0.0", "--axon.external_ip", HERE)
                start("miner", side, wallet, "--axon.port", free_port(), *address)
            for wallet in MINERS.values():
                neurons[wallet].wait_for("Serving on port", 90)
            for side, wallet in VALIDATORS.items():
                start("validator", side, wallet)
            scores = {
                side: ast.literal_eval(neurons[wallet].wait_for("Updated scores: ", 90).strip())
                for side, wallet in VALIDATORS.items()
            }
            script = Path(__file__).resolve()
            chain = Child(pythons["v10"], script, "read", wallets.resolve(), network, 60).result(120)
            logs = {wallet: neurons[wallet].text() for wallet in MINERS.values()}
        finally:
            for neuron in neurons.values():
                neuron.stop()

    names = {str(uid): name for name, uid in chain["uids"].items()}
    asked = {
        side: sorted(name for name, key in chain["keys"].items() if f"characters for {key}" in logs[wallet])
        for side, wallet in MINERS.items()
    }
    unlike = {"block", "port"}
    found = {
        "scores of the validator": [
            {names[str(uid)]: score for uid, score in sorted(scores[side].items())} for side in SIDES
        ],
        "weights of the validator on the chain": [
            {names[str(uid)]: weight for uid, weight in chain["weights"][side]} for side in SIDES
        ],
        "validators that the miner answered": [asked[side] for side in SIDES],
        "address of the miner on the chain": [
            {key: value for key, value in chain["axons"][side].items() if key not in unlike} for side in SIDES
        ],
    }
    return [judge(name, *both) for name, both in found.items()], changes


def main() -> int:
    if sys.argv[1:2] == ["read"]:
        read(*sys.argv[2:])
        return 0
    args = arguments(__doc__).parse_args()
    rows, changes = run(interpreters(args), args.wallets, args.network)
    print("changed by the migration:", *changes, sep="\n    ")
    return finish(rows, args.out)


if __name__ == "__main__":
    raise SystemExit(main())
