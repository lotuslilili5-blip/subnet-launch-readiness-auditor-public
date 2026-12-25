"""Tests as a subnet team writes them for bittensor 10: scoring, and a real request to a real axon.

They know nothing of the migration. `run.py` beside this folder puts them into the example subnet.
"""

import asyncio
import socket
import types

import bittensor as bt
import pytest

from neurons.miner import Miner
from neurons.validator import random_text, reward
from reverse_subnet.protocol import Reverse


def new_wallet(folder, name):
    wallet = bt.Wallet(name=name, hotkey="default", path=str(folder))
    wallet.create_new_coldkey(use_password=False, overwrite=True, suppress=True)
    wallet.create_new_hotkey(use_password=False, overwrite=True, suppress=True)
    return wallet


@pytest.fixture
def validator(tmp_path):
    return new_wallet(tmp_path, "validator")


@pytest.fixture
def miner(tmp_path, validator):
    """The subnet's miner, serving on this computer. Its metagraph is made up: no chain is needed."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    miner = Miner.__new__(Miner)
    miner.wallet = new_wallet(tmp_path, "miner")
    miner.metagraph = types.SimpleNamespace(
        hotkeys=[validator.hotkey.ss58_address], validator_permit=[True], S=[1.0]
    )
    miner.axon = bt.Axon(wallet=miner.wallet, port=port, ip="127.0.0.1", external_ip="127.0.0.1")
    miner.axon.attach(forward_fn=miner.forward, blacklist_fn=miner.blacklist, priority_fn=miner.priority)
    miner.axon.start()
    yield miner
    miner.axon.stop()


def ask(wallet, miner, text):
    async def request():
        async with bt.Dendrite(wallet=wallet) as dendrite:
            return await dendrite.forward(
                axons=[miner.axon.info()], synapse=Reverse(text=text), deserialize=False, timeout=12
            )

    return asyncio.run(request())[0]


def test_only_the_exact_reversal_earns():
    assert reward("abc", "cba") == 1.0
    assert reward("abc", "abc") == 0.0
    assert reward("abc", None) == 0.0


def test_the_texts_differ():
    assert random_text() != random_text()
    assert len(random_text(8)) == 8


def test_the_protocol_keeps_its_fields():
    synapse = Reverse(text="abc")
    assert synapse.name == "Reverse"
    assert synapse.deserialize() is None
    assert Reverse(**synapse.model_dump()).text == "abc"


def test_a_validator_gets_its_answer(validator, miner):
    answer = ask(validator, miner, "bittensor")
    assert answer.dendrite.status_code == 200
    assert answer.reversed_text == "rosnettib"
    assert answer.axon.hotkey == miner.wallet.hotkey.ss58_address


def test_a_stranger_is_refused(tmp_path, miner):
    answer = ask(new_wallet(tmp_path, "stranger"), miner, "bittensor")
    assert answer.dendrite.status_code == 403
    assert "Unrecognized hotkey" in answer.dendrite.status_message
    assert answer.reversed_text is None


def test_a_validator_without_a_permit_is_refused(validator, miner):
    miner.metagraph.validator_permit = [False]
    assert ask(validator, miner, "bittensor").dendrite.status_code == 403


def test_rao_and_tao():
    assert bt.Balance.from_tao(1.5).rao == 1_500_000_000
    assert float(bt.Balance.from_rao(1)) == 1e-9
