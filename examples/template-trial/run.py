"""The official subnet template's own miner and validator on a real chain, on bittensor 10 and on 11.

    python3 examples/template-trial/run.py TEMPLATE --docker --v10-python PYTHON --v11-python PYTHON

TEMPLATE is a checkout of the template at the commit below. It is not changed: a copy is migrated
with one command, `migrate apply --adapter --write`. The same copied files then run as a miner and
a validator on bittensor 10.5.0 and as a miner and a validator on bittensor 11.3, all four in one
subnet of the official local chain, with a third miner that never answers. Each validator has to
come to the scores, and to leave the weights on the chain, that `EXPECTED` says. Two sides that
fail alike do not count as the same.

Then the working validator of bittensor 10 is stopped, and `migrate shadow` runs the migrated one on 11.3 with
the same hotkey. Not one transaction of that key may be on the chain more than before, and the weights that
the shadow asked for have to be those that the working validator left there.

The template as it is does not start on 10.5.0: it uses names such as `bt.metagraph`, which
bittensor 9 still had. The trial shows that too.

This runs the template's code. Do it on a machine that you can throw away, as the workflow
template-trial.yml does. Exit 0: everything came out as expected, 1: something did not.
"""

from __future__ import annotations

import argparse
import contextlib
import difflib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROOF = HERE.parent / "chain-proof"
sys.path.insert(0, str(PROOF))
import subnet  # noqa: E402
from common import DIFFERENT, EXAMPLE, LOST, NETWORK, ROOT, SAME, SIDES, Child, free_port  # noqa: E402

_spec = importlib.util.spec_from_file_location("chain_proof_run", PROOF / "run.py")  # it is `run.py` too
proof = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(proof)
sys.path.remove(str(PROOF))

REPOSITORY = "RaoFoundation/bittensor-subnet-template"
COMMIT = "539b77c30d60dea236ab1c48a3bde7f495caf516"
SCHEMA = "slra-template-trial/1"
MINERS, VALIDATORS = subnet.MINERS, subnet.VALIDATORS
AS_IT_IS = "AttributeError: module 'bittensor' has no attribute 'metagraph'"
# A miner that answers rightly gets 1, and the template moves its score a tenth of the way there each time.
EXPECTED = {
    "validators that the miner answered": sorted(VALIDATORS.values()),
    "first scores of the validator": [
        {**dict.fromkeys(MINERS.values(), score), "silent": 0.0} for score in (0.1, 0.19, 0.271)
    ],
    "the validator says that it set its weights": True,
    "weights of the validator on the chain": dict.fromkeys(MINERS.values(), 65535),
    "address of the miner on the chain": {"ip": 2130706434, "ip_type": 4, "protocol": 4, "version": 10005000},
    "neurons that still run at the end": 2,
    "errors that the template wrote into its log": [],
}
# What `migrate shadow` has to say about a validator that does the same as the one that works.
SHADOW = {
    "verdict": "COMPARED",
    "part of the weight that is the same": 1.0,
    "requests stopped, at least one": True,
    "transactions of the hotkey, by the chain, while the shadow ran": 0,
}
SCORES = r"Updated moving avg scores: \[([^\]]*)\]"
# An axon writes 100 for an answer that nothing refused, and 400 or more for a refusal or an error.
ANSWER = re.compile(r"axon +\| --> \|[^\n]*\| (\S+) \| \S+ +\| (?:100|200) \|")
# The template goes on after most errors, so they have to be looked for.
TROUBLES = re.compile(
    r"Error during validation|set_weights failed|Failed to (?:serve|create) Axon|is not registered on netuid"
    r"|No non-zero weights"
)


# ---- What came of it


def judge(found: dict[str, dict[str, object]]) -> list[dict]:
    """Both sides against what is right, never only against each other. None: it did not get that far."""
    checks = []
    for name, right in EXPECTED.items():
        one, two = (found.get(name, {}).get(side) for side in SIDES)
        status = SAME if one == two == right else LOST if one is None or two is None else DIFFERENT
        checks.append({"name": name, "status": status, "expected": right, "v10": one, "v11": two})
    return checks


