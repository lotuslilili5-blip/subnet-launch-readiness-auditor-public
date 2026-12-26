"""Does money move in the same way through the adapter as with bittensor 10?

    python3 payments.py WALLETS [--out FILE]

It needs the local chain that `chain.py` has filled. There each SDK has accounts of its own for
each of its two clients, `Subtensor` and `AsyncSubtensor`, and all of them begin with the same
money. Then each makes the same payments in the same order:

    transfers       `transfer`: good ones, refused ones, all of the money, with and without waiting
    registrations   `register`, `burned_register`, `register_limit` and `root_register`, at prices
                    that never change
    own calls       what a subnet builds, signs and sends itself: `compose_call`,
                    `sign_and_send_extrinsic`, `substrate.create_signed_extrinsic`, and the receipt
    grouped client  the same calls through `SubtensorApi`

What a call returns, where the chain says the money went, and what the accounts hold after it
have to be the same, to the last unit of money.

Exit 0: everything was compared and is the same, 1: something is not.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from common import CLIENTS, FIXED, OPEN, PRICE, PRICED, SIDES, Child, Row, account
from common import arguments, finish, give, interpreters, load
from writes import Writer, judge, plain, settled, shown

# The events of these say where money went. The others are compared by name only: they tell of numbers
# of neurons and prices of a pool, which change from one payment to the next, whoever makes it.
MONEY = ("Balances", "System", "TransactionPayment")
ADDRESS = re.compile(r"\b5[1-9A-HJ-NP-Za-km-z]{47}\b")
NUMBER = re.compile(r"(?<=Subscription )0x[0-9a-f]+")  # the node's own, another one each time
UNSEEN = {"wait_for_inclusion": False, "wait_for_finalization": False}
IN_A_BLOCK = {"wait_for_inclusion": True, "wait_for_finalization": False}  # a second faster than until final
FINAL = {"wait_for_inclusion": True, "wait_for_finalization": True}
TAO = 10**9
KNOWN_DIFFERENCES: dict[str, str] = {}


# ---- One side: `payments.py pay SIDE CLIENT GROUP WALLETS NETWORK`


class Payer(Writer):
    """One side with one of its clients, and the accounts that nobody else uses."""

    def __init__(self, names, subtensor, wallets: str, side: str, client: str, group: str) -> None:
        super().__init__(names, subtensor, wallets)
        self.side, self.client, self.group = side, client, group
        self.people: dict[str, str] = {}

    def known(self, name: str, key) -> str:
        """From now on the answers show `name` where this key's address was."""
        self.people[key.ss58_address] = name
        self.people["0x" + bytes(key.public_key).hex()] = name
        return key.ss58_address

    def purse(self, role: str):
        """The wallet of that role on this side, with this client."""
        wallet = self.wallet(account(role, self.side, self.client))
        self.known(f"<{role}>", wallet.coldkeypub)
        self.known(f"<{role}'s hotkey>", wallet.hotkey)
        return wallet

    def somebody(self, name: str) -> str:
        """An address that nobody has paid to before."""
        uri = f"//{self.side}//{self.client}//{self.group}//{name}"
        return self.known(f"<{name}>", self.names.Keypair.create_from_uri(uri))

    def named(self, value: object) -> object:
        """The answers of both sides are the same only if names stand for their addresses."""
        text = json.dumps(value)
        for address, name in self.people.items():
            text = text.replace(address, name)
        return json.loads(NUMBER.sub("<number>", ADDRESS.sub("<somebody>", text)))

    async def seen(self, result: object) -> object:
        if isinstance(result, list):
            return {"all": [await self.seen(one) for one in result]}
        if hasattr(result, "extrinsic_receipt"):  # an ExtrinsicResponse
            answer = await shown(result)
            answer["data"] = self.about(result.data)
            # A caller that must not pay twice looks whether anything was signed.
            answer["signed"] = result.extrinsic is not None
            answer["transfer fee"] = plain(result.transaction_tao_fee)
            if result.extrinsic_receipt is not None:
                answer["receipt"] = await self.receipt(result.extrinsic_receipt)
            return answer
        if hasattr(result, "triggered_events"):
            return await self.receipt(result)
        if hasattr(result, "call_hash"):  # a composed call: both sides pay to the same address in it
            return {
                "value": plain(result.value),
                "bytes": str(result.data),
                "hash": bytes(result.call_hash).hex(),
            }
        return plain(result)

    def about(self, data: object) -> object:
        """What came of a registration, without the neuron's number: each neuron has another one."""
        found = plain(data)
        if isinstance(found, dict) and "neuron" in found:
            neuron = data["neuron"]
            found["neuron"] = {
                name: plain(getattr(neuron, name)) for name in ("netuid", "hotkey", "coldkey", "is_null")
            }
        if isinstance(found, dict) and "uid" in found:
            found["uid"] = type(found["uid"]).__name__
        return found

    async def receipt(self, receipt) -> dict:
        """What a payment left in its block, as the receipt tells it."""
        if receipt.block_hash is None:
            return {"hash": bool(re.fullmatch("0x[0-9a-f]{64}", receipt.extrinsic_hash)), "block": None}
        events = []
        for event in await settled(receipt.triggered_events):
            event = event.get("event", event)
            name = f"{event['module_id']}.{event['event_id']}"
            events.append([name, plain(event["attributes"]) if event["module_id"] in MONEY else None])
        number = await settled(self.subtensor.substrate.get_block_number(receipt.block_hash))
        place = f"{number}-{await settled(receipt.extrinsic_idx)}"
        return {
            "is_success": await settled(receipt.is_success),
            "error": plain(await settled(receipt.error_message)),
            "fee": await settled(receipt.total_fee_amount),
            "finalized": receipt.finalized,
            "hash": bool(re.fullmatch("0x[0-9a-f]{64}", receipt.extrinsic_hash)),
            "identifier": await settled(receipt.get_extrinsic_identifier()) == place,
            "events": sorted(self.named(events), key=json.dumps),
        }

    async def ask(self, what: str, call) -> None:
        """Something that leaves the chain as it is."""
        try:
            answer = await self.seen(await settled(call()))
        except Exception as error:
            answer = {"raised": type(error).__name__, "text": str(error)}
        self.answers[what] = answer if isinstance(answer, dict) else {"answer": answer}

    async def pay(self, what: str, call, *people: str, rows: tuple = (), blocks: int = 2) -> None:
        """Make the payment, then look into the accounts of these people."""
        await self.write(what, call, *(("System.Account", one) for one in people), *rows, blocks=blocks)


