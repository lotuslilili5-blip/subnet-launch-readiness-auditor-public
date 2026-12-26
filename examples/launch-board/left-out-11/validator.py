"""The same for bittensor 11, whose own version key is 0."""

import argparse

import bittensor as bt

parser = argparse.ArgumentParser()
for name, kind in (("--network", str), ("--netuid", int), ("--wallets", str), ("--name", str)):
    parser.add_argument(name, type=kind, required=True)
parser.add_argument("--weights", type=float, nargs="+", required=True)
args = parser.parse_args()

wallet = bt.Wallet(name=args.name, hotkey="default", path=args.wallets)
with bt.Subtensor(args.network) as subtensor:
    intent = bt.SetWeights(netuid=args.netuid, uids=list(range(len(args.weights))), weights=args.weights)
    try:
        answer = subtensor.execute(intent, wallet)
        print("SAID", bool(answer.success), str(answer.message)[:300])
    except bt.BittensorError as error:
        print("SAID", False, f"{type(error).__name__}: {error}"[:300])
