"""Do subnets built on bittensor 10 behave the same on bittensor 11 with the adapter? Ask a real chain.

    python3 examples/chain-proof/run.py --docker

It needs Linux, Python 3.11 or newer, Docker, and about ten minutes. Both official SDKs are
installed into folders of their own (~/.cache/slra), and the official local chain is started in
Docker. Then everything is done twice, with bittensor 10.5.0 and with the adapter on 11.3.16:

    reads      `auditor migrate prove`: every read that the adapter offers, at one block
    raw        every storage item, constant and type of the chain, and whole blocks (raw.py)
    writes     weights, sealed weights, addresses and commitments (writes.py)
    payments   transfers, registrations, and calls that a subnet builds, signs and sends itself,
               compared to the last unit of money (payments.py)
    subnet     the example miners and validators, all in one subnet (subnet.py)
    messages   requests between miners and validators of both SDKs (interop.py)

The report says what was compared and what came of it. Exit 0: everything was compared and is
the same, but for the known differences that the report lists; 1: something is not.
"""

from __future__ import annotations

import argparse
import contextlib
import http.client
import json
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import interop
import payments
import raw
import subnet
import writes
from common import (
    DIFFERENT,
    KNOWN,
    LOST,
    NETWORK,
    OPEN,
    ROOT,
    SAME,
    SEALED,
    STATUSES,
    WORDS,
    Row,
    differences,
)

sys.path.insert(0, str(ROOT))
from auditor.migrate import adapter, prove  # noqa: E402

IMAGE = (
    "ghcr.io/raofoundation/subtensor-localnet"
    "@sha256:4615833058d65418e1cd36bab562669a6d59766c0fc35c7794e40e334d69caaf"
)
# The chain's nodes ask these servers for the public random numbers of drand, in this order.
NUMBERS = (
    "api.drand.sh",
    "api2.drand.sh",
    "api3.drand.sh",
    "drand.cloudflare.com",
    "api.drand.secureweb3.com:6875",
)
BUILDS = (
    "mainnet",
    "testnet",
    "devnet",
)  # what the chain's team builds for its three networks, always the newest
NEWEST = "https://{}/52db9ba70e0cc0f6eaf7803dd07447a1f5477735fd3f661792ba94600c84e971/public/latest"
DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}))
SCHEMA = "slra-chain-proof/1"
STATUS = {
    prove.SAME: SAME,
    prove.WORDS: WORDS,
    prove.KNOWN: KNOWN,
    prove.DIFFERENT: DIFFERENT,
    prove.GONE: LOST,
    prove.LOST: LOST,
}


# ---- The chain


def rpc(network: str, method: str, *params: object) -> object:
    """One question to the node itself, without any SDK."""
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
    request = urllib.request.Request(
        network.replace("ws", "http", 1), body, {"Content-Type": "application/json"}
    )
    with DIRECT.open(request, timeout=5) as reply:
        return json.load(reply)["result"]


def wait_for_chain(network: str, seconds: float) -> None:
    """Until the chain finalizes one block after the other."""
    end, seen = time.time() + seconds, set()
    while len(seen) < 3:
        try:
            seen.add(rpc(network, "chain_getFinalizedHead"))
        except (OSError, ValueError, KeyError) as error:
            if time.time() > end:
                raise SystemExit(f"no chain at {network}: {error}") from None
        if time.time() > end:
            raise SystemExit(f"the chain at {network} finalizes no blocks")
        time.sleep(0.5)


def answers(url: str, seconds: float = 3) -> bool:
    """Whether a whole answer comes in time. A refusal is one too."""
    try:
        with DIRECT.open(url, timeout=seconds) as reply:
            reply.read()
    except urllib.error.HTTPError:
        return True
    except (OSError, http.client.HTTPException):
        return False
    return True


