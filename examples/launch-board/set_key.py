"""What the owner of a subnet does: ask for another version key. Only for the local test chain."""

import sys
from pathlib import Path

import bittensor as bt

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "chain-proof"))
from chain import Chain, wallet  # noqa: E402

wallets, network, key, *netuids = sys.argv[1:]
with bt.Subtensor(network) as subtensor:
    chain = object.__new__(Chain)  # its accounts are there already
    chain.subtensor, chain.wallets = subtensor, {"alice": wallet("alice", wallets)}
    chain.admin(
        "asking for another version key",
        *(
            chain.call(
                "sudo_set_weights_version_key", "AdminUtils", netuid=int(netuid), weights_version_key=int(key)
            )
            for netuid in netuids
        ),
    )
