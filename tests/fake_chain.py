"""A node of the chain that is not there: it answers from a table, in the shapes of the real one."""

from __future__ import annotations

import contextlib
import http.server
import json
import struct
import threading
from collections.abc import Iterator

from auditor.chain import _ITEMS, KNOWN_RUNTIME, STANDARD, read_subnet, storage_key

BLOCK = 9_805_951
HASH = "0x" + "ab" * 32
# neuron 0 is the owner's validator, and pays neurons 2 and 3 as the other one does
VOTES = {
    "accounts": [1, 2, 3, 4],
    "powers": {0: 0.8, 1: 0.2},
    "scores": {0: {2: 3, 3: 1}, 1: {2: 3, 3: 1}},
    "booked": {2: 0.75, 3: 0.25},
}
STARTED = {"exists": 1, "started_at": 5_228_683, "trading": 1, "emission": 1, "neurons": 256}


def text(value: str) -> bytes:
    data = value.encode()
    size = len(data) << 2
    return (bytes([size]) if len(data) < 64 else (size | 1).to_bytes(2, "little")) + data


def five(*parts: float) -> bytes:
    """SubnetEmissionWeights: burned, recycled, the owner's, the validators', the miners' part of all."""
    return bytes([20]) + struct.pack(
        "<5Q", *(round(part * 10_000) * ((2**64 - 1) // 10_000) for part in parts)
    )


def axon(version: int) -> bytes:
    return bytes(8) + version.to_bytes(4, "little") + bytes(22)


def _votes(netuid: int, votes: dict) -> dict[str, bytes]:
    from tests.fake_votes import Votes

    known = {storage_key(item.name, netuid, item.hasher) for item in _ITEMS.values()}
    known.add(storage_key("SubnetIdentitiesV3", netuid, "blake2"))
    stored = Votes(netuid=netuid, **votes).stored
    return {key: value for key, value in stored.items() if key not in known} | {
        storage_key("ValidatorPermit", netuid): bytes([len(votes["accounts"]) << 2])
        + b"\1" * len(votes["accounts"])
    }


class Chain:
    """``ask`` for one subnet with these settings; ``asked`` holds what was asked."""

    def __init__(
        self,
        netuid=7,
        *,
        name="Reverse",
        repository="",
        nodes=(),
        runtime=KNOWN_RUNTIME,
        raw=None,
        split=STANDARD,
        withheld=0.0,
        recycles=False,
        votes=VOTES,
        **settings,
    ):
        self.runtime, self.asked = runtime, []
        self.stored: dict[str, bytes] = {} if votes is None else _votes(netuid, votes)
        for field, number in (STARTED | settings).items():
            item = _ITEMS[field]
            if number is not None:
                self.stored[storage_key(item.name, netuid, item.hasher)] = number.to_bytes(
                    item.size, "little"
                )
        for item, value in (("SubnetEmissionWeights", split and five(*split)),
                            ("MinerBurned", round(withheld * 2**32).to_bytes(16, "little")),
                            ("RecycleOrBurn", bytes([recycles]))):  # fmt: skip
            if value is not None:
                self.stored[storage_key(item, netuid)] = value
        if name or repository:
            key = storage_key("SubnetIdentitiesV3", netuid, "blake2")
            self.stored[key] = text(name) + text(repository) + text("")
        served = storage_key("Axons", netuid)
        self.nodes = {f"{served}{n:064x}": axon(version) for n, version in enumerate(nodes)}
        self.stored |= self.nodes | (raw or {})

    def answers(self, netuid: int) -> dict:
        """What reading this subnet asks for, as a table for a stand-in in another language."""
        read_subnet(self, netuid)
        told = {method: self(method, params) for method, params in self.asked[:3]} | {
            "chain_getBlockHash": HASH
        }
        stored = {key: "0x" + value.hex() for key, value in self.stored.items()}
        return told | {"state_getKeysPaged": list(self.nodes), "stored": stored}

    def __call__(self, method: str, params: list) -> object:
        self.asked.append((method, params))
        if method in ("chain_getFinalizedHead", "chain_getBlockHash"):
            several = params and isinstance(params[0], list)
            return [HASH] * len(params[0]) if several else HASH
        assert params[-1] == HASH, "every value is read at the same block"
        if method == "chain_getHeader":
            return {"number": hex(BLOCK)}
        if method == "state_getRuntimeVersion":
            return {"specVersion": self.runtime}
        if method == "state_getKeysPaged":
            return [key for key in self.nodes if key.startswith(params[0])]
        assert method == "state_queryStorageAt", method
        stored = {key: self.stored.get(key) for key in params[0]}
        return [
            {"changes": [[key, None if one is None else "0x" + one.hex()] for key, one in stored.items()]}
        ]


@contextlib.contextmanager
def served(chain: Chain, busy: list[int] | None = None) -> Iterator[str]:
    """The same as a node on this computer, for a tool that runs as a program of its own: its address.

    Its first answers are the errors in ``busy``.
    """

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            # read first: a server that closes on an unread question can take its answer back with it
            text = self.rfile.read(int(self.headers["Content-Length"]))
            if busy:
                self.send_error(busy.pop(0))
                return
            asked = json.loads(text)
            answer = json.dumps(
                {"id": asked["id"], "result": chain(asked["method"], asked["params"])}
            ).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(answer)))
            self.end_headers()
            self.wfile.write(answer)

        def log_message(self, *_: object) -> None:
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"ws://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
