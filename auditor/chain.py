"""What the chain says about one subnet: its settings at one finalized block, read over HTTPS and never written.

Only the node's public JSON-RPC is asked, with this module's own keys and decoding, so that nothing has to be
installed. The places and shapes of the values are those of the runtime in ``KNOWN_RUNTIME``; a value of another
length is refused, not guessed.
"""

from __future__ import annotations

import hashlib
import json
import struct
import threading
import time
import urllib.error
import urllib.request
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict, dataclass
from urllib.parse import urlsplit

from auditor.model import AuditError

KNOWN_RUNTIME = 602
NETWORKS = {
    "finney": "https://entrypoint-finney.opentensor.ai:443",
    "test": "https://test.finney.opentensor.ai:443",
    "local": "http://127.0.0.1:9944",
}
BLOCK_SECONDS = 12
RAO = 1_000_000_000
_PALLET = "SubtensorModule"
_SECONDS = 20
_PAUSES = (1, 3, 9)  # seconds before a node that is busy is asked again
# A node that says "rate limit" gets a rest from all threads, and then one question after the other: the archive node
# gives out a few hundred answers about the past at once, and then about two in a second.
_REST, _APART, _PATIENCE = 2.0, 0.5, 45.0
_LONGEST_ANSWER = 5_000_000
_MOST_NODES = 1000
_LONGEST_TEXT = 200

Ask = Callable[[str, list], object]


class ChainError(AuditError):
    """The chain cannot be read, or says something that this module does not understand."""


@dataclass(frozen=True)
class Item:
    """One storage item by subnet: its hasher, the bytes of its value, and what an unset one stands for."""

    name: str
    size: int
    default: int | None
    hasher: str = "identity"


# the field of ``Subnet`` -> where its value is
_ITEMS = {
    "exists": Item("NetworksAdded", 1, 0),
    "started_at": Item("FirstEmissionBlockNumber", 8, None),
    "trading": Item("SubtokenEnabled", 1, 0),
    "emission": Item("SubnetEmissionEnabled", 1, 1),
    "registered_at": Item("NetworkRegisteredAt", 8, 0),
    "version_key": Item("WeightsVersionKey", 8, 0),
    "commit_reveal": Item("CommitRevealWeightsEnabled", 1, 1),
    "reveal_epochs": Item("RevealPeriodEpochs", 8, 1, "twox64"),
    "tempo": Item("Tempo", 2, 360),
    "rate_limit": Item("WeightsSetRateLimit", 8, 100),
    "min_weights": Item("MinAllowedWeights", 2, 1024),
    "neurons": Item("SubnetworkN", 2, 0),
    "places": Item("MaxAllowedUids", 2, 256),
    "immunity": Item("ImmunityPeriod", 2, 4096),
    "registration": Item("NetworkRegistrationAllowed", 1, 1),
    "price": Item("Burn", 8, 100_000_000),
    "mechanisms": Item("MechanismCountCurrent", 1, 1, "twox64"),
}
_FLAGS = ("exists", "trading", "emission", "commit_reveal", "registration")


@dataclass(frozen=True)
class Subnet:
    """The settings of one subnet at one block."""

    network: str
    netuid: int
    block: int
    block_hash: str
    runtime: int
    exists: bool
    started_at: int | None
    trading: bool
    emission: bool
    registered_at: int
    version_key: int
    commit_reveal: bool
    reveal_epochs: int
    tempo: int
    rate_limit: int  # blocks
    min_weights: int
    neurons: int
    places: int
    immunity: int  # blocks
    registration: bool
    price: int  # rao
    mechanisms: int
    name: str
    repository: str  # as the owner wrote it on the chain
    announced: tuple[tuple[int, int], ...]  # (version, nodes) that serve an address, the most frequent first

    def to_dict(self) -> dict:
        return asdict(self) | {"announced": [{"version": v, "nodes": n} for v, n in self.announced]}

    @classmethod
    def from_dict(cls, told: dict) -> Subnet:
        return cls(**told | {"announced": tuple((one["version"], one["nodes"]) for one in told["announced"])})


# --------------------------------------------------------------------------
# asking a node
# --------------------------------------------------------------------------


def endpoint(network: str) -> str:
    """The address behind a network's name; an address stays, with ws:// read as the http:// of the same port."""
    if network in NETWORKS:
        return NETWORKS[network]
    try:
        parts = urlsplit(network)
        host = parts.hostname
        _ = parts.port
    except ValueError:
        host = None
    scheme = {"ws": "http", "wss": "https", "http": "http", "https": "https"}.get(
        parts.scheme if host else ""
    )
    if scheme is None or parts.username or parts.password:
        known = ", ".join(NETWORKS)
        raise ChainError(f"network must be one of {known}, or the address of a node such as wss://host:443")
    return f"{scheme}://{parts.netloc}{parts.path}"