def judge_shadow(found: dict[str, object]) -> list[dict]:
    checks = [
        {"name": name, "status": SAME if found.get(name) == right else DIFFERENT, "expected": right}
        | {"found": found.get(name)}
        for name, right in SHADOW.items()
    ]
    # Without this the count of transactions could be one that never moves.
    sent = found.get("transactions of the working validator before that")
    good = isinstance(sent, int) and sent > 0
    name = "transactions of the working validator before that, at least one"
    return [*checks, {"name": name, "status": SAME if good else DIFFERENT, "expected": True, "found": sent}]


def answered(log: str, keys: dict[str, str]) -> list[str]:
    """The neurons whose requests a miner answered with success, by its log."""
    there = set(ANSWER.findall(log))
    return sorted(name for name, key in keys.items() if key in there)


def scores(log: str, uids: dict[str, int], first: int = 3) -> list[dict[str, float]]:
    """A validator's first scores, of the neurons it may ask and of everybody else who has one."""
    asked, rows = {*MINERS.values(), "silent"}, []
    for text in re.findall(SCORES, log)[:first]:
        values = [round(float(value), 4) for value in text.split()]
        rows.append(
            {
                name: values[uid]
                for name, uid in uids.items()
                if uid < len(values) and (name in asked or values[uid])
            }
        )
    return rows


def troubles(log: str) -> list[str]:
    return [line.strip()[:300] for line in log.splitlines() if TROUBLES.search(line)]


def last_line(log: str) -> str:
    return next((line.strip() for line in reversed(log.splitlines()) if line.strip()), "")


# ---- The trial


def check_commit(template: Path) -> None:
    command = ["git", "-C", str(template), "rev-parse", "HEAD"]
    done = subprocess.run(command, capture_output=True, text=True)
    if done.stdout.strip() != COMMIT:
        raise SystemExit(f"{template} is not {REPOSITORY} at {COMMIT}")


def migrate(source: Path, copy: Path) -> dict:
    """The one command on the copy, and every line of the template that it changed."""
    command = [sys.executable, "-m", "auditor", "migrate", "apply", str(copy.resolve())]
    done = subprocess.run(
        [*command, "--adapter", "--write", "--force", "--json"], cwd=ROOT, capture_output=True, text=True
    )
    if done.returncode not in (0, 1):  # 1: something is left for a person, which the report lists
        raise SystemExit(f"migrate apply failed:\n{done.stdout[-2000:]}\n{done.stderr[-2000:]}")
    result = json.loads(done.stdout)
    changes = []
    for old in sorted(path for path in source.rglob("*") if path.suffix in (".py", ".txt", ".toml")):
        name = old.relative_to(source)
        before, after = (path.read_text(encoding="utf-8").splitlines() for path in (old, copy / name))
        changes += [f"{name.as_posix()}: {x}" for x in difflib.ndiff(before, after) if x[0] in "+-"]
    return {
        "before": result["summary"]["findings_before"],
        "after": result["summary"]["findings_after"],
        "files": result["summary"]["files_changed"],
        "changes": changes,
        "left": [f"{item['path']}:{item['line']} {item['rule']}" for item in result["remaining"]],
    }


def options(kind: str, wallet: str, port: int, network: str, wallets: Path, logs: Path) -> list[str]:
    """The template's own command line, with nothing in it that depends on the SDK."""
    common = {
        "--netuid": EXAMPLE,
        "--subtensor.network": network,
        "--wallet.path": wallets,
        "--wallet.name": wallet,
        "--wallet.hotkey": "default",
        "--logging.logging_dir": logs,
    }
    if kind == "miner":
        common |= {
            "--axon.ip": "0.0.0.0",
            "--axon.port": port,
            "--axon.external_ip": subnet.HERE,
            # A miner of the template never sets weights, so after that many blocks it would read the whole
            # subnet again and again without a pause. The local chain gets there within a minute.
            "--neuron.epoch_length": 1_000_000,
        }
    else:
        common["--neuron.epoch_length"] = 10  # blocks between two times that it sets weights
    flags = ["--logging.trace", *(["--neuron.axon_off"] if kind == "validator" else [])]
    return [*(str(part) for pair in common.items() for part in pair), *flags]


def has(neuron: subnet.Neuron, words: str, times: int, seconds: float) -> bool:
    """Whether its log has the words that often before the time is over or the neuron has ended."""
    end = time.time() + seconds
    while True:
        ended = neuron.process.poll() is not None
        if len(re.findall(words, neuron.text())) >= times:
            return True
        if ended or time.time() > end:
            return False
        time.sleep(0.3)