def image_of(build: str | None) -> str:
    """The pinned image, or the newest one of this build, named by its hash so that the report says what ran."""
    if build is None:
        return IMAGE
    tag = f"{IMAGE.partition('@')[0]}:{build}"
    try:
        subprocess.run(["docker", "pull", "--quiet", tag], check=True, stdout=subprocess.DEVNULL)
        shown = ["docker", "image", "inspect", "--format", "{{index .RepoDigests 0}}", tag]
        return subprocess.run(shown, check=True, capture_output=True, text=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError) as error:
        raise SystemExit(f"cannot get the chain's build for {build}: {error}") from None


@contextlib.contextmanager
def docker(
    port: str = NETWORK.rpartition(":")[2], name: str = "slra-chain-proof", image: str = IMAGE
) -> Iterator[None]:
    """The official local chain, for as long as it is needed."""
    # One server that takes questions and never answers can hold the nodes up until the numbers come a minute
    # late. So such a server gets an address where nobody listens: there the nodes go on to the next at once.
    with ThreadPoolExecutor() as pool:
        there = list(pool.map(answers, map(NEWEST.format, NUMBERS)))
    silent = [server for server, one_is_there in zip(NUMBERS, there) if not one_is_there]
    if silent:
        say(f"random numbers: no answer from {', '.join(silent)}, so the chain does not wait for them")
    command = [
        "docker",
        "run",
        "--detach",
        "--rm",
        "--name",
        name,
        "--publish",
        f"127.0.0.1:{port}:9944",
        *(f"--add-host={server.partition(':')[0]}:127.0.0.1" for server in silent),
        image,
    ]
    try:
        subprocess.run(command, check=True, stdout=subprocess.DEVNULL)
    except (OSError, subprocess.CalledProcessError) as error:
        raise SystemExit(f"cannot start the local chain with Docker: {error}") from None
    try:
        yield
    finally:
        subprocess.run(["docker", "stop", "--time", "5", name], stdout=subprocess.DEVNULL)


# ---- The parts


def reads(pythons: dict[str, str], network: str) -> tuple[list[Row], dict]:
    """`migrate prove` on the subnet with everything in it, and on the one that seals its weights."""
    common = {"network": network, "v10_python": pythons["v10"], "v11_python": pythons["v11"]}
    first = prove.prove_repo(netuid=OPEN, client="both", everything=True, **common)
    second = prove.prove_repo(netuid=SEALED, client="blocking", **common)
    names = {"chain": "chain reads", "metagraph": "metagraph fields", "messages": "message headers"}
    rows = []
    for result, about in ((first, ""), (second, ", subnet with sealed weights")):
        for row in result.rows:
            if result is second and not row.client:
                continue  # what needs no chain was asked before
            client = f", {row.client}" if row.client else ""
            group = f"{names.get(row.group, 'amounts, keys, wallets, logging, helpers')}{client}{about}"
            rows.append(Row("reads", group, row.call, STATUS[row.status], row.v10, row.v11, row.why))
    return rows, {"netuid": OPEN, "block": first.block, "inputs": first.inputs}


def fill(python: str, wallets: Path, network: str) -> None:
    script = Path(__file__).resolve().parent / "chain.py"
    subprocess.run([python, str(script), str(wallets), "--network", network], check=True, stdout=sys.stderr)


def say(text: str) -> None:
    print(text, file=sys.stderr, flush=True)


# ---- The report


def summary(rows: list[Row]) -> dict[tuple[str, str], dict[str, int]]:
    counts: dict[tuple[str, str], dict[str, int]] = {}
    for row in rows:
        group = counts.setdefault((row.part, row.group), dict.fromkeys(STATUSES, 0))
        group[row.status] += 1
    return counts


def to_dict(rows: list[Row], about: dict, changes: list[str]) -> dict:
    """Every comparison by name; the answers only where they are not simply the same."""
    groups = []
    for (part, group), counts in summary(rows).items():
        mine = [row for row in rows if (row.part, row.group) == (part, group)]
        groups.append(
            {
                "part": part,
                "group": group,
                "counts": {status: count for status, count in counts.items() if count},
                "same": [row.name for row in mine if row.status == SAME],
                "other": [
                    {key: value for key, value in vars(row).items() if key not in ("part", "group")}
                    for row in mine
                    if row.status != SAME
                ],
            }
        )
    total = {status: sum(row.status == status for row in rows) for status in STATUSES}
    return {
        "schema": SCHEMA,
        **about,
        "total": len(rows),
        "counts": total,
        "changes": changes,
        "groups": groups,
    }