def node(network: str) -> Ask:
    """What asks the node of this network."""
    address = endpoint(network)
    lock, free, paced = threading.Lock(), 0.0, False
    since: float | None = None  # when it began to refuse without one answer to anybody

    def turn() -> None:
        nonlocal free
        if not paced:
            return
        with lock:
            now = time.monotonic()
            pause = max(0.0, free - now)
            free = now + pause + _APART
        time.sleep(pause)

    def rest() -> bool:
        """After a refusal. False: it has refused everything for so long that nobody asks again."""
        nonlocal free, paced, since
        with lock:
            now = time.monotonic()
            since = now if since is None else since
            free, paced = max(free, now + _REST), True
            return now - since < _PATIENCE

    def answered(result: object) -> object:
        nonlocal since
        with lock:
            since = None
        return result

    def ask(method: str, params: list) -> object:
        body = question(method, params).encode()
        headers = {"Content-Type": "application/json", "User-Agent": "subnet-auditor"}
        request = urllib.request.Request(address, body, headers)
        pauses = list(_PAUSES)
        while True:
            turn()
            try:
                with urllib.request.urlopen(request, timeout=_SECONDS) as answer:
                    return answered(result_of(answer.read(_LONGEST_ANSWER + 1)))
            except ChainError as error:
                if "rate limit" not in str(error).lower() or not rest():
                    raise
                continue
            except urllib.error.HTTPError as error:
                error.close()
                if pauses and (error.code == 429 or error.code >= 500):
                    time.sleep(pauses.pop(0))
                    continue
                why = f"the node at {address} answers with an error ({error.code})"
            except (OSError, ValueError):
                why = f"the chain cannot be reached at {address}"
            raise ChainError(f"{why}: nothing about it was checked") from None

    return ask


def question(method: str, params: list) -> str:
    return json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params})


def result_of(text: bytes | str) -> object:
    """The result in a node's answer."""
    try:
        answer = json.loads(text) if len(text) <= _LONGEST_ANSWER else None
    except ValueError:
        answer = None
    if not isinstance(answer, dict) or "result" not in answer:
        said = answer.get("error") if isinstance(answer, dict) else None
        why = f": {plain(str(said.get('message')))}" if isinstance(said, dict) else ""
        raise ChainError(f"the node gave no answer that can be read{why}")
    return answer["result"]


def read_subnet(ask: Ask, netuid: int, network: str = "finney") -> Subnet:
    """Every value at the same finalized block."""
    if not 0 <= netuid <= 0xFFFF:
        raise ChainError("netuid must be a number from 0 to 65535")
    try:
        at = str(ask("chain_getFinalizedHead", []))
        block = int(ask("chain_getHeader", [at])["number"], 16)
        runtime = int(ask("state_getRuntimeVersion", [at])["specVersion"])
        keys = {field: storage_key(item.name, netuid, item.hasher) for field, item in _ITEMS.items()}
        identity = storage_key("SubnetIdentitiesV3", netuid, "blake2")
        found = _values(ask, [*keys.values(), identity], at)
        values = {field: _number(item, found[keys[field]], runtime) for field, item in _ITEMS.items()}
        name, repository = _identity(found[identity])
        served = storage_key("Axons", netuid)
        nodes = ask("state_getKeysPaged", [served, _MOST_NODES, None, at])
        if not isinstance(nodes, list) or not all(key.startswith(served) for key in nodes):
            raise ValueError("not the keys that were asked for")
        versions = Counter(_announced(value, runtime) for value in _values(ask, nodes, at).values())
    except (KeyError, TypeError, ValueError, AttributeError, IndexError):
        raise ChainError("the node gave no answer that can be read") from None
    flags = {field: bool(values[field]) for field in _FLAGS}
    return Subnet(
        network=network,
        netuid=netuid,
        block=block,
        block_hash=at,
        runtime=runtime,
        **{**values, **flags},
        name=name,
        repository=repository,
        announced=tuple(sorted(versions.items(), key=lambda one: (-one[1], one[0]))),
    )


def _values(ask: Ask, keys: list[str], at: str) -> dict[str, bytes | None]:
    if not keys:
        return {}
    answer = ask("state_queryStorageAt", [keys, at])
    found = {key: None if value is None else bytes.fromhex(value[2:]) for key, value in answer[0]["changes"]}
    return {key: found[key] for key in keys}  # an item without an answer is an error, not an unset one


# --------------------------------------------------------------------------
# reading what it says
# --------------------------------------------------------------------------