def transactions(network: str, key: str) -> int:
    """How many transactions of this key the chain has taken or waits to take."""
    return int(proof.rpc(network, "system_accountNextIndex", key))


def shadow(python: str, folder: Path, given: list[str], key: str, network: str, work: Path) -> dict:
    """The migrated validator through `migrate shadow`, and what the chain saw of it."""
    before = transactions(network, key)
    report = work / "shadow.json"
    command = [sys.executable, "-m", "auditor", "migrate", "shadow", "--python", python, "--minutes", "1.5"]
    paths = os.pathsep.join([str(folder), str(ROOT)])
    environment = {**os.environ, "PYTHONPATH": paths, "PYTHONUNBUFFERED": "1", "PYTHONUTF8": "1"}
    environment |= {"NO_PROXY": subnet.LOCAL, "no_proxy": subnet.LOCAL, "BT_NO_PARSE_CLI_ARGS": "false"}
    with (work / "shadow.log").open("wb") as log:
        subprocess.run(
            [*command, "--json", "--output", report, "--", "neurons/validator.py", *given],
            cwd=folder,
            env=environment,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            timeout=400,
        )
    said = json.loads(report.read_text(encoding="utf-8")) if report.exists() else {}
    (one,) = said.get("weights") or [{}]
    agreement = one.get("agreement")
    return {
        "verdict": said.get("verdict"),
        "part of the weight that is the same": None if agreement is None else round(agreement, 4),
        "requests stopped, at least one": said.get("requests_refused", 0) > 0,
        "transactions of the hotkey, by the chain, while the shadow ran": transactions(network, key) - before,
        "report": said,
    }


def trial(pythons: dict[str, str], template: Path, wallets: Path, network: str) -> tuple[dict, dict]:
    """What was found on each side, and what the report says besides."""
    neurons: dict[str, subnet.Neuron] = {}
    beside: dict[str, object] = {}
    found: dict[str, dict[str, object]] = {name: dict.fromkeys(SIDES) for name in EXPECTED}
    with tempfile.TemporaryDirectory(prefix="slra-template-") as made:
        work = Path(made)
        folders = {name: work / name for name in ("as-it-is", *SIDES)}
        for folder in folders.values():
            shutil.copytree(template, folder, ignore=shutil.ignore_patterns(".git", "__pycache__"))
        moved = {side: migrate(folders["as-it-is"], folders[side]) for side in SIDES}

        def start(name: str, kind: str, python: str, folder: Path, wallet: str) -> subnet.Neuron:
            given = options(kind, wallet, free_port(), network, wallets.resolve(), work / "logs" / name)
            neurons[name] = subnet.Neuron(python, folder, f"neurons/{kind}.py", work / f"{name}.log", *given)
            return neurons[name]

        try:
            unchanged = start("as it is", "miner", pythons["v10"], folders["as-it-is"], MINERS["v10"])
            has(unchanged, r"Miner starting at block", 1, 60)
            unchanged.stop()
            as_it_is = last_line(unchanged.text())
            proof.say(f"the template as it is, on bittensor 10.5.0: {as_it_is[:200]}")
            for side, wallet in MINERS.items():
                start(wallet, "miner", pythons[side], folders[side], wallet)
            if all([has(neurons[wallet], r"Miner starting at block", 1, 120) for wallet in MINERS.values()]):
                proof.say("both miners run")
                for side, wallet in VALIDATORS.items():
                    start(wallet, "validator", pythons[side], folders[side], wallet)
                said = r"set_weights on chain successfully!"
                for side, wallet in VALIDATORS.items():
                    scored = has(neurons[wallet], SCORES, 3, 120)
                    found["the validator says that it set its weights"][side] = has(
                        neurons[wallet], said, 1, 60 if scored else 0
                    )
                script = PROOF / "subnet.py"
                chain = Child(pythons["v10"], script, "read", wallets.resolve(), network, 60).result(120)
                names = {uid: name for name, uid in chain["uids"].items()}
                for side in SIDES:
                    miner, validator = neurons[MINERS[side]], neurons[VALIDATORS[side]]
                    logs = miner.text(), validator.text()
                    address = chain["axons"][side] or {}
                    wanted = EXPECTED["address of the miner on the chain"]
                    for name, value in {
                        "validators that the miner answered": answered(logs[0], chain["keys"]),
                        "first scores of the validator": scores(logs[1], chain["uids"]),
                        "weights of the validator on the chain": {
                            names.get(uid, f"neuron {uid}"): weight for uid, weight in chain["weights"][side]
                        },
                        "address of the miner on the chain": {key: address.get(key) for key in wanted},
                        "neurons that still run at the end": sum(
                            neuron.process.poll() is None for neuron in (miner, validator)
                        ),
                        "errors that the template wrote into its log": troubles("\n".join(logs)),
                    }.items():
                        found[name][side] = value
                # Only the shadow is left that could send anything with this key.
                neurons[VALIDATORS["v10"]].stop()
                hotkey = chain["keys"][VALIDATORS["v10"]]
                sent = transactions(network, hotkey)
                given = options(
                    "validator",
                    VALIDATORS["v10"],
                    free_port(),
                    network,
                    wallets.resolve(),
                    work / "logs/shadow",
                )
                beside = shadow(pythons["v11"], folders["v11"], given, hotkey, network, work)
                beside["transactions of the working validator before that"] = sent
                proof.say(f"the shadow: {beside['verdict']}")
        finally:
            for neuron in neurons.values():
                neuron.stop()
        ends = {name: neuron.text()[-6000:] for name, neuron in neurons.items()}
        if (work / "shadow.log").exists():
            ends["shadow"] = (work / "shadow.log").read_text(encoding="utf-8", errors="replace")[-12000:]
    if moved["v10"] != moved["v11"]:
        raise SystemExit("the same command changed the two copies in different ways")
    return found, {"as_it_is": as_it_is, "migration": moved["v11"], "shadow": beside, "logs": ends}


