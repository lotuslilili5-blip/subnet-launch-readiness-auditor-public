"""Wire protocol of the reverse subnet."""

import typing

import bittensor as bt


class Reverse(bt.Synapse):
    """A validator asks a miner to reverse ``text``; the miner fills ``reversed_text``."""

    text: str
    reversed_text: typing.Optional[str] = None

    def deserialize(self) -> typing.Optional[str]:
        return self.reversed_text