def _other_shape(name: str, runtime: int) -> ChainError:
    return ChainError(
        f"{name} has another shape on this chain (runtime {runtime}) than this version of the tool knows "
        f"(runtime {KNOWN_RUNTIME}): nothing about the subnet was checked"
    )


def _number(item: Item, value: bytes | None, runtime: int) -> int | None:
    if value is None:
        return item.default
    if len(value) != item.size:
        raise _other_shape(item.name, runtime)
    return int.from_bytes(value, "little")


def _announced(value: bytes | None, runtime: int) -> int:
    """The version in an axon's entry: block (8 bytes), version (4), address (16), port (2) and four bytes more."""
    if value is None or len(value) != 34:
        raise _other_shape("Axons", runtime)
    return int.from_bytes(value[8:12], "little")


def _identity(value: bytes | None) -> tuple[str, str]:
    """The subnet's name and repository; both empty where the owner wrote none."""
    if value is None:
        return "", ""
    texts, at = [], 0
    for _ in range(2):
        size, at = _compact(value, at)
        if at + size > len(value):
            raise ValueError("cut short")
        texts.append(plain(value[at : at + size].decode("utf-8", "replace")))
        at += size
    return texts[0], texts[1]


def _compact(data: bytes, at: int) -> tuple[int, int]:
    """A length as SCALE writes it, and where the next value begins."""
    mode = data[at] & 3
    if mode == 3:
        raise ValueError("no length of a text")
    size = 1 << mode
    return int.from_bytes(data[at : at + size], "little") >> 2, at + size


def plain(text: str) -> str:
    """What somebody else wrote, as one line that can stand in a report."""
    kept = "".join(one if one.isprintable() else " " for one in text)
    kept = " ".join(kept.replace("`", "'").replace("|", "/").replace("<", "(").replace(">", ")").split())
    return kept if len(kept) <= _LONGEST_TEXT else kept[: _LONGEST_TEXT - 1] + "…"


# --------------------------------------------------------------------------
# where a value is stored
# --------------------------------------------------------------------------


def storage_key(name: str, netuid: int, hasher: str = "identity") -> str:
    """The key of an item of the subtensor pallet for one subnet."""
    raw = struct.pack("<H", netuid)
    hashed = {
        "identity": lambda: raw,
        "blake2": lambda: hashlib.blake2b(raw, digest_size=16).digest() + raw,
        "twox64": lambda: twox(raw, 1) + raw,
    }[hasher]()
    return "0x" + (twox(_PALLET.encode(), 2) + twox(name.encode(), 2) + hashed).hex()


_P1, _P2, _P3 = 0x9E3779B185EBCA87, 0xC2B2AE3D27D4EB4F, 0x165667B19E3779F9
_P4, _P5 = 0x85EBCA77C2B2AE63, 0x27D4EB2F165667C5
_ALL = (1 << 64) - 1


def twox(data: bytes, words: int) -> bytes:
    """``words`` xxHash64 sums with the seeds 0, 1, …: what Substrate calls twox."""
    return b"".join(struct.pack("<Q", _xxh64(data, seed)) for seed in range(words))


def _turn(value: int, by: int) -> int:
    return ((value << by) | (value >> (64 - by))) & _ALL


def _round(sum_: int, word: int) -> int:
    return _turn((sum_ + word * _P2) & _ALL, 31) * _P1 & _ALL


def _xxh64(data: bytes, seed: int) -> int:
    def word(at: int, size: int = 8) -> int:
        return int.from_bytes(data[at : at + size], "little")

    size, at = len(data), 0
    if size >= 32:
        lanes = [(seed + _P1 + _P2) & _ALL, (seed + _P2) & _ALL, seed, (seed - _P1) & _ALL]
        while at <= size - 32:
            lanes = [_round(lane, word(at + 8 * n)) for n, lane in enumerate(lanes)]
            at += 32
        total = sum(_turn(lane, by) for lane, by in zip(lanes, (1, 7, 12, 18), strict=True)) & _ALL
        for lane in lanes:
            total = ((total ^ _round(0, lane)) * _P1 + _P4) & _ALL
    else:
        total = (seed + _P5) & _ALL
    total = (total + size) & _ALL
    while at + 8 <= size:
        total = (_turn(total ^ _round(0, word(at)), 27) * _P1 + _P4) & _ALL
        at += 8
    if at + 4 <= size:
        total = (_turn(total ^ (word(at, 4) * _P1 & _ALL), 23) * _P2 + _P3) & _ALL
        at += 4
    for byte in data[at:]:
        total = _turn(total ^ (byte * _P5 & _ALL), 11) * _P1 & _ALL
    total = (total ^ (total >> 33)) * _P2 & _ALL
    total = (total ^ (total >> 29)) * _P3 & _ALL
    return total ^ (total >> 32)