# ---- The report


def to_dict(checks: list[dict], about: dict) -> dict:
    about = {**about, "shadow_checks": judge_shadow(about["shadow"])}
    good = bool(checks) and all(check["status"] == SAME for check in [*checks, *about["shadow_checks"]])
    report = {"schema": SCHEMA, "verdict": "THE SAME" if good else "NOT THE SAME", "checks": checks, **about}
    if good and starts_not(report):
        report["logs"] = {}
    return report


def starts_not(report: dict) -> bool:
    return report["as_it_is"].startswith(AS_IT_IS)


def exit_code(report: dict) -> int:
    """Also 1 if the template starts as it is, for then the report would say something wrong."""
    return 0 if report["verdict"] == "THE SAME" and starts_not(report) else 1


def shown(value: object) -> str:
    return "nothing came" if value is None else f"`{json.dumps(value)}`"


def to_markdown(report: dict) -> str:
    sdks, moved = report["sdks"], report["migration"]
    lines = [
        "# The official subnet template, migrated, on one chain with bittensor 10 and 11",
        "",
        f"[`{REPOSITORY}`](https://github.com/{REPOSITORY}) at `{report['template']['commit']}`, migrated with one "
        f"command. Its own miner and validator ran on bittensor {sdks['v10']['bittensor']} (Python "
        f"{sdks['v10']['python']}) and on bittensor {sdks['v11']['bittensor']} (Python {sdks['v11']['python']}), "
        f"all four in one subnet of the official local chain (runtime {report['chain']['runtime']}).",
        "",
        f"**Result: {report['verdict']}.**",
        "",
        "> This is a trial that we ran on a small local chain with worthless keys. It is not a subnet that "
        "somebody operates, and the template's miner only doubles a number. It says nothing about the main "
        "network, about load, or about any other subnet's code.",
        "",
        "| What | Expected | On bittensor 10 | On bittensor 11 | |",
        "|---|---|---|---|---|",
    ]
    for check in report["checks"]:
        cells = [check["name"], *(shown(check[key]) for key in ("expected", "v10", "v11")), check["status"]]
        lines.append("| " + " | ".join(cell.replace("|", "\\|") for cell in cells) + " |")
    lines += ["", "The third miner, `silent`, never answers, so its score has to stay 0.", ""]
    if starts_not(report):
        lines.append(
            "The template does not start on bittensor 10.5.0 as it is: it uses names that bittensor 9 still had "
            f"(`{report['as_it_is']}`). So the migrated files ran on both sides. On bittensor 10 the adapter only "
            "hands out the names of the installed SDK."
        )
    else:
        lines.append(f"The template as it is, on bittensor 10.5.0, ended with: `{report['as_it_is'][:300]}`")
    lines += [
        "",
        "## The migrated validator as a shadow",
        "",
        "Then the working validator of bittensor 10 was stopped, and `migrate shadow` ran the migrated one on "
        "bittensor 11 with the same hotkey. What it would write to the chain is stopped before it leaves; the "
        "chain itself was asked how many transactions of that key it knows.",
        "",
        "| What | Expected | Found | |",
        "|---|---|---|---|",
    ]
    for check in report["shadow_checks"]:
        cells = [check["name"], shown(check["expected"]), shown(check["found"]), check["status"]]
        lines.append("| " + " | ".join(cells) + " |")
    lines += [
        "",
        "## What the command changed",
        "",
        f"`python3 -m auditor migrate apply DIR --adapter --write`: {moved['before']} findings before, "
        f"{moved['after']} after, {moved['files']} files changed. No line was changed by hand. Besides the added "
        "adapter files:",
        "",
        "```diff",
    ]
    seen = None
    for change in moved["changes"]:
        name, _, line = change.partition(": ")
        if name != seen:
            lines.append(f"# {name}")
            seen = name
        lines.append(line)
    lines.append("```")
    if moved["left"]:
        lines += [
            "",
            "Left for a person"
            + (
                ", and nothing that this miner and validator needed"
                if report["verdict"] == "THE SAME"
                else ""
            )
            + ":",
            "",
        ]
        lines += [f"- `{place}`" for place in moved["left"]]
    lines += ["", "## What ran", "", f"- chain: `{report['chain']['image']}`"]
    lines += [f"- `{name}`: SHA-256 `{digest}`" for name, digest in report.get("adapter", {}).items()]
    if report["logs"]:
        lines += ["", "## Logs"]
        for name, text in report["logs"].items():
            lines += ["", f"### {name}", "", "````", text, "````"]
    return "\n".join(lines) + "\n"


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("template", type=Path, help=f"a checkout of {REPOSITORY} at {COMMIT}")
    parser.add_argument(
        "--docker", action="store_true", help="start the official local chain, and stop it after"
    )
    parser.add_argument(
        "--network", default=NETWORK, help=f"a fresh local chain that runs (default {NETWORK})"
    )
    parser.add_argument(
        "--v10-python", required=True, help="a Python with bittensor 10.5.0 and the template's requirements"
    )
    parser.add_argument(
        "--v11-python", required=True, help="the same with bittensor 11.3 and what the adapter needs"
    )
    parser.add_argument("--report", type=Path, default=Path("template-trial"), help="folder for the report")
    args = parser.parse_args(arguments)
    check_commit(args.template)
    both = proof.prove.sides(args.v10_python, args.v11_python, own_calls=True)
    pythons = {side: str(one.interpreter) for side, one in zip(SIDES, both)}
    with tempfile.TemporaryDirectory(prefix="slra-chain-") as wallets:
        with proof.docker() if args.docker else contextlib.nullcontext():
            proof.wait_for_chain(args.network, 240)
            runtime = proof.rpc(args.network, "state_getRuntimeVersion")["specVersion"]
            proof.fill(pythons["v10"], Path(wallets), args.network)
            found, about = trial(pythons, args.template, Path(wallets), args.network)
    about |= {
        "template": {"repository": REPOSITORY, "commit": COMMIT},
        "sdks": {side: {"bittensor": one.sdk, "python": one.python} for side, one in zip(SIDES, both)},
        "chain": {"image": proof.IMAGE if args.docker else args.network, "runtime": runtime},
        "adapter": {name: proof.adapter.sha256(name) for name in proof.adapter.FILES},
    }
    report = to_dict(judge(found), about)
    args.report.mkdir(parents=True, exist_ok=True)
    text = json.dumps(report, indent=1, ensure_ascii=False) + "\n"
    (args.report / "template-trial.json").write_text(text, encoding="utf-8")
    (args.report / "template-trial.md").write_text(to_markdown(report), encoding="utf-8")
    print(to_markdown(report))
    return exit_code(report)


if __name__ == "__main__":
    raise SystemExit(main())
