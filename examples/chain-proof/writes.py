"""Do writes made through the adapter leave the same on a chain as those of bittensor 10?

    python3 writes.py WALLETS [--out FILE]

It needs the local chain that `chain.py` has filled. One neuron makes the same writes with
each SDK, once through `Subtensor` and once through `AsyncSubtensor`: weights, addresses and
commitments, good ones and bad ones. What a call returns and what the chain stores after it
have to be the same.

On the subnet that seals weights, eight neurons send one and the same vector: committed with a
salt and revealed by hand, or locked until a public random number appears and then revealed by
the chain itself. In the end the chain has to hold the same weights for both SDKs.

Exit 0: everything was compared and is the same, 1: something is not.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import re
import sys
import time
import types
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from common import CLIENTS, DIFFERENT, KNOWN, LOST, OPEN, ROOT, SAME, SEALED, SEALERS, SIDES, WORDS
from common import Child, Row, arguments, differences, finish, give, interpreters, load, without_ids

SIGNERS = {
    ("weights", "blocking"): ("owner", 0),
    ("weights", "async"): ("val", 3),
    ("addresses", "blocking"): ("m7", 8),
    ("addresses", "async"): ("m5", 6),
    ("commitments", "blocking"): ("m8", 9),
    ("commitments", "async"): ("m6", 7),
}
# On the sealed subnet: who commits with a salt, and who locks weights until a random number appears.
SEALING = {
    (side, client): SEALERS[4 * row + 2 * column :][:2]
    for row, side in enumerate(SIDES)
    for column, client in enumerate(CLIENTS)
}
# The same weights twice: as shares, and as the whole numbers that a salted commitment needs.
SHARES = ([0, 2, 5, 7], [0.1, 0.4, 0.3, 0.2])
WHOLE = ([0, 2, 5, 7], [16384, 65535, 49151, 32768])
SALT = [3, 141, 59, 26]
BY_CHAIN = "revealed by the chain"
LATE = "the public random number did not reach the chain in time; it comes from servers on the internet"
TOO_LATE = re.compile("bad signature|ancient birth block|outdated")
KNOWN_DIFFERENCES = {
    "an address that is none": "bittensor 10 reads addresses with the netaddr package, which 11.3 does not "
    "bring: ValueError instead of AddrFormatError",
}


# ---- One side: `writes.py write SIDE CLIENT GROUP WALLETS NETWORK`


async def settled(value):
    return await value if inspect.isawaitable(value) else value


def plain(value):
    if isinstance(value, (bytes, bytearray)):
        return {"bytes": bytes(value).hex()}
    if isinstance(value, dict):
        return {str(key): plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain(item) for item in value]
    if type(value).__name__ == "Balance":
        return {"Balance": int(value.rao), "unit": value.unit}
    return value if value is None or isinstance(value, (int, float, str, bool)) else type(value).__name__


async def shown(response) -> dict:
    """What a caller can see of an ExtrinsicResponse, without the block it landed in."""
    data = plain(response.data)
    if isinstance(data, dict) and "reveal_round" in data:  # encrypted with fresh random numbers each time
        data = {name: type(value).__name__ for name, value in data.items()}
    answer = {
        "success": response.success,
        "message": response.message,
        "error": [type(response.error).__name__, str(response.error)],
        "function": response.extrinsic_function,
        "fee": plain(response.extrinsic_fee),
        "data": data,
        "as a tuple": plain(list(response)),
    }
    receipt = response.extrinsic_receipt
    if receipt is not None:
        events = [event.get("event", event) for event in await settled(receipt.triggered_events)]
        names = [f"{event['module_id']}.{event['event_id']}" for event in events]
        hashes = [await settled(getattr(receipt, name)) for name in ("extrinsic_hash", "block_hash")]
        answer["receipt"] = {
            "is_success": await settled(receipt.is_success),
            "error": plain(await settled(receipt.error_message)),
            "fee": await settled(receipt.total_fee_amount),
            # A key's very first transaction also makes its account.
            "events": sorted(name for name in names if name != "System.NewAccount"),
            "hashes": [bool(re.fullmatch("0x[0-9a-f]{64}", text or "")) for text in hashes],
            "index": type(await settled(receipt.extrinsic_idx)).__name__,
        }
    return answer


class Writer:
    """One side with one of its clients."""

    def __init__(self, names, subtensor, wallets: str) -> None:
        self.names, self.subtensor, self.folder = names, subtensor, wallets
        self.answers: dict[str, object] = {}

    def wallet(self, name: str):
        return self.names.Wallet(name=name, hotkey="default", path=self.folder)

    async def stored(self, item: str, *params) -> object:
        """What the chain holds there, without the block it was written in."""
        module, _, item = item.rpartition(".")
        query = self.subtensor.query_module(module or "SubtensorModule", item, params=list(params))
        found = await settled(query)
        value = plain(getattr(found, "value", found))
        if isinstance(value, dict):
            value.pop("block", None)
        return value

    async def wait(self, blocks: int) -> None:
        now = await settled(self.subtensor.get_current_block())
        await settled(self.subtensor.wait_for_block(now + blocks))

    async def seen(self, result) -> object:
        """What is compared of the answer to a write."""
        return await shown(result)

    async def write(self, what: str, call, *rows: tuple, blocks: int = 2) -> None:
        """Make the call, let `blocks` go by, and read the rows it may have changed."""
        for _ in range(3):  # a block takes 0.25 s here, so a transaction can come too late in any SDK
            try:
                answer = await self.seen(await settled(call()))
            except Exception as error:
                answer = {"raised": type(error).__name__, "text": str(error)}
            await self.wait(blocks)
            if not TOO_LATE.search(json.dumps(answer)):
                break
        if rows:
            answer["on the chain"] = [await self.stored(*row) for row in rows]
        self.answers[what] = answer


async def weights(w: Writer, name: str, uid: int) -> None:
    import numpy as np

    s, me, alice, nobody = w.subtensor, w.wallet(name), w.wallet("alice"), w.wallet("nobody")
    row, second = ("Weights", OPEN, uid), ("Weights", 4096 + OPEN, uid)
    final = {"wait_for_inclusion": True, "wait_for_finalization": True}
    unseen = {"wait_for_inclusion": False, "wait_for_finalization": False}
    soon = {"wait_for_finalization": False}
    once = {"max_attempts": 1, **soon}
    half, whole = ([1, 2], [0.5, 0.5]), ([1, 2], [21845, 65535])
    missing = ([1, 99], [0.5, 0.5])

    async def put(what: str, uids, values, netuid: int = OPEN, key=me, rows=(row,), **options) -> None:
        blocks = 6 if options.get("wait_for_inclusion") is False else 2
        call = lambda: s.set_weights(key, netuid, uids, values, **{**soon, **options})  # noqa: E731
        await w.write(what, call, *rows, blocks=blocks)

    await put("shares of one", [1, 2, 3], [0.2, 0.3, 0.5])
    await put("numpy arrays", np.array([0, 4, 5]), np.array([0.1, 0.7, 0.2], dtype=np.float32))
    await put("whole numbers", [1, 2, 3, 4], [65535, 3, 0, 17])
    await put("one neuron", [7], [1.0])
    await put("numpy whole numbers", np.array([1, 2, 8], dtype=np.int32), np.array([1, 2, 3]))
    await put("very small shares", [1, 2, 3], [1e-9, 1.0, 1e-3])
    await put("only zeros", [1, 2], [0.0, 0.0])
    await put("nothing", [], [])
    await put("a neuron named twice", [1, 1], [0.5, 0.5])
    await put("more neurons than weights", [1, 2], [0.5])
    await put("a negative weight", [1, 2], [-0.5, 0.5])
    await put("a neuron that is not there", *missing)
    await put("a neuron that is not there, raising", *missing, raise_error=True, **once)
    await put("waiting until final", [3, 4], [0.5, 0.25], **final)
    await put("without waiting", [5, 6], [0.5, 0.5], **unseen)
    await put("valid for 64 blocks", *half, period=64)
    await put("valid for ever", [1, 2], [0.4, 0.6], period=None)
    await put("second mechanism", [1, 2, 5], [0.2, 0.3, 0.5], mechid=1, rows=(row, second))
    await put("a mechanism that is not there", *half, mechid=9, **once)
    await put("no attempt allowed", *half, max_attempts=0)
    await put("a subnet that is not there", *half, netuid=99, **once)
    await put("not registered", *half, key=alice)
    await put("no such key", *half, key=nobody)
    # This subnet takes weights openly, so all of these have to be refused in the same way.
    await w.write("commit shares", lambda: s.commit_weights(me, OPEN, SALT, *half, **soon))
    await w.write("commit", lambda: s.commit_weights(me, OPEN, SALT, *whole, **soon))
    await w.write(
        "commit without raising",
        lambda: s.commit_weights(me, OPEN, SALT, *whole, raise_error=False, max_attempts=1),
    )
    await w.write("reveal", lambda: s.reveal_weights(me, OPEN, *whole, SALT, **once))


async def addresses(w: Writer, name: str, uid: int) -> None:
    s = w.subtensor

    async def put(what: str, ip: str, port: int, certificate=None, key: str = name, **options) -> None:
        wallet = w.wallet(key)
        axon = types.SimpleNamespace(external_ip=ip, external_port=port, wallet=wallet)
        at = (OPEN, wallet.hotkey.ss58_address)
        call = lambda: s.serve_axon(OPEN, axon, certificate=certificate, **options)  # noqa: E731
        await w.write(what, call, ("Axons", *at), ("NeuronCertificates", *at))

    # Both sides start from an address and a certificate that none of the writes below has.
    await put("start", "9.9.9.9", 1000 + int(time.time()) % 50000, b"\x02" * 32)
    del w.answers["start"]
    await put("an address", "8.8.4.4", 9001)
    await put("the same again", "8.8.4.4", 9001)
    await put("another port", "8.8.4.4", 9002)
    await put("IPv6", "2001:4860:4860::8888", 9002)
    await put("a private address", "192.168.1.2", 9002)
    await put("this machine itself", "127.0.0.1", 9002)
    await put("this machine itself, raising", "127.0.0.1", 9002, raise_error=True)
    await put("port 0", "8.8.4.4", 0)
    await put("with a certificate", "1.1.1.1", 9005, b"\x01" * 32)
    await put("not registered", "8.8.4.4", 9001, key="alice")
    await put("an address that is none", "not an ip", 1)


async def commitments(w: Writer, name: str, uid: int) -> None:
    s, me = w.subtensor, w.wallet(name)
    row = ("Commitments.CommitmentOf", OPEN, me.hotkey.ss58_address)

    async def put(what: str, text: str, key=me, blocks: int = 2, **options) -> None:
        await w.write(what, lambda: s.set_commitment(key, OPEN, text, **options), row, blocks=blocks)
        w.answers[what]["read back"] = await settled(s.get_commitment(OPEN, uid))

    await put("a text", "hello")
    await put("JSON", '{"a": 1}')
    await put("an empty text", "")
    await put("128 bytes", "x" * 128)
    await put("129 bytes", "x" * 129)
    await put("not only ASCII", "h\u00e9llo")
    await put("a text that looks like hex", "0x1234")
    await put("not registered", "x", key=w.wallet("alice"))
    await put("not registered, raising", "x", key=w.wallet("alice"), raise_error=True)
    await put("without waiting", "later", wait_for_inclusion=False, wait_for_finalization=False, blocks=6)
    await w.write(
        "sealed for later",
        lambda: s.set_reveal_commitment(me, OPEN, "secret", blocks_until_reveal=2400, block_time=1),
        row,
    )
    # It is encrypted with fresh random numbers, for a round that depends on the time.
    hidden = w.answers["sealed for later"]["on the chain"][0]["info"]["fields"][0]["TimelockEncrypted"]
    hidden["encrypted"], hidden["reveal_round"] = (
        len(hidden["encrypted"]),
        type(hidden["reveal_round"]).__name__,
    )


async def sealed(w: Writer, salted: str, locked: str) -> None:
    """Commit the vector in both ways, then wait until the chain holds it as weights."""
    s, by_hand, by_time = w.subtensor, w.wallet(salted), w.wallet(locked)
    soon = {"wait_for_inclusion": True, "wait_for_finalization": False}
    uid = {
        name: await settled(s.get_uid_for_hotkey_on_subnet(w.wallet(name).hotkey.ss58_address, SEALED))
        for name in (salted, locked)
    }
    number = None

    async def lock():
        # For such short blocks the SDK takes a random number that is out already. So the chain has more than
        # an epoch to fetch it, and needs that when one of the public servers is down.
        nonlocal number
        response = await settled(s.set_weights(by_time, SEALED, *SHARES, block_time=0.05, **soon))
        number = (response.data or {}).get("reveal_round")
        return response

    reveal = lambda: s.reveal_weights(by_hand, SEALED, *WHOLE, SALT, max_attempts=1, **soon)  # noqa: E731
    # The chain takes a reveal from the next epoch on. So begin with a new epoch: then the first is too early.
    await settled(s.wait_for_block(await settled(s.get_next_epoch_start_block(SEALED)) + 1))
    await w.write("commit with a salt", lambda: s.commit_weights(by_hand, SEALED, SALT, *WHOLE, **soon))
    await w.write("reveal too early", reveal)
    await w.write("lock until a random number appears", lock)
    # Both are revealed in the next epoch or never. The last look is five blocks before its end.
    epoch = (await settled(s.get_subnet_hyperparameters(SEALED))).tempo
    end = await settled(s.get_next_epoch_start_block(SEALED)) + epoch - 5
    waiting, late = {salted: "revealed by hand", locked: BY_CHAIN}, False
    while waiting and await settled(s.get_current_block()) < end:
        late = number is not None and await w.stored("Drand.LastStoredRound") < number
        if salted in waiting:
            response = await settled(reveal())
            if response.success:
                w.answers["reveal with the salt"] = await shown(response)
        await w.wait(5)
        for name in list(waiting):
            if found := await w.stored("Weights", SEALED, uid[name]):
                w.answers[waiting.pop(name)] = found
    if locked in waiting and late:
        w.answers[BY_CHAIN] = LATE


async def write(side: str, client: str, group: str, wallets: str, network: str) -> None:
    names = load(side)
    subtensor = names.AsyncSubtensor(network) if client == "async" else names.Subtensor(network)
    if client == "async":
        await subtensor.initialize()
    writer = Writer(names, subtensor, wallets)
    if group == "sealed":
        await sealed(writer, *SEALING[side, client])
    else:
        part = {"weights": weights, "addresses": addresses, "commitments": commitments}[group]
        await part(writer, *SIGNERS[group, client])
    await settled(subtensor.close())
    give(writer.answers)


# ---- Both sides


def unheard(answer: object) -> bool:
    """Whether the connection failed. Then the chain said nothing, also when it failed for both sides."""
    if not isinstance(answer, dict):
        return False
    if "all" in answer:  # of several at once
        return any(map(unheard, answer["all"]))
    sys.path.insert(0, str(ROOT))
    from auditor.migrate import prove

    error = answer.get("raised") or answer.get("error")
    return prove.is_lost({"error": error[0] if isinstance(error, list) else str(error)})


def judge(
    group: str, name: str, one: object, two: object, part: str = "writes", known: dict = KNOWN_DIFFERENCES
) -> Row:
    """`one` is what bittensor 10 gave. Only the wording of an error may be another one."""
    one, two = without_ids(one), without_ids(two)
    if unheard(one) or unheard(two):
        return Row(part, group, name, LOST, one, two, "the connection failed")
    nothing = [
        who for who, answer in zip(("bittensor 10", "the adapter"), (one, two)) if answer in (None, LATE)
    ]
    if nothing:
        why = LATE if one == two == LATE else "nothing here from " + " and ".join(nothing)
        return Row(part, group, name, LOST, one, two, why)
    places = {place for place, _, _ in differences(one, two)}
    words = {"message", "error[1]", "as a tuple[1]", "text"}
    failed = isinstance(one, dict) and not one.get("success")
    if not places:
        return Row(part, group, name, SAME, one, two)
    if failed and places <= words:
        return Row(part, group, name, WORDS, one, two)
    if failed and name in known and places <= {*words, "error[0]"}:
        return Row(part, group, name, KNOWN, one, two, known[name])
    return Row(part, group, name, DIFFERENT, one, two, "at " + ", ".join(sorted(places)))


def run(pythons: dict[str, str], wallets: Path, network: str) -> list[Row]:
    script = Path(__file__).resolve()

    def start(side: str, client: str, group: str) -> Child:
        return Child(pythons[side], script, "write", side, client, group, wallets, network)

    def in_turn(group: str, client: str) -> list[dict]:
        """bittensor 10 first, then the adapter: both sign as the same neuron."""
        return [start(side, client, group).result(400) for side in SIDES]

    with ThreadPoolExecutor(len(SIGNERS)) as pool:
        waiting = {key: start(*key, "sealed") for key in SEALING}
        found = {key: pool.submit(in_turn, *key) for key in SIGNERS}
        answers = {f"{group}, {client}": future.result() for (group, client), future in found.items()}
        hidden = {key: one.result(400) for key, one in waiting.items()}
    for client in CLIENTS:
        answers[f"sealed weights, {client}"] = [
            {"revealed by hand": None, BY_CHAIN: None, **hidden[side, client]} for side in SIDES
        ]
    rows = []
    for group, (one, two) in answers.items():
        rows += [judge(group, name, one.get(name), two.get(name)) for name in dict.fromkeys([*one, *two])]
    return rows


def main() -> int:
    if sys.argv[1:2] == ["write"]:
        asyncio.run(write(*sys.argv[2:]))
        return 0
    args = arguments(__doc__).parse_args()
    return finish(run(interpreters(args), args.wallets, args.network), args.out)


if __name__ == "__main__":
    raise SystemExit(main())
