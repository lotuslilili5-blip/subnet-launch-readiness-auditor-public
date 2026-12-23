"""Do miners and validators on bittensor 10 and on the adapter understand each other?

    python3 interop.py [--out FILE]

It starts one Axon under bittensor 10.5.0 and one under bittensor 11 with the
adapter, then asks both the same questions from a Dendrite of either side: four
pairs. Every answer, refusal and error text has to be the one that bittensor 10
gives to bittensor 10. Exit 0: all the same, 1: something differs.

It needs no chain, no real wallet and no network beyond this machine; each SDK
looks up its public address once, as it always does.
"""

from __future__ import annotations

import re
import sys
import time
from pathlib import Path

from common import DIFFERENT, SAME, SIDES, Child, Row, arguments, finish, free_port, give, interpreters, load

# ---- One process per SDK: `interop.py serve SIDE ...` and `interop.py ask SIDE ...`

PROTOCOL = """
import asyncio
from typing import ClassVar, Optional, Tuple
from starlette.types import Send


class Echo(bt.Synapse):
    text: str
    numbers: list = []
    answer: Optional[str] = None

    def deserialize(self):
        return [self.text, self.numbers, self.answer]


class Hashed(bt.Synapse):
    prompt: str = ""
    answer: Optional[str] = None
    required_hash_fields: ClassVar[Tuple[str, ...]] = ("prompt",)


class Slow(bt.Synapse):
    answer: Optional[str] = None


class Broken(bt.Synapse):
    pass


class Banned(bt.Synapse):
    answer: Optional[str] = None


class Guarded(bt.Synapse):
    word: str = ""
    answer: Optional[str] = None


class Ranked(bt.Synapse):
    answer: Optional[str] = None


class Unknown(bt.Synapse):
    answer: Optional[str] = None


class Words(bt.StreamingSynapse):
    text: str = ""
    answer: str = ""

    async def process_streaming_response(self, response):
        async for chunk in response.content.iter_any():
            for word in chunk.decode().split("|"):
                if word:
                    self.answer += word
                    yield word

    def deserialize(self):
        return self.answer

    def extract_response_json(self, response):
        return {**{k: v for k, v in response.headers.items() if k == "timeout"}, "text": self.text, "answer": self.answer}


def echo(synapse: Echo) -> Echo:
    seen = synapse.dendrite
    synapse.answer = f"{seen.hotkey} {seen.version} {seen.ip} -> {synapse.axon.hotkey} {synapse.axon.version}"
    return synapse


async def hashed(synapse: Hashed) -> Hashed:
    synapse.answer = f"{synapse.prompt} {synapse.body_hash} {synapse.computed_body_hash}"
    return synapse


async def slow(synapse: Slow) -> Slow:
    await asyncio.sleep(3)
    return synapse


def broken(synapse: Broken) -> Broken:
    raise ValueError("the miner's own bug")


def banned(synapse: Banned) -> Banned:
    synapse.answer = "should not be reached"
    return synapse


async def ban(synapse: Banned) -> Tuple[bool, str]:
    return synapse.dendrite.hotkey == ALICE, "not welcome"


def guarded(synapse: Guarded) -> Guarded:
    synapse.answer = "let in"
    return synapse


def guard(synapse: Guarded) -> None:
    if synapse.timeout < 5:
        raise PermissionError("too hasty")


def ranked(synapse: Ranked) -> Ranked:
    synapse.answer = "done"
    return synapse


async def rank(synapse: Ranked) -> float:
    return 7.5


async def words(synapse: Words):
    async def stream(send: Send):
        for word in synapse.text.split():
            await send({"type": "http.response.body", "body": (word + "|").encode(), "more_body": True})
            await asyncio.sleep(0.02)

    return synapse.create_streaming_response(stream)
"""


def names_of(side: str) -> dict:
    """The names above, defined on the SDK of that side."""
    bt = load(side)
    alice, bob = (bt.Keypair.create_from_uri(uri) for uri in ("//Alice", "//Bob"))
    names = {"bt": bt, "alice": alice, "bob": bob, "ALICE": alice.ss58_address, "__name__": "protocol"}
    exec(compile(PROTOCOL, "protocol.py", "exec", dont_inherit=True), names)
    return names


def serve(side: str, port: int) -> None:
    n = names_of(side)
    bt = n["bt"]

    class Wallet:  # what Axon reads of a wallet
        hotkey, coldkey, coldkeypub = n["bob"], n["bob"], n["bob"]

    axon = bt.Axon(wallet=Wallet(), port=port, ip="127.0.0.1", external_ip="127.0.0.1", external_port=port)
    axon.attach(n["echo"]).attach(n["hashed"]).attach(n["slow"]).attach(n["broken"]).attach(n["words"])
    axon.attach(n["banned"], blacklist_fn=n["ban"]).attach(n["guarded"], verify_fn=n["guard"])
    axon.attach(n["ranked"], priority_fn=n["rank"])
    axon.start()
    give({"info": axon.info().to_string(), "str": str(axon)})
    sys.stdin.read()  # until the parent closes the pipe
    axon.stop()