PARTS = {
    "reads": "Reads",
    "raw": "Raw reads",
    "writes": "Writes",
    "payments": "Payments",
    "subnet": "Subnet",
    "messages": "Messages",
}


def verdict(counts: dict[str, int]) -> str:
    if counts[DIFFERENT]:
        return "DIFFERENT"
    return "NOT EVERYTHING WAS COMPARED" if counts[LOST] else "THE SAME"


def to_markdown(report: dict) -> str:
    counts, sdks = report["counts"], report["sdks"]
    lines = [
        "# bittensor 10 and the adapter on bittensor 11, on one chain",
        "",
        f"bittensor {sdks['v10']['bittensor']} (Python {sdks['v10']['python']}) against the adapter on bittensor "
        f"{sdks['v11']['bittensor']} (Python {sdks['v11']['python']}), on the official local chain "
        f"(runtime {report['chain']['runtime']}).",
        "",
        f"**Result: {verdict(counts)}.** {report['total']:,} comparisons: {counts[SAME]:,} the same, "
        f"{counts[WORDS]} the same error in other words, {counts[KNOWN]} with a known difference (listed below), "
        f"{counts[DIFFERENT]} different, {counts[LOST]} not compared.",
        "",
        "> Made by `python3 examples/chain-proof/run.py --docker`. It shows what these calls do on a small test "
        "chain. It does not run the code of any subnet but the example's, and says nothing about calls that "
        "`chain-proof.json` does not list.",
        "",
        "| Part | What | Compared | Same | Same error, other words | Known difference | Different | Not compared |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for group in report["groups"]:
        found = [group["counts"].get(status, 0) for status in STATUSES]
        cells = [PARTS[group["part"]], group["group"], sum(found) - found[-1], *found]
        lines.append("| " + " | ".join(map(str, cells)) + " |")
    lines += [
        "",
        "## The example subnet",
        "",
        "`examples/v10-subnet` was copied and migrated with one command, `python3 -m auditor migrate apply DIR "
        "--adapter --write`. It added the two adapter files and changed these lines:",
        "",
        "```diff",
    ]
    seen = None
    for change in report["changes"]:
        name, _, line = change.partition(": ")
        if name != seen:
            lines.append(f"# {name}")
            seen = name
        lines.append(line)
    lines += [
        "```",
        "",
        "One miner and one validator ran on each SDK, all four in one subnet with a third miner that never "
        "answers. Both validators asked every miner.",
    ]
    if not any(group["other"] for group in report["groups"] if group["part"] == "subnet"):
        lines[-1] += (
            " They came to the same scores and left the same weights on the chain, and miners on either SDK "
            "answered validators on either SDK."
        )
    for status, title, note in (
        (DIFFERENT, "Different", ""),
        (LOST, "Not compared", ""),
        (KNOWN, "Known differences", ""),
        (WORDS, "The same error in other words", "The class of the error is the same."),
    ):
        rows = [(group["group"], row) for group in report["groups"] for row in group["other"]]
        rows = [(group, row) for group, row in rows if row["status"] == status]
        if not rows:
            continue
        lines += ["", f"## {title} ({len(rows)})", "", *([note, ""] if note else [])]
        for group, row in rows:
            lines.append(f"- `{row['name']}` ({group})" + (f": {row['why']}" if row["why"] else ""))
            if status in (DIFFERENT, WORDS):
                _place, one, two = next(differences(row["v10"], row["v11"]), ("", None, None))
                lines.append(f"  - bittensor 10: `{str(one)[:200]}`")
                lines.append(f"  - the adapter: `{str(two)[:200]}`")
    lines += ["", "## What ran", ""]
    lines.append(f"- chain: `{report['chain']['image']}`")
    lines += [f"- `{name}`: SHA-256 `{digest}`" for name, digest in report["adapter"].items()]
    return "\n".join(lines) + "\n"


def exit_code(rows: list[Row], late_numbers: bool) -> int:
    """`late_numbers`: accept weights that wait for a random number which came too late for both sides."""
    accepted = {writes.LATE} if late_numbers else set()
    bad = [row for row in rows if row.status == DIFFERENT or row.status == LOST and row.why not in accepted]
    return 1 if bad or not rows else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument(
        "--docker", action="store_true", help="start the official local chain, and stop it after"
    )
    parser.add_argument(
        "--build",
        choices=BUILDS,
        help="with --docker: the newest build of the chain for this network, not the pinned one",
    )
    parser.add_argument(
        "--network", default=NETWORK, help=f"a fresh local chain that runs (default {NETWORK})"
    )
    parser.add_argument("--v10-python", help="a Python with bittensor 10.5.0 (default: made in the cache)")
    parser.add_argument("--v11-python", help="a Python with bittensor 11.3 and the adapter's needs")
    parser.add_argument("--cache", type=Path, help="where the two SDKs are kept (default ~/.cache/slra)")
    parser.add_argument("--report", type=Path, default=Path("chain-proof"), help="folder for the report")
    parser.add_argument(
        "--no-random-numbers",
        action="store_true",
        help="do not fail when the chain gets the public random numbers late or, without internet, never: "
        "then it cannot reveal weights by itself, and the report says so",
    )
    parser.add_argument(
        "--stop-early", action="store_true", help="end after the first part in which something is different"
    )
    args = parser.parse_args()
    started = time.time()

    def done(what: str, rows: list[Row] = ()) -> None:
        bad = sum(row.status in (DIFFERENT, LOST) for row in rows)
        found = f", {len(rows)} comparisons, {bad} not the same or not compared" if rows else ""
        say(f"[{time.time() - started:4.0f} s] {what}{found}")

    v10, v11 = prove.sides(args.v10_python, args.v11_python, args.cache, own_calls=True)
    pythons = {"v10": str(v10.interpreter), "v11": str(v11.interpreter)}
    done("both SDKs are there")
    image = image_of(args.build) if args.docker else args.network
    with tempfile.TemporaryDirectory(prefix="slra-chain-") as wallets, ThreadPoolExecutor(3) as pool:
        messages = pool.submit(interop.run, pythons)
        with docker(image=image) if args.docker else contextlib.nullcontext():
            wait_for_chain(args.network, 240)
            runtime = rpc(args.network, "state_getRuntimeVersion")["specVersion"]
            done(f"the chain runs (runtime {runtime})")
            fill(pythons["v10"], Path(wallets), args.network)
            done("the chain is filled")
            rows, asked = reads(pythons, args.network)
            done("reads", rows)
            changes = []
            if not (args.stop_early and any(row.status == DIFFERENT for row in rows)):
                written = pool.submit(writes.run, pythons, Path(wallets), args.network)
                example, changes = subnet.run(pythons, Path(wallets), args.network)
                done("the example subnet", example)
                paid = payments.run(pythons, Path(wallets), args.network)
                done("payments", paid)
                done("writes", written.result())
                everything = raw.run(pythons, args.network)  # now there are blocks with writes in them
                done("raw reads", everything)
                rows += [*everything, *written.result(), *paid, *example]
            rows += messages.result()
            done("messages", messages.result())
    about = {
        "sdks": {
            side: {"bittensor": one.sdk, "python": one.python} for side, one in (("v10", v10), ("v11", v11))
        },
        "chain": {"image": image, "runtime": runtime, **asked},
        "adapter": {name: adapter.sha256(name) for name in adapter.FILES},
    }
    report = to_dict(rows, about, changes)
    args.report.mkdir(parents=True, exist_ok=True)
    (args.report / "chain-proof.json").write_text(
        json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    (args.report / "chain-proof.md").write_text(to_markdown(report), encoding="utf-8")
    print(to_markdown(report))
    return exit_code(rows, late_numbers=args.no_random_numbers)


if __name__ == "__main__":
    raise SystemExit(main())