def soon_or_late(answer: dict) -> dict:
    """bittensor 10 looks at the balance right after sending, when the block may be there or not.

    So the balance before the payment and the one that it left on the chain are both right, and no other.
    """
    amounts, there = answer.get("data"), answer.get("on the chain")
    if not isinstance(amounts, dict) or not amounts.get("balance_after") or not there:
        return answer
    right = (amounts["balance_before"]["Balance"], there[0]["data"]["free"])
    if amounts["balance_after"]["Balance"] not in right:
        return answer
    return {**answer, "data": {**amounts, "balance_after": "before or after the payment"}}


async def transfers(w: Payer) -> None:
    s, tao, rao = w.subtensor, w.names.Balance.from_tao, w.names.Balance.from_rao
    payer, saver, closer = w.purse("payer"), w.purse("saver"), w.purse("closer")
    first, second, third, last = (w.somebody(name) for name in ("first", "second", "third", "last"))
    key = w.names.Keypair(ss58_address=second)

    async def fee(what: str, amount, **options) -> None:
        await w.ask(f"the fee for {what}", lambda: s.get_transfer_fee(payer, first, amount, **options))

    async def pay(what: str, to: str, amount, wallet=payer, look: str = "", blocks: int = 2, **options):
        mine = wallet.coldkeypub.ss58_address
        call = lambda: s.transfer(wallet, to, amount, **options)  # noqa: E731
        await w.pay(what, call, mine, look or to, blocks=blocks)
        if options.get("wait_for_inclusion") is False:
            w.answers[what] = soon_or_late(w.answers[what])

    async def most(wallet, to: str, **options):
        """What bittensor 10 takes for the most that this account can send."""
        there = await settled(s.get_balance(wallet.coldkeypub.ss58_address))
        price = await settled(s.get_transfer_fee(wallet, to, there, **options))
        least = await settled(s.get_existential_deposit()) if options.get("keep_alive", True) else rao(0)
        return there - price - least

    await fee("one TAO", tao(1))
    await fee("a very small amount", rao(1))
    await fee("one TAO that may close the account", tao(1), keep_alive=False)
    await fee("all of the money", None)
    await fee("an amount as a plain number", 1.0)

    await pay("one TAO", first, tao(1))
    await pay("one more to the same address", first, tao(1))
    await pay("to a public key", "0x" + bytes(key.public_key).hex(), tao(2.5), look=second)
    await pay("to itself", payer.coldkeypub.ss58_address, tao(1))
    await pay("waiting until final", first, tao(0.123456789), **FINAL)
    await pay("without waiting", first, tao(1), blocks=8, **UNSEEN)
    await pay("valid for 64 blocks", first, tao(1), period=64)
    await pay("valid for ever", first, tao(1), period=None)
    await pay("one that may close the account and does not", first, tao(1), keep_alive=False)
    await pay("all of it, but with an amount", first, tao(3), transfer_all=True)

    await pay("more than there is", first, tao(5000))
    await pay("more than there is, raising", first, tao(5000), raise_error=True)
    await pay("less than an account needs to exist", third, rao(1))
    await pay("less than an account needs, raising", third, rao(1), raise_error=True)
    await pay("less than an account needs, without waiting", third, rao(1), blocks=8, **UNSEEN)
    await pay("to an address that is none", "nobody", tao(1), look=first)
    await pay("without an amount", first, None)
    await pay("an amount as a plain number", first, 1.0)
    await pay("a negative amount", first, tao(-1))
    await pay("an amount of nothing", first, tao(0))
    await pay("in the money of a subnet", first, tao(1, 5))
    await w.ask("without a key", lambda: s.transfer(w.wallet("nobody"), first, tao(1)))

    await pay("a little more than it can send", last, await most(saver, last) + rao(1), saver)
    await pay("the most it can send", last, await most(saver, last), saver)
    await pay("with nothing left to send", last, tao(1), saver)
    await pay("all of it, keeping the account", last, None, closer, transfer_all=True)
    await pay("all of it, from what is left", last, None, closer, transfer_all=True, keep_alive=False)
    leaver = w.purse("leaver")
    await pay("all of it, closing the account", last, None, leaver, transfer_all=True, keep_alive=False)
    await pay("from a closed account", last, tao(1), leaver)


