"""Does the launch board say before a launch what the chain does after it?

    python3 examples/launch-board/run.py --docker --v10-python PYTHON --v11-python PYTHON

The official local chain gets a subnet that takes weights as they are and one that takes them by
commit and reveal. Four small validators, one folder each beside this file, set their weights on
both: once while the subnets ask for a version key that is one too high for the first of them,
and once while they ask for exactly its key. Before every round the board reads the four folders and
the chain. Afterwards the chain's storage says whose weights were counted. The board is right
where it said "accepted" and the weights are there, and where it said "not accepted" and they are not.

Exit 0: the board was right each time, and everything came out as expected. 1: something did not.
"""

from __future__ import annotations

import argparse
import contextlib
import importlib.util
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROOF = HERE.parent / "chain-proof"
sys.path[:0] = [str(PROOF), str(HERE.parents[1])]
from common import EXAMPLE, NETWORK, SEALED, SIDES  # noqa: E402

from auditor.chain import node, read_subnet, storage_key  # noqa: E402
from auditor.launch import LOOK, OK, STOP, join  # noqa: E402

_spec = importlib.util.spec_from_file_location("chain_proof_run", PROOF / "run.py")  # it is `run.py` too
proof = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(proof)

SCHEMA = "slra-launch-board/1"
KEY = 1023  # what named-key sends
PROGRAMS = {"named-key": "v10", "left-out-10": "v10", "left-out-11": "v11", "asks-the-chain": "v11"}
ABOUT = {
    "named-key": "bittensor 10, sends its version 1023",
    "left-out-10": "bittensor 10, names no key",
    "left-out-11": "bittensor 11, names no key",
    "asks-the-chain": "bittensor 11, sends the key that the chain asks for",
}
COUNTED = {
    KEY + 1: {"named-key": False, "left-out-10": True, "left-out-11": False, "asks-the-chain": True},
    KEY: {"named-key": True, "left-out-10": True, "left-out-11": False, "asks-the-chain": True},
}
WAYS = {EXAMPLE: "as they are", SEALED: "commit and reveal"}
SEALERS = {name: f"sealer{number}" for number, name in enumerate(PROGRAMS, 1)}  # neurons 1 to 4 there
BLOCK_TIME = "0.25"  # seconds, on the local chain; bittensor 11 asks the chain, bittensor 10 has to be told
EPOCH = 60  # blocks, on the subnet that takes weights by commit and reveal


def stored(ask, netuid: int, uid: int) -> str | None:
    """The weights of one neuron as the chain keeps them."""
    key = storage_key("Weights", netuid) + uid.to_bytes(2, "little").hex()
    value = ask("state_getStorage", [key])
    return None if value in (None, "0x00") else str(value)


def block(ask) -> int:
    return int(ask("chain_getHeader", [])["number"], 16)


def judged(network: str, netuid: int) -> dict[str, tuple[str, str]]:
    """The board's word on each validator's version key, before anything is sent."""
    subnet = read_subnet(node(network), netuid, network)
    said = {}
    for name in PROGRAMS:
        points = [one for one in join(HERE / name, subnet).points if one.id == "version-key"]
        said[name] = (points[0].state, points[0].title) if len(points) == 1 else (LOOK, "not one answer")
    return said


def start(
    name: str, pythons: dict, network: str, netuid: int, wallets: Path, who: str, weights: list
) -> object:
    side = PROGRAMS[name]
    command = [
        pythons[side],
        str(HERE / name / "validator.py"),
        "--network",
        network,
        "--netuid",
        str(netuid),
    ]
    command += ["--wallets", str(wallets), "--name", who]
    if side == "v10":
        command += ["--block-time", BLOCK_TIME]
    command += ["--weights", *map(str, weights)]
    return subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)


def heard(process) -> tuple[bool | None, str]:
    """What the validator itself was told about its weights."""
    try:
        text, _ = process.communicate(timeout=180)
    except subprocess.TimeoutExpired:
        process.kill()
        text, _ = process.communicate()
    lines = [line for line in text.splitlines() if line.startswith("SAID ")]
    if not lines:
        return None, text[-1500:]
    _, success, message = (lines[-1] + "  ").split(" ", 2)
    return success == "True", message.strip()


def right(foretold: bool | None, told: bool | None, counted: bool, expected: bool, sealed: bool) -> bool:
    """A commit has to be accepted in any case: refused for another reason, it would say nothing about the key."""
    return foretold is counted and counted is expected and told is (True if sealed else expected)


