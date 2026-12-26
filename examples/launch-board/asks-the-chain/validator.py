"""The way out on bittensor 11: ask the chain which version key it wants, and send that."""

import argparse

import bittensor as bt

parser = argparse.ArgumentParser()
for name, kind in (("--network", str), ("--netuid", int), ("--wallets", str), ("--name", str)):
    parser.add_argument(name, type=kind, required=True)
parser.add_argument("--weights", type=float, nargs="+", required=True)
args = parser.parse_args()

wallet = bt.Wallet(name=args.name, hotkey="default", path=args.wallets)
with bt.Subtensor(args.network) as subtensor:
    wanted = int(subtensor.query(bt.storage.SubtensorModule.WeightsVersionKey, [args.netuid]))
    intent = bt.SetWeights(
        netuid=args.netuid, uids=list(range(len(args.weights))), weights=args.weights, version_key=wanted
    )
    try:
        answer = subtensor.execute(intent, wallet)
        print("SAID", bool(answer.success), str(answer.message)[:300])
    except bt.BittensorError as error:
        print("SAID", False, f"{type(error).__name__}: {error}"[:300])
