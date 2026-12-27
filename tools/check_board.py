"""Hold the board's own reading of the chain against bittensor 11's: python tools/check_board.py [REPORT.json]

auditor/chain.py reads a subnet's settings without bittensor. Here every subnet of the main network is read both
ways at one block, and every value has to be the same. It needs bittensor 11, reads only, and has no keys.
"""

from __future__ import annotations

import json
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import bittensor as bt

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from auditor.chain import AT_ONCE, _FLAGS, _ITEMS, ChainError, node, plain, read_subnet  # noqa: E402


def patient(ask, minutes: int = 6):
    """A public node lets nobody ask this much at once, so wait a minute whenever it says so."""

    def asked(method: str, params: list) -> object:
        for _ in range(minutes):
            try:
                return ask(method, params)
            except ChainError as error:
                print(f"waiting a minute: {error}", file=sys.stderr, flush=True)
                time.sleep(60)
        return ask(method, params)

    return asked


def ours(block_hash: str, netuids: list[int]) -> dict[int, dict]:
    ask = patient(node("finney"))
    said = {name: ask(name, [block_hash]) for name in ("chain_getHeader", "state_getRuntimeVersion")}
    said["chain_getFinalizedHead"] = block_hash

    def at_this_block(method: str, params: list) -> object:
        return said[method] if method in said else ask(method, params)

    with ThreadPoolExecutor(AT_ONCE) as pool:  # what is asked at the same time goes out together
        found = list(pool.map(lambda netuid: read_subnet(at_this_block, netuid), netuids))
    return {
        one.netuid: one.to_dict()
        | {"announced": dict(one.announced), "split": list(one.split) if one.split else None}
        for one in found
    }


def theirs(chain: bt.Subtensor, block: int, netuids: list[int]) -> dict[int, dict]:
    pallet = bt.storage.SubtensorModule
    found: dict[int, dict] = {netuid: {} for netuid in netuids}
    every = [[netuid] for netuid in netuids]
    for field, item in _ITEMS.items():
        values = chain.query_batch(getattr(pallet, item.name), every, block=block)
        for netuid, value in zip(netuids, values, strict=True):
            if field == "recycles":  # a name there, and a number on the chain
                value = value == "Recycle"
            found[netuid][field] = bool(value) if field in _FLAGS else value if value is None else int(value)
    noted = chain.query_batch(pallet.MinerBurned, every, block=block)
    splits = chain.query_batch(pallet.SubnetEmissionWeights, every, block=block)
    for netuid, share, parts in zip(netuids, noted, splits, strict=True):
        found[netuid]["withheld"] = min(1.0, round(int(share["bits"]) / 2**32, 4)) if share else 0.0
        # the root network has none, and bittensor names the usual one for it, and for a subnet that is not there
        there = netuid and found[netuid]["exists"] and parts
        found[netuid]["split"] = [round(int(one) / (2**64 - 1), 4) for one in parts] if there else None
    identities = chain.query_batch(pallet.SubnetIdentitiesV3, every, block=block)
    for netuid, identity in zip(netuids, identities, strict=True):
        found[netuid]["name"] = plain(text(identity["subnet_name"])) if identity else ""
        found[netuid]["repository"] = plain(text(identity["github_repo"])) if identity else ""
        served = chain.query_map(pallet.Axons, [netuid], block=block)
        found[netuid]["announced"] = dict(Counter(int(axon["version"]) for _hotkey, axon in served))
    return found


def text(value: object) -> str:
    return value if isinstance(value, str) else bytes(value).decode("utf-8", "replace")


def main(report: str | None) -> int:
    with bt.Subtensor("finney") as chain:
        block = int(chain.finalized_block)
        block_hash = str(patient(node("finney"))("chain_getBlockHash", [block]))
        there = {
            int(netuid)
            for netuid, _ in chain.query_map(bt.storage.SubtensorModule.NetworksAdded, block=block)
        }
        netuids = [*sorted(there), max(there) + 1]  # and one that is not there
        official = theirs(chain, block, netuids)
        runtime = int(chain.spec_version)
    own = ours(block_hash, netuids)
    fields = [*_ITEMS, "withheld", "split", "name", "repository", "announced"]
    different = [
        {"netuid": netuid, "field": field, "board": own[netuid][field], "bittensor": official[netuid][field]}
        for netuid in netuids
        for field in fields
        if own[netuid][field] != official[netuid][field]
    ]
    told = {
        "schema": "slra-board-check/1",
        "network": "finney",
        "block": block,
        "runtime": runtime,
        "bittensor": bt.__version__,
        "subnets": len(there),
        "fields": len(fields),
        "values": len(netuids) * len(fields),
        "different": different,
    }
    if report:
        Path(report).write_text(json.dumps(told, indent=2) + "\n", encoding="utf-8")
    for one in different[:20]:
        print(
            f"DIFFERENT: subnet {one['netuid']} {one['field']}: {one['board']!r}, bittensor {one['bittensor']!r}"
        )
    print(
        f"{told['values']:,} values of {told['subnets']} subnets at block {block:,} (runtime {runtime}): "
        f"{len(different)} different from bittensor {bt.__version__}"
    )
    return 1 if different else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1] if len(sys.argv) > 1 else None))
