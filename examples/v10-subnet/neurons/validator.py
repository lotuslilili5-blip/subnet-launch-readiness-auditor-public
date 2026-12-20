"""Reverse subnet validator, written for bittensor 10.5.0."""

import argparse
import asyncio
import random
import string

import bittensor as bt

from reverse_subnet.protocol import Reverse


def get_config() -> bt.Config:
    parser = argparse.ArgumentParser(description="Reverse subnet validator")
    parser.add_argument("--netuid", type=int, default=1)
    parser.add_argument("--sample-size", type=int, default=16)
    bt.Wallet.add_args(parser)
    bt.Subtensor.add_args(parser)
    bt.logging.add_args(parser)
    return bt.Config(parser)


def random_text(length: int = 32) -> str:
    return "".join(random.choice(string.ascii_letters) for _ in range(length))


def reward(text: str, reply: object) -> float:
    """1 for an exact reversal, 0 otherwise."""
    return 1.0 if reply == text[::-1] else 0.0


async def run(config: bt.Config) -> None:
    bt.logging(config=config)
    wallet = bt.Wallet(config=config)
    dendrite = bt.Dendrite(wallet=wallet)
    scores: dict[int, float] = {}
    async with bt.AsyncSubtensor(network=config.subtensor.network) as subtensor:
        metagraph = await subtensor.metagraph(config.netuid)
        while True:
            serving = [uid for uid in metagraph.uids.tolist() if metagraph.axons[uid].is_serving]
            uids = random.sample(serving, min(config.sample_size, len(serving)))
            text = random_text()
            replies = await dendrite(
                axons=[metagraph.axons[uid] for uid in uids],
                synapse=Reverse(text=text),
                deserialize=True,
                timeout=12,
            )
            for uid, reply in zip(uids, replies):
                scores[uid] = 0.9 * scores.get(uid, 0.0) + 0.1 * reward(text, reply)
            bt.logging.info(f"Updated scores: {scores}", prefix="validator")
            if scores:
                success, message = await subtensor.set_weights(
                    wallet=wallet,
                    netuid=config.netuid,
                    uids=list(scores),
                    weights=list(scores.values()),
                    wait_for_inclusion=True,
                )
                if not success:
                    bt.logging.error(f"set_weights failed: {message}")
            await asyncio.sleep(60)
            metagraph = await subtensor.metagraph(config.netuid)


if __name__ == "__main__":
    asyncio.run(run(get_config()))
