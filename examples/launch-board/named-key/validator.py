"""A validator for bittensor 10 that sends its own version with its weights, as the official template does."""

import argparse

import bittensor as bt

__version__ = "1.2.3"
major, minor, patch = (int(part) for part in __version__.split("."))
SPEC_VERSION = 1000 * major + 10 * minor + patch  # 1023

parser = argparse.ArgumentParser()
for name, kind in (("--network", str), ("--netuid", int), ("--wallets", str), ("--name", str)):
    parser.add_argument(name, type=kind, required=True)
parser.add_argument("--weights", type=float, nargs="+", required=True)
parser.add_argument("--block-time", type=float, default=12)
args = parser.parse_args()

wallet = bt.Wallet(name=args.name, hotkey="default", path=args.wallets)
with bt.Subtensor(args.network) as subtensor:
    answer = subtensor.set_weights(
        wallet=wallet,
        netuid=args.netuid,
        uids=list(range(len(args.weights))),
        weights=args.weights,
        version_key=SPEC_VERSION,
        block_time=args.block_time,
        wait_for_inclusion=True,
        wait_for_finalization=False,
    )
print("SAID", bool(answer.success), str(answer.message)[:300])
