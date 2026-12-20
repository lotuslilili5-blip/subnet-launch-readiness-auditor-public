"""Reverse subnet miner, written for bittensor 10.5.0."""

import argparse
import time
import typing

import bittensor as bt

from reverse_subnet.protocol import Reverse


def get_config() -> bt.Config:
    parser = argparse.ArgumentParser(description="Reverse subnet miner")
    parser.add_argument("--netuid", type=int, default=1)
    bt.Wallet.add_args(parser)
    bt.Subtensor.add_args(parser)
    bt.Axon.add_args(parser)
    bt.logging.add_args(parser)
    return bt.Config(parser)


class Miner:
    def __init__(self, config: bt.Config):
        self.config = config
        bt.logging(config=config)
        self.wallet = bt.Wallet(config=config)
        self.subtensor = bt.Subtensor(config=config)
        self.metagraph = self.subtensor.metagraph(config.netuid)
        self.axon = bt.Axon(wallet=self.wallet, config=config)
        self.axon.attach(forward_fn=self.forward, blacklist_fn=self.blacklist, priority_fn=self.priority)
        bt.logging.info(f"Miner ready on netuid {config.netuid}")

    async def forward(self, synapse: Reverse) -> Reverse:
        synapse.reversed_text = synapse.text[::-1]
        bt.logging.debug(f"Reversed {len(synapse.text)} characters for {synapse.dendrite.hotkey}")
        return synapse

    async def blacklist(self, synapse: Reverse) -> typing.Tuple[bool, str]:
        hotkey = synapse.dendrite.hotkey
        if hotkey not in self.metagraph.hotkeys:
            return True, "Unrecognized hotkey"
        uid = self.metagraph.hotkeys.index(hotkey)
        if not self.metagraph.validator_permit[uid]:
            return True, "Hotkey has no validator permit"
        return False, "Hotkey recognized"

    async def priority(self, synapse: Reverse) -> float:
        uid = self.metagraph.hotkeys.index(synapse.dendrite.hotkey)
        return float(self.metagraph.S[uid])

    def run(self) -> None:
        self.axon.serve(netuid=self.config.netuid, subtensor=self.subtensor)
        self.axon.start()
        bt.logging.success(f"Serving on port {self.axon.port}")
        while True:
            block = self.subtensor.get_current_block()
            if block % 100 == 0:
                self.metagraph.sync(subtensor=self.subtensor)
                bt.logging.trace(f"Metagraph synced at block {block}")
            time.sleep(12)


if __name__ == "__main__":
    Miner(get_config()).run()