def ask(side: str, ports: list[int]) -> None:
    import asyncio

    import aiohttp

    n = names_of(side)
    bt = n["bt"]

    def target(port: int, **changes):
        fields = {
            "version": 1,
            "ip": "127.0.0.1",
            "port": port,
            "ip_type": 4,
            "hotkey": n["bob"].ss58_address,
        }
        return bt.AxonInfo(**{**fields, "coldkey": n["bob"].ss58_address, **changes})

    def shown(synapse) -> dict:
        fields = synapse.model_dump()
        kept = {k: v for k, v in fields.items() if k not in ("dendrite", "axon", "total_size", "header_size")}
        for end in ("dendrite", "axon"):
            info = fields[end]
            kept[end] = {k: info[k] for k in ("status_code", "status_message", "hotkey", "version", "ip")}
            kept[end]["filled"] = sorted(k for k, v in info.items() if v is not None)
        kept["is"] = [synapse.is_success, synapse.is_failure, synapse.is_timeout, synapse.is_blacklist]
        kept["is"].append(synapse.failed_verification)
        kept["body_hash"] = synapse.body_hash
        return kept

    class Tampering(bt.Dendrite):
        """Signs properly, then `change` spoils the request."""

        change = staticmethod(lambda synapse: None)

        def preprocess_synapse_for_request(self, *args, **kwargs):
            synapse = super().preprocess_synapse_for_request(*args, **kwargs)
            self.change(synapse)
            return synapse

    def spoil(**fields):
        def change(synapse) -> None:
            for name, value in fields.items():
                setattr(synapse.dendrite, name, value)

        return change

    def other_prompt(synapse) -> None:
        synapse.prompt = "changed after signing"

    async def questions(port: int) -> dict:
        out: dict = {}
        axon, options = target(port), {"timeout": 5, "deserialize": False}
        async with bt.Dendrite(wallet=n["alice"]) as dendrite:
            out["echo"] = shown(await dendrite(axon, n["Echo"](text="hello", numbers=[1, 2]), **options))
            out["echo, deserialized"] = await dendrite(axon, n["Echo"](text="ü 数", numbers=[]), timeout=5)
            out["echo, list of two"] = await dendrite.forward([axon, axon], n["Echo"](text="x"), timeout=5)
            out["echo, one by one"] = await dendrite(
                [axon, axon], n["Echo"](text="x"), timeout=5, run_async=False
            )
            out["hashed"] = shown(await dendrite(axon, n["Hashed"](prompt="count me"), **options))
            out["timeout"] = shown(await dendrite(axon, n["Slow"](), timeout=0.5, deserialize=False))
            out["error in the miner"] = shown(await dendrite(axon, n["Broken"](), **options))
            out["blacklisted"] = shown(await dendrite(axon, n["Banned"](), **options))
            out["own check passed"] = shown(await dendrite(axon, n["Guarded"](), **options))
            out["own check failed"] = shown(
                await dendrite(axon, n["Guarded"](), timeout=4, deserialize=False)
            )
            out["with a priority"] = shown(await dendrite(axon, n["Ranked"](), **options))
            out["not served"] = shown(await dendrite(axon, n["Unknown"](), **options))
            out["nobody listens"] = shown(await dendrite(target(1), n["Echo"](text="x"), **options))
            out["addressed to another"] = shown(
                await dendrite(target(port, hotkey=n["ALICE"]), n["Echo"](text="x"), **options)
            )
            many = await asyncio.gather(
                *(dendrite(axon, n["Hashed"](prompt=str(i)), **options) for i in range(50))
            )
            # All have one uuid, so the server refuses a request that a newer one overtook on the way.
            overtaken = "Not Verified with error: Nonce is too old, a newer one was last processed"
            messages = {m.dendrite.status_message for m in many}
            out["50 at once"] = ["Success" in messages, sorted(messages - {"Success", overtaken})]
            streamed = []
            stream = await dendrite(
                axon, n["Words"](text="one two three"), timeout=5, deserialize=False, streaming=True
            )
            async for chunk in stream:
                streamed.append(chunk if isinstance(chunk, str) else shown(chunk))
            out["stream"] = streamed
            out["history"] = len(dendrite.synapse_history)
            out["str"] = str(dendrite)
        for name, change in {
            "no signature": spoil(signature=None),
            "wrong signature": spoil(signature="0x" + "00" * 64),
            "signature is not hex": spoil(signature="nonsense"),
            "no nonce": spoil(nonce=None),
            "old nonce": spoil(nonce=time.time_ns() - 60 * 10**9),
            "no version": spoil(version=None),
            "signed by another": spoil(hotkey=n["bob"].ss58_address),
            "changed body": other_prompt,
        }.items():
            async with Tampering(wallet=n["alice"]) as dendrite:
                dendrite.change = change
                out[name] = shown(await dendrite(axon, n["Hashed"](prompt="signed"), **options))
        async with Tampering(wallet=n["alice"]) as dendrite:
            fixed = time.time_ns()
            dendrite.change = spoil(nonce=fixed, signature=None)
            first = await dendrite(axon, n["Guarded"](), **options)
            out["own check ignores nonces"] = first.answer
        async with aiohttp.ClientSession() as session:
            for method, path in (
                ("GET", "/"),
                ("POST", "/Nope"),
                ("GET", "/Synapse"),
                ("POST", "/Echo"),
                ("PUT", "/Echo"),
            ):
                async with session.request(method, f"http://127.0.0.1:{port}{path}") as reply:
                    out[f"{method} {path}"] = [reply.status, await reply.text()]
            async with bt.Dendrite(wallet=n["alice"]) as dendrite:
                for name, prompts in {
                    "sent twice": ("signed", "signed"),
                    "changed on the way": ("changed",),
                }.items():
                    signed = dendrite.preprocess_synapse_for_request(axon, n["Hashed"](prompt="signed"), 5)
                    out[name] = []
                    for prompt in prompts:
                        body = {**signed.model_dump(), "prompt": prompt}
                        url = f"http://127.0.0.1:{port}/Hashed"
                        async with session.post(url, headers=signed.to_headers(), json=body) as reply:
                            out[name].append([reply.status, (await reply.json()).get("message")])
        return out

    results = {}
    for port in ports:
        # `query` is for programs without an event loop.
        blocking = bt.Dendrite(wallet=n["alice"])
        answers = {"query": blocking.query(target(port), n["Echo"](text="x"), timeout=5)}
        answers["query, list"] = blocking.query([target(port)], n["Echo"](text="y"), timeout=5)
        answers.update(asyncio.run(questions(port)))
        results[port] = answers
    give(results)