async def registrations(w: Payer) -> None:
    s, rao = w.subtensor, w.names.Balance.from_rao
    joiner, limited, third, fourth, poor = map(w.purse, ("joiner", "limited", "third", "fourth", "poor"))
    price = rao(PRICE)

    async def join(what: str, call, wallet, *given, netuid=PRICED, blocks=2, waits=IN_A_BLOCK, **options):
        hotkey = wallet.hotkey.ss58_address
        rows = (("Owner", hotkey), ("IsNetworkMember", hotkey, netuid))
        payment = lambda: call(wallet, *given, **waits, **options)  # noqa: E731
        await w.pay(what, payment, wallet.coldkeypub.ss58_address, rows=rows, blocks=blocks)

    await w.ask("the price", lambda: s.recycle(PRICED))
    await w.ask("the price of the root network", lambda: s.recycle(0))
    await join("a neuron", s.burned_register, joiner, PRICED, waits={})
    await join("the same again", s.burned_register, joiner, PRICED)
    await join("the same with a limit", s.register_limit, joiner, PRICED, price)
    await join("a limit below the price", s.register_limit, limited, PRICED, price - rao(1))
    await join(
        "a limit below the price, raising",
        s.register_limit,
        limited,
        PRICED,
        price - rao(1),
        raise_error=True,
    )
    await join("a limit as a plain number", s.register_limit, limited, PRICED, 1.0)
    await join("the price as the limit", s.register_limit, limited, PRICED, price)
    await join("with bittensor 10's own limit", s.register, third, PRICED)
    await join("a subnet that is not there", s.burned_register, joiner, 99, netuid=99)
    await join("with a limit in a subnet that is not there", s.register, joiner, 99, netuid=99)
    await join("without enough money", s.burned_register, poor, PRICED)
    await join("without enough money, raising", s.burned_register, poor, PRICED, raise_error=True)
    await join("root, with a hotkey that is nowhere", s.root_register, poor, netuid=0)
    await join("root", s.root_register, joiner, netuid=0)
    await join("root again", s.root_register, joiner, netuid=0)
    await join("root as subnet 0", s.burned_register, limited, 0, netuid=0)
    await join("root as subnet 0, with a limit", s.register, third, 0, netuid=0)
    # bittensor 10 looks for the neuron at once. Whether it is there already is chance, but it has to come.
    what = "without waiting"
    await join(what, s.burned_register, fourth, PRICED, blocks=8, waits=UNSEEN)
    w.answers[what] = {name: w.answers[what].get(name) for name in ("function", "on the chain")}