def a_round(asked: int, pythons: dict, network: str, wallets: Path, number: int) -> list[dict]:
    ask = node(network)
    key = [pythons["v10"], str(HERE / "set_key.py"), str(wallets), network, str(asked), *map(str, WAYS)]
    subprocess.run(key, check=True, stdout=sys.stderr)
    seen = {}
    while any(
        (seen := {n: read_subnet(ask, n, network).version_key for n in WAYS})[n] != asked for n in WAYS
    ):
        time.sleep(1)  # the board reads finalized blocks
    board = {netuid: judged(network, netuid) for netuid in WAYS}
    proof.say(f"the subnets ask for version key {seen}")
    rows = []

    def row(netuid: int, name: str, told: tuple, counted: bool) -> None:
        state, title = board[netuid][name]
        foretold = {OK: True, STOP: False}.get(state)
        rows.append(
            {
                "asked": asked,
                "way": WAYS[netuid],
                "validator": name,
                "board": state,
                "title": title,
                "told": told[0],
                "message": told[1],
                "counted": counted,
                "right": right(foretold, told[0], counted, COUNTED[asked][name], netuid == SEALED),
            }
        )

    for turn, name in enumerate(PROGRAMS):  # one after the other, all as neuron 1
        before = stored(ask, EXAMPLE, 1)
        weights = [1, 1 + number, 2 + turn, 3, 4]
        told = heard(start(name, pythons, network, EXAMPLE, wallets, "val10", weights))
        time.sleep(1)
        row(EXAMPLE, name, told, stored(ask, EXAMPLE, 1) != before)
    before = {name: stored(ask, SEALED, uid) for uid, name in enumerate(SEALERS, 1)}
    sending = {
        name: start(name, pythons, network, SEALED, wallets, who, [1, 1 + number, 2 + turn, 3, 4])
        for turn, (name, who) in enumerate(SEALERS.items())
    }
    told = {name: heard(process) for name, process in sending.items()}
    for turn, (name, who) in enumerate(SEALERS.items()):
        if (
            told[name][0] is False
        ):  # as a validator does: the random number of its round may have come meanwhile
            proof.say(f"{name} tries again: {told[name][1]}")
            again = start(name, pythons, network, SEALED, wallets, who, [1, 1 + number, 2 + turn, 3, 4])
            told[name] = heard(again)
    end = block(ask) + 2 * EPOCH + 30  # weights are revealed in the next epoch or never
    while block(ask) < end:
        time.sleep(2)
    for uid, name in enumerate(SEALERS, 1):
        row(SEALED, name, told[name], stored(ask, SEALED, uid) != before[name])
    return rows


def silent(rows: list[dict]) -> list[dict]:
    """Weights that were lost although the validator was told that all is well."""
    return [one for one in rows if one["told"] and not one["counted"]]


def to_markdown(report: dict) -> str:
    rows, sdks = report["rows"], report["sdks"]
    right = sum(one["right"] for one in rows)
    lines = [
        "# The launch board, held against a real chain",
        "",
        f"**The board was right in {right} of {len(rows)} cases.** In {len(silent(rows))} of them the weights were lost "
        "although the validator had been told that they were sent.",
        "",
        "> Made by `python3 examples/launch-board/run.py --docker` on the official local chain (runtime "
        f"{report['chain']['runtime']}) with bittensor {sdks['v10']} and {sdks['v11']}, small validators and worthless "
        "keys. It shows what the chain does with a version key. It says nothing about any subnet on the main network.",
        "",
        "The board read each validator's code and the chain before anything was sent. Then the validator ran, and the "
        "chain's storage was read.",
        "",
        "| The subnet asks for | takes weights | Validator | The board said | The validator was told | Its weights |",
        "|---|---|---|---|---|---|",
    ]
    said = {OK: "accepted", STOP: "**not counted**"}
    for one in rows:
        heard_ = {True: "success", False: "an error", None: "nothing"}[one["told"]]
        cells = [
            str(one["asked"]),
            one["way"],
            ABOUT[one["validator"]],
            said.get(one["board"], one["board"]),
            heard_,
        ]
        cells.append(
            ("counted" if one["counted"] else "**lost**") + ("" if one["right"] else " (NOT AS EXPECTED)")
        )
        lines.append("| " + " | ".join(cells) + " |")
    lines += ["", "What the validators were told in words:", ""]
    lines += [
        f"- {text}" for text in sorted({f"`{one['message'][:200]}`" for one in rows if one["told"] is False})
    ]
    lines += ["", f"Chain: `{report['chain']['image']}`"]
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument(
        "--docker", action="store_true", help="start the official local chain, and stop it after"
    )
    parser.add_argument(
        "--network", default=NETWORK, help=f"a fresh local chain that runs (default {NETWORK})"
    )
    parser.add_argument("--v10-python", help="a Python with bittensor 10.5.0")
    parser.add_argument("--v11-python", help="a Python with bittensor 11.3")
    parser.add_argument("--report", type=Path, default=Path("launch-board"), help="folder for the report")
    args = parser.parse_args()
    both = dict(zip(SIDES, proof.prove.sides(args.v10_python, args.v11_python, own_calls=True)))
    pythons = {side: str(one.interpreter) for side, one in both.items()}
    rows: list[dict] = []
    with tempfile.TemporaryDirectory(prefix="slra-chain-") as folder:
        wallets = Path(folder).resolve()
        with proof.docker() if args.docker else contextlib.nullcontext():
            proof.wait_for_chain(args.network, 240)
            runtime = proof.rpc(args.network, "state_getRuntimeVersion")["specVersion"]
            proof.fill(pythons["v10"], wallets, args.network)
            for number, asked in enumerate(COUNTED, 1):
                rows += a_round(asked, pythons, args.network, wallets, number)
    report = {
        "schema": SCHEMA,
        "right": sum(one["right"] for one in rows),
        "cases": len(rows),
        "lost_in_silence": len(silent(rows)),
        "sdks": {side: one.sdk for side, one in both.items()},
        "chain": {"image": proof.IMAGE if args.docker else args.network, "runtime": runtime},
        "rows": rows,
    }
    args.report.mkdir(parents=True, exist_ok=True)
    text = json.dumps(report, indent=1, ensure_ascii=False) + "\n"
    (args.report / "launch-board.json").write_text(text, encoding="utf-8")
    (args.report / "launch-board.md").write_text(to_markdown(report), encoding="utf-8")
    print(to_markdown(report))
    return 0 if rows and all(one["right"] for one in rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