# ---- The matrix


def plain(value: object, port: int) -> object:
    """Without what differs from run to run: ids, ports, nonces, and this machine's public address."""
    if isinstance(value, dict):
        return {key: plain(item, port) for key, item in value.items()}
    if isinstance(value, list):
        return [plain(item, port) for item in value]
    if not isinstance(value, str):
        return value
    value = re.sub(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", "<uuid>", value)
    value = re.sub(r"\b\d{19}\b", "<nonce>", value.replace(str(port), "<port>"))
    value = re.sub(r"\b(?!127\.0\.0\.1\b|0\.0\.0\.0\b)\d+\.\d+\.\d+\.\d+\b", "<public address>", value)
    value = re.sub(r"request was \d+\.\d\d seconds", "request was <age> seconds", value)
    return re.sub(r"0x[0-9a-f]{128}\b(?<!0{128})", "<signature>", value)


def run(pythons: dict[str, str]) -> list[Row]:
    """Every answer has to be the one that bittensor 10 gives to bittensor 10."""
    ports, script = {side: free_port() for side in SIDES}, Path(__file__).resolve()
    servers = {side: Child(pythons[side], script, "serve", side, ports[side]) for side in SIDES}
    try:
        started = {side: plain(server.first(60), ports[side]) for side, server in servers.items()}
        clients = {side: Child(pythons[side], script, "ask", side, *ports.values()) for side in SIDES}
        answers = {side: client.result(120) for side, client in clients.items()}
    finally:
        for server in servers.values():
            server.stop()
    pairs = {
        f"client {client}, server {server}": plain(answers[client][str(ports[server])], ports[server])
        for client in SIDES
        for server in SIDES
    }
    reference, rows = pairs["client v10, server v10"], []
    for pair, found in {"servers": started, **pairs}.items():
        expected = {"v10": started["v10"], "v11": started["v10"]} if pair == "servers" else reference
        for name in dict.fromkeys([*expected, *found]):
            one, two = expected.get(name), found.get(name)
            rows.append(Row("messages", pair, name, SAME if one == two else DIFFERENT, one, two))
    return rows


def main() -> int:
    if sys.argv[1:2] == ["serve"]:
        serve(sys.argv[2], int(sys.argv[3]))
        return 0
    if sys.argv[1:2] == ["ask"]:
        ask(sys.argv[2], [int(port) for port in sys.argv[3:]])
        return 0
    args = arguments(__doc__, wallets=False).parse_args()
    return finish(run(interpreters(args)), args.out)


if __name__ == "__main__":
    raise SystemExit(main())
