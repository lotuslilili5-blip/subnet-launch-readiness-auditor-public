"""Does the tool know the rule by which the chain turns validators' scores into the miners' pay? Worked out again for all.

    python3 tools/check_scores.py [--names] [REPORT.json]

`validators` works out the last payout of a subnet from the validators' scores, and says who decided it and what the
others would have paid. That is right only as long as the rule in this tool is the rule of the chain. The chain writes
down what each miner got (Incentive). So here the last payout of every subnet is worked out and compared with that. When
an update of the chain changes the rule, this check fails.

It reads the main network, one to three minutes, and needs no key and no bittensor. Exit 1: on some subnet the two differ, or
hardly any could be compared.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from auditor import scores  # noqa: E402
from auditor.chain import ChainError, node  # noqa: E402

ENOUGH = 0.9  # of the mechanisms that get a part of the miners' pay


def report(every: list[scores.Found]) -> dict:
    """Without the numbers of the subnets."""
    paid = [one for found in every for one in found.rounds if one.part]
    apart = [one.apart for one in paid if one.apart is not None]
    who = [scores.brief(found)["who"] if not found.main.single else "single" for found in every]
    return {
        "schema": "slra-score-check/1",
        "network": every[0].network,
        "block": every[0].latest,
        "subnets": len(every),
        "mechanisms": len(paid),
        "compared": len(apart),
        "same": sum(one <= scores.SAME for one in apart),
        "points": round(scores.SAME * 100),
        "largest_difference": round(max(apart, default=0), 5),
        "who_decides": {name: who.count(name) for name in ("owner", "other", "several", "single", "none")},
    }


def verdict(every: list[scores.Found], names: bool = False) -> int:
    told = report(every)
    print(f"The last payouts before block {told['block']:,} of the {told['network']} network")
    for found in every if names else ():
        for one in found.rounds:
            if one.apart is not None and one.apart > scores.SAME:
                print(f"subnet {found.netuid}, mechanism {one.mechanism}: {one.apart:.1%} of the pay differs")
    print(
        f"{told['same']} of {told['compared']}: what the tool works out from the validators' scores is what the chain "
        f"wrote down, to {told['points']} % of the miners' pay. The largest difference is "
        f"{told['largest_difference']:.2%}."
    )
    if told["compared"] < told["mechanisms"]:
        print(
            f"Not compared: {told['mechanisms'] - told['compared']}, as the chain wrote down no pay for them."
        )
    enough = told["compared"] >= ENOUGH * told["mechanisms"] and told["compared"]
    if not enough:
        print("That is too little to say anything.")
    return 0 if enough and told["same"] == told["compared"] else 1


def main(arguments: list[str]) -> int:
    every = scores.every(node(scores.HISTORY), live=node("finney"))
    for name in arguments:
        if name != "--names":
            Path(name).write_text(json.dumps(report(every), indent=2) + "\n", encoding="utf-8")
    return verdict(every, "--names" in arguments)


if __name__ == "__main__":
    try:
        raise SystemExit(main(sys.argv[1:]))
    except ChainError as error:
        print(f"Not checked to the end: {error}", file=sys.stderr)
        raise SystemExit(3) from None
