"""Replay the repository's why command from recorded public RPC results.

With ``--ask-the-chain`` it needs a network: it asks a public node for every recorded reply once more.
"""

import argparse
import gzip
import hashlib
import io
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
CASES = (
    (
        "105 237 --from 9839882 --to 9847082",
        "c1af76fb30ac70594e9734dce9231ba48b84f168483d6cfde24480f293a4b3aa",
    ),
    ("68 14 --from 9835959 --to 9836319", "61d3b39470b09c1470562be1b33d25744b3496952ed1559f9966772690607ce7"),
)


def deny_network(event, args):
    if event.startswith("socket."):
        raise PermissionError(f"offline replay blocked {event}")


def query(method, params):
    # Storage keys can come from sets. The decoder looks up each result by
    # key, while a list of block hashes must stay in its requested order.
    if method == "state_queryStorageAt":
        keys, block = params
        return method, block, tuple(sorted(keys))
    return method, json.dumps(params)


def recorded(number, checksum):
    path = HERE / f"sn{number}.json.gz"
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != checksum:
        raise ValueError(f"{path.name}: checksum mismatch")
    return json.loads(gzip.decompress(raw))


def recording(number, checksum):
    replies = {query(method, params): result for method, params, result in recorded(number, checksum)}

    def ask(method, params):
        try:
            return replies[query(method, params)]
        except KeyError:
            raise RuntimeError(f"no recorded reply for {method} in sn{number}.json.gz") from None

    return ask


def invoke(why, args):
    output = io.StringIO()
    with redirect_stdout(output), redirect_stderr(io.StringIO()):
        if why.main(args):
            raise RuntimeError(f"why {' '.join(args)} failed")
    return output.getvalue()


def evidence(why, data):
    # The normal Markdown report omits the table if both amounts are zero.
    # Show the corresponding fields from the command's JSON output verbatim.
    lines = ["## Registration and pay from `why --json`", ""]
    for key in ("then", "now"):
        side = data[key]
        fields = {k: side[k] for k in ("block", "uid", "place_taken_in_block", "rao_of_alpha")}
        lines.append(f"- {key}: `{json.dumps(fields)}`")
    decision = {k: data[k] for k in ("same_place", "part_by_the_scores", "scores")}
    lines.append(f"- attribution: `{json.dumps(decision)}`")
    if not data["same_place"]:
        lines += ["", why.NOT_ONE_PLACE]
    return "\n".join(lines) + "\n"


def plain(result):
    # A node does not promise the order of the keys in a reply.
    if isinstance(result, list):
        return [
            {**one, "changes": sorted(one["changes"])} if isinstance(one, dict) else one for one in result
        ]
    return result


def ask_the_chain(why):
    """Ask the public archive for every recorded reply once more, and say how many are the same."""
    ask = why.node(why.HISTORY)
    differs = 0
    for command, checksum in CASES:
        number = command.split()[0]
        rows = recorded(number, checksum)
        with ThreadPoolExecutor(16) as pool:  # node() puts what several threads ask into few requests
            try:
                now = list(pool.map(lambda row: ask(row[0], row[1]), rows))
            except why.ChainError as error:
                raise RuntimeError(error) from None
        others = [row for row, answer in zip(rows, now) if plain(row[2]) != plain(answer)]
        same = len(rows) - len(others)
        print(
            f"Subnet {number}: {same} of {len(rows)} recorded replies are what the public archive answers now."
        )
        for method, params, _ in others:
            print(f"  another answer: {method} {json.dumps(params)[:200]}")
        differs += len(others)
    return 1 if differs else 0


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Work out two real reports of `why` from recorded answers of the chain."
    )
    parser.add_argument(
        "--ask-the-chain",
        action="store_true",
        help="instead, ask a public node for every recorded answer once more and compare (needs a network)",
    )
    again = parser.parse_args(argv).ask_the_chain
    if not again:
        sys.addaudithook(deny_network)
    sys.path.insert(0, str(HERE.parents[1]))
    from auditor import why

    if again:
        return ask_the_chain(why)
    reports = []
    for command, checksum in CASES:
        args = command.split()
        ask = recording(args[0], checksum)
        with patch.object(why, "node", return_value=ask):
            reports.append(invoke(why, args))
            if args[0] == "68":
                reports.append(evidence(why, json.loads(invoke(why, [*args, "--json"]))))
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")  # on Windows a pipe or a file may lack the arrow
    print("\n".join(reports), end="")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, RuntimeError) as error:
        sys.exit(f"Replay failed: {error}")