async def own_calls(w: Payer) -> None:
    s, me, tao = w.subtensor, w.purse("builder"), w.names.Balance.from_tao
    mine, hotkey = me.coldkeypub.ss58_address, me.hotkey.ss58_address
    receiver = w.somebody("receiver")
    # The same for both sides, so that the calls have to be the same bytes.
    fixed = w.known("<a fixed address>", w.names.Keypair.create_from_uri(FIXED))

    def compose(function: str, module: str = "Balances", /, **params):
        return s.compose_call(module, function, params)

    async def build(what: str, function: str, module: str = "Balances", /, **params) -> None:
        await w.ask(f"building {what}", lambda: compose(function, module, **params))

    async def send(what: str, value=TAO, call=None, blocks=2, waits=IN_A_BLOCK, **options) -> None:
        call = call or await settled(compose("transfer_keep_alive", dest=receiver, value=value))
        await w.pay(
            what,
            lambda: s.sign_and_send_extrinsic(call, me, **waits, **options),
            mine,
            hotkey,
            receiver,
            blocks=blocks,
        )

    # ---- Building
    give_ = {"dest": fixed, "value": 5 * TAO}
    await build("a transfer", "transfer_keep_alive", **give_)
    await build("one with a parameter too many", "transfer_keep_alive", more=1, **give_)
    await build("one with a parameter missing", "transfer_keep_alive", dest=fixed)
    await build("one to an address that is none", "transfer_keep_alive", dest="nobody", value=5)
    await build("one of a negative amount", "transfer_keep_alive", dest=fixed, value=-5)
    await build("one of a text", "transfer_keep_alive", dest=fixed, value="five")
    await build("a call that is not there", "give", **give_)
    await build("a call of a module that is not there", "transfer_keep_alive", "Bank", **give_)
    await build("a burn", "burn_alpha", "SubtensorModule", hotkey=fixed, netuid=OPEN, amount=TAO)
    await build(
        "a burn without a limit",
        "add_stake_burn",
        "SubtensorModule",
        hotkey=fixed,
        netuid=OPEN,
        amount=TAO,
        limit=None,
    )
    fields = {"fields": [[{"Raw5": b"hello"}]]}
    await build("a commitment", "set_commitment", "Commitments", netuid=OPEN, info=fields)
    inner = await settled(compose("transfer_keep_alive", **give_))
    await build("a call in a call", "proxy", "Proxy", real=fixed, force_proxy_type=None, call=inner)
    await build("a batch", "batch_all", "Utility", calls=[inner, inner])
    await build("a batch of values", "batch_all", "Utility", calls=[inner.value, inner.value])
    head = await settled(s.get_current_block())
    call = {"call_module": "Balances", "call_function": "transfer_keep_alive", "call_params": give_}
    await w.ask("building at a block", lambda: s.compose_call(**call, block=head))
    await w.ask("building without the client", lambda: s.substrate.compose_call(**call))
    check = s.validate_extrinsic_params
    await w.ask("the parameters of a call", lambda: check(**{**call, "call_params": {**give_, "more": 1}}))
    await w.ask("a parameter that is missing", lambda: check(**{**call, "call_params": {"dest": fixed}}))
    for what, key in (("coldkey", me.coldkey), ("public key", me.coldkeypub), ("hotkey", me.hotkey)):
        await w.ask(f"the fee with the {what}", lambda: s.get_extrinsic_fee(inner, key))
    await w.ask("the fee without the client", lambda: s.substrate.get_payment_info(inner, me.coldkey))

    # ---- Signing and sending with the client. Between them, payments that bittensor 11 sends by itself.
    await send("sent", waits={})
    await w.pay("then a transfer", lambda: s.transfer(me, receiver, tao(1)), mine, receiver)
    await send("then sent again")
    await w.pay("money for the hotkey", lambda: s.transfer(me, hotkey, tao(1)), mine, hotkey)
    await send("sent, waiting until final", waits=FINAL)
    await send("sent, without waiting", blocks=8, waits=UNSEEN)
    await send("sent, valid for 64 blocks", period=64)
    await send("sent, valid for ever", period=None)
    await send("sent for a function of the subnet", calling_function="pay_the_winner")
    remark = await settled(compose("remark_with_event", "System", remark=b"hello"))
    await send("signed by the hotkey", call=remark, sign_with="hotkey")
    await send("signed by the hotkey, with its number", call=remark, sign_with="hotkey", use_nonce=True)
    await send("with the number of the coldkey", use_nonce=True, nonce_key="coldkey")
    await send("with the number of another key", use_nonce=True)
    await send("after a wrong number")
    await send("with a number that was used", nonce=0)
    await send("with a number that was used, raising", nonce=0, raise_error=True)
    await send("signed by the public key", sign_with="coldkeypub")
    await send("signed by no key", sign_with="nobody")
    await send("refused by the chain", 10**18)
    await send("refused by the chain, raising", 10**18, raise_error=True)
    await send("refused by the chain, without waiting", 10**18, blocks=8, waits=UNSEEN)
    await send("a batch, sent", call=await settled(compose("batch_all", "Utility", calls=[inner, inner])))
    foreign = await settled(compose("proxy", "Proxy", real=fixed, force_proxy_type=None, call=inner))
    await send("for somebody who did not allow it", call=foreign)
    await send("as the owner of the chain", call=await settled(compose("sudo", "Sudo", call=inner)))
    if w.client == "async":
        some = [await compose("transfer_keep_alive", dest=receiver, value=TAO + more) for more in (1, 2, 3)]
        together = lambda: asyncio.gather(*(s.sign_and_send_extrinsic(one, me) for one in some))  # noqa: E731
        await w.pay("three at once", together, mine, receiver)

    # ---- Signing and sending without the client
    async def by_hand(key, final: bool, **signing) -> dict:
        """As subnets do it that must not pay twice: sign, note the hash of the bytes, then send them."""
        node = s.substrate
        payment = await settled(compose("transfer_keep_alive", dest=receiver, value=TAO // 10))
        extrinsic = await settled(node.create_signed_extrinsic(call=payment, keypair=key, **signing))
        text = str(extrinsic.data)
        noted = hashlib.blake2b(bytes.fromhex(text.removeprefix("0x")), digest_size=32).hexdigest()
        receipt = await settled(
            node.submit_extrinsic(extrinsic, wait_for_inclusion=True, wait_for_finalization=final)
        )
        index = await settled(receipt.extrinsic_idx)
        block = await settled(node.get_block(block_hash=receipt.block_hash))
        events = await settled(node.get_events(receipt.block_hash))
        found = await w.receipt(receipt)
        return {
            **found,
            "length": len(text),
            "the noted hash": receipt.extrinsic_hash == "0x" + noted,
            "call in the block": plain(block["extrinsics"][index].value["call"]),
            "events in the block": sum(one["extrinsic_idx"] == index for one in events)
            == len(found["events"]),
        }

    node = s.substrate
    start = await settled(node.get_block_number(await settled(node.get_chain_finalised_head())))
    era = {"period": 64, "current": start}
    people = (mine, hotkey, receiver)
    await w.pay("by hand", lambda: by_hand(me.coldkey, False), *people)
    await w.pay("by hand, for some blocks, until final", lambda: by_hand(me.coldkey, True, era=era), *people)
    await w.pay("by hand, with the hotkey", lambda: by_hand(me.hotkey, False), *people)
    await send("sent after that")
    await w.pay("a transfer after that", lambda: s.transfer(me, receiver, tao(1)), mine, receiver)
    await w.pay("by hand after that", lambda: by_hand(me.coldkey, False), *people)

    # ---- The wallet that tests use. It always has the same folder, so only one client makes one.
    if w.client == "blocking":
        make = getattr(w.names, "get_mock_wallet", None)
        if make is None:  # bittensor 10 has it in the package of its wallets
            from bittensor_wallet.mock import get_mock_wallet as make
        tester = make()
        there = w.known("<the wallet for tests>", tester.coldkeypub)
        await w.pay("to a wallet for tests", lambda: s.transfer(me, there, tao(2)), mine, there)
        await w.pay("from a wallet for tests", lambda: s.transfer(tester, mine, tao(1)), mine, there)


async def grouped(w: Payer, api) -> None:
    me, tao = w.purse("grouper"), w.names.Balance.from_tao
    mine, first = me.coldkeypub.ss58_address, w.somebody("first")
    await w.ask("the client in words", lambda: str(api))
    await w.ask("a balance", lambda: api.wallets.get_balance(mine))
    await w.ask("the least an account needs", lambda: api.chain.get_existential_deposit())
    await w.ask("the price of a registration", lambda: api.subnets.recycle(PRICED))
    await w.ask("the fee of a transfer", lambda: api.wallets.get_transfer_fee(me, first, tao(1)))
    await w.pay("a transfer", lambda: api.extrinsics.transfer(me, first, tao(1)), mine, first)
    await w.pay("a transfer from the wallets", lambda: api.wallets.transfer(me, first, tao(1)), mine, first)
    await w.pay("a transfer without a group", lambda: api.transfer(me, first, tao(1)), mine, first)
    await w.pay("a registration", lambda: api.subnets.burned_register(me, PRICED, **IN_A_BLOCK), mine)
    await w.pay("the same again", lambda: api.extrinsics.register(me, PRICED), mine)
    params = {"dest": first, "value": TAO}
    call = await settled(api.compose_call("Balances", "transfer_keep_alive", params))
    await w.pay("a call of its own", lambda: api.sign_and_send_extrinsic(call, me), mine, first)
    await w.ask("the parameters of a call", lambda: api.extrinsics.validate_extrinsic_params(*OF_A_CALL))


OF_A_CALL = ("Balances", "transfer_keep_alive", {"dest": "somebody", "value": 5})
PAYMENTS = {"transfers": transfers, "registrations": registrations, "own calls": own_calls}
GROUPS = (*PAYMENTS, "grouped client")


async def pay(side: str, client: str, group: str, wallets: str, network: str) -> None:
    names, awaits = load(side), client == "async"
    api = None
    if group in PAYMENTS:
        subtensor = (names.AsyncSubtensor if awaits else names.Subtensor)(network)
    else:
        api = names.SubtensorApi(network, async_subtensor=awaits, legacy_methods=True)
        subtensor = api.inner_subtensor
    if awaits:
        await (api or subtensor).initialize()
    payer = Payer(names, subtensor, wallets, side, client, group)
    await (grouped(payer, api) if api else PAYMENTS[group](payer))
    await settled((api or subtensor).close())
    give(payer.named(payer.answers))


# ---- Both sides


def judge_payment(group: str, name: str, one: object, two: object) -> Row:
    return judge(group, name, one, two, part="payments", known=KNOWN_DIFFERENCES)


def run(pythons: dict[str, str], wallets: Path, network: str) -> list[Row]:
    script = Path(__file__).resolve()

    def in_turn(pairs: list[tuple[str, str]]) -> dict[tuple[str, str], list[dict]]:
        """One after the other: the wallet for tests is in the same folder for both sides."""
        return {
            (client, group): [
                Child(pythons[side], script, "pay", side, client, group, wallets, network).result(400)
                for side in SIDES
            ]
            for client, group in pairs
        }

    # Two root registrations in one block do not cost the same, so there both clients take turns too.
    turns = [[(client, group)] for group in GROUPS if group != "registrations" for client in CLIENTS]
    turns.append([(client, "registrations") for client in CLIENTS])
    with ThreadPoolExecutor(len(turns)) as pool:
        parts = list(pool.map(in_turn, turns))
    found = {pair: part[pair] for part in parts for pair in part}
    rows = []
    for (client, group), (one, two) in found.items():
        label = f"{group}, {client}"
        rows += [
            judge_payment(label, name, one.get(name), two.get(name)) for name in dict.fromkeys([*one, *two])
        ]
    return rows


def main() -> int:
    if sys.argv[1:2] == ["pay"]:
        asyncio.run(pay(*sys.argv[2:]))
        return 0
    args = arguments(__doc__).parse_args()
    return finish(run(interpreters(args), args.wallets, args.network), args.out)


if __name__ == "__main__":
    raise SystemExit(main())
