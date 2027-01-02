"""What the chain says about one subnet: its settings at one finalized block, read over HTTPS and never written.

Only the node's public JSON-RPC is asked, with this module's own keys and decoding, so that nothing has to be
installed. The places and shapes of the values are those of the runtime in ``KNOWN_RUNTIME``; a value of another
length is refused, not guessed.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import re
import struct
import threading
import time
import urllib.error
import urllib.request
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from typing import NamedTuple
from urllib.parse import urlsplit

from auditor.model import AuditError

KNOWN_RUNTIME = 603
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
_AGAIN = 2  # so often a connection that broke is made again
# The public archive node takes about a hundred requests in a minute from one address, and then none for 60 seconds. Apart
# from that it answers about ninety questions about the past, and then four in a minute (seen in December 2026).
_LANES, _TOGETHER = 4, 8  # the most requests at the same time, and the most questions in one
AT_ONCE = _LANES * _TOGETHER  # so many threads can be answered at the same time
_REST, _FEW, _APART = 2.0, 4, 2.0  # after a refusal: a rest, and then so few questions every two seconds
_CALM, _NEAR = 8, 0.65  # after so many answers it goes faster again, up to about ninety requests in a minute
_PATIENCE = 45.0  # seconds without one answer to anybody, apart from the rests that the node itself asks for
_LONGEST_REST = 150  # seconds of such rests, one after the other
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
    "recycles": Item("RecycleOrBurn", 1, 0),
}
_FLAGS = ("exists", "trading", "emission", "commit_reveal", "registration", "recycles")
_ALL = (1 << 64) - 1


class Split(NamedTuple):
    """The parts of all that a subnet pays, as its owner set them; in the order of the chain."""

    burned: float
    recycled: float
    owner: float
    validators: float
    miners: float

    @property
    def others(self) -> float:
        """What is missing to one: it becomes the owner's credit for services of other subnets (their gamma)."""
        return max(0.0, round(1 - sum(self), 4))


STANDARD = Split(0.0, 0.0, 0.18, 0.41, 0.41)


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
    recycles: bool = False  # what goes to neurons of the owner is recycled, and not burned
    withheld: float = 0.0  # the part of the miners' part that went there at the last payout
    split: Split | None = None  # of all rewards; None: this chain does not have it
    pay: dict | None = None  # who decides what the miners are paid, as scores.brief() has it; None: not read

    def to_dict(self) -> dict:
        announced = [{"version": v, "nodes": n} for v, n in self.announced]
        return asdict(self) | {"announced": announced, "split": self.split and self.split._asdict()}

    @classmethod
    def from_dict(cls, told: dict) -> Subnet:
        announced = tuple((one["version"], one["nodes"]) for one in told["announced"])
        split = told.get("split") and Split(**told["split"])
        return cls(**told | {"announced": announced, "split": split})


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
    """What asks the node of this network; several threads may ask at once."""
    return _Line(endpoint(network)).ask


class _Question:
    """One question on its way, and what came of it: a result, or why there is none."""

    def __init__(self, method: str, params: list) -> None:
        self.asked, self.settled = (method, params), threading.Event()
        self.result: object = None
        self.why: str | None = None

    def settle(self, result: object = None, why: str | None = None) -> None:
        self.result, self.why = result, why
        self.settled.set()


class _Line:
    """The way to one node, for all threads.

    A few requests are under way at a time, and what is asked meanwhile goes out together in the next ones: a public
    node counts the requests from one address, and apart from that the work. One that refuses gets the rest that it
    asks for, and then smaller portions, further apart, until it has answered for a while.
    """

    def __init__(self, address: str) -> None:
        self.address = address
        self.lock = threading.Lock()  # of all that follows
        self.waiting: list[_Question] = []
        self.open = 0  # the questions that nobody has an answer to yet
        self.sending = 0  # the threads that send for all
        # the most questions in one request: that the node takes, and that it gets at the moment
        self.full = self.most = _TOGETHER
        self.apart = 0.0  # the seconds from one request to the next
        self.calm = 0  # the requests in a row that were answered in full, since it was slowed down
        self.free = self.rest = 0.0  # when the next request may go out; until when the node wants none
        self.since: float | None = None  # when it began to refuse without one answer to anybody
        self.granted = 0.0  # the rests since then that it asked for itself

    def ask(self, method: str, params: list) -> object:
        one = _Question(method, params)
        with self.lock:
            self.waiting.append(one)
            self.open += 1
            more = self.sending < _LANES and self.sending * _TOGETHER < self.open
            self.sending += more
        if more:
            threading.Thread(target=self._send, daemon=True).start()
        one.settled.wait()
        with self.lock:
            self.open -= 1
        if one.why is not None:
            raise ChainError(one.why)
        return one.result

    def _send(self) -> None:
        """Send until nobody waits: a thread of its own, so that no one who asks is kept from the next question."""
        sent: list[_Question] = []
        try:
            while sent := self._next():
                again = self._sent(sent)
                with self.lock:
                    self.waiting[:0] = again
        except BaseException:  # nobody waits for ever, whatever went wrong here
            with self.lock:
                self.sending -= 1
                left, self.waiting = sent + self.waiting, []
            for one in left:
                if not one.settled.is_set():
                    one.settle(why=self._no("cannot be reached at"))
            raise

    def _next(self) -> list[_Question]:
        """The questions of the next request, once it may go out. None: nobody waits, and this thread ends."""
        while True:
            with self.lock:
                if not self.waiting:
                    self.sending -= 1
                    return []
                now, at = time.monotonic(), max(self.free, self.rest)
                if at <= now:
                    self.free = now + self.apart
                    sent, self.waiting = self.waiting[: self.most], self.waiting[self.most :]
                    return sent
            time.sleep(at - now)

    def _sent(self, sent: list[_Question]) -> list[_Question]:
        """Settle these questions; those that have to be asked again are returned."""
        pauses, breaks = list(_PAUSES), _AGAIN
        while True:
            try:
                answers = self._answers(sent)
                break
            except urllib.error.HTTPError as error:
                rest = error.headers.get("Retry-After", "") if error.code == 429 else ""
                error.close()
                if rest.isdecimal():
                    return self._refused(sent, self._no("answers with an error (429)", int(rest)), int(rest))
                if pauses and (error.code == 429 or error.code >= 500):
                    time.sleep(pauses.pop(0))
                    continue
                if len(sent) > 1 and error.code < 500 and error.code != 429:
                    self.most = self.full = 1
                    return sent
                why = self._no(f"answers with an error ({error.code})")
            except (OSError, ValueError, http.client.HTTPException) as error:
                if breaks and _broke(error):
                    breaks -= 1
                    time.sleep(_PAUSES[0])
                    continue
                why = self._no("cannot be reached at")
            for one in sent:
                one.settle(why=why)
            return []
        if answers is None:  # it takes only one question at a time
            self.most = self.full = 1
            return sent
        refused = []
        for one, answer in zip(sent, answers):
            try:
                one.settle(_result(answer))
            except ChainError as error:
                if "rate limit" not in str(error).lower():
                    one.settle(why=str(error))
                    continue
                refused.append(one)
                why = str(error)
        if len(refused) < len(sent):
            with self.lock:
                self.since, self.granted = None, 0.0
                self.calm = 0 if refused else self.calm + 1
                if self.calm >= _CALM and self.apart > _NEAR:
                    self.calm, self.most, self.apart = 0, self.full, max(_NEAR, self.apart / 2)
        return self._refused(refused, why) if refused else []

    def _answers(self, sent: list[_Question]) -> list[object] | None:
        texts = [question(*one.asked, number) for number, one in enumerate(sent, 1)]
        body = texts[0] if len(texts) == 1 else f"[{', '.join(texts)}]"
        headers = {"Content-Type": "application/json", "User-Agent": "subnet-auditor"}
        request = urllib.request.Request(self.address, body.encode(), headers)
        with urllib.request.urlopen(request, timeout=_SECONDS) as reply:
            told = _read(reply.read(_LONGEST_ANSWER + 1))
        if len(sent) == 1:
            return [told]
        if isinstance(told, dict) and "rate limit" in str(told.get("error")).lower():
            return [told] * len(sent)
        if not isinstance(told, list) or not told:
            return None
        by_number = {one.get("id"): one for one in told if isinstance(one, dict)}
        return [by_number.get(number) for number in range(1, len(sent) + 1)]

    def _refused(self, sent: list[_Question], why: str, named: int = 0) -> list[_Question]:
        """After a refusal: a rest for all, unless it has refused everything for so long that nobody asks again."""
        with self.lock:
            now = time.monotonic()
            if now < self.rest:  # this one went out before the others were refused
                return sent
            self.since = now if self.since is None else self.since
            waited = now - self.since - self.granted
            self.granted += named
            if waited < _PATIENCE and self.granted <= _LONGEST_REST:
                self.rest, self.most, self.apart = now + (named or _REST), min(self.most, _FEW), _APART
                self.calm = 0
                return sent
        for one in sent:
            one.settle(why=why)
        return []

    def _no(self, what: str, rest: int = 0) -> str:
        said = (
            f"the chain {what} {self.address}"
            if what.endswith(" at")
            else f"the node at {self.address} {what}"
        )
        wait = f" and wants no question from here for {rest} seconds" if rest else ""
        return f"{said}{wait}: nothing about it was checked"


def _broke(error: Exception) -> bool:
    """Whether a connection that was there was lost: not that nobody answers at the address, or that it is closed."""
    lost = error.reason if isinstance(error, urllib.error.URLError) else error
    return isinstance(lost, (ConnectionResetError, BrokenPipeError, TimeoutError, http.client.HTTPException))


def question(method: str, params: list, number: int = 1) -> str:
    return json.dumps({"jsonrpc": "2.0", "id": number, "method": method, "params": params})


def result_of(text: bytes | str) -> object:
    """The result in a node's answer."""
    return _result(_read(text))


def results_of(text: bytes | str, count: int) -> list[object]:
    """The results in the answer to a list of questions that were numbered from 0."""
    answers = _read(text)
    if not isinstance(answers, list):
        return [_result(answers)] if count == 1 else [_result(None)]
    given = {one.get("id"): one for one in answers if isinstance(one, dict)}
    return [_result(given.get(number)) for number in range(count)]


def _read(text: bytes | str) -> object:
    try:
        return json.loads(text) if len(text) <= _LONGEST_ANSWER else None
    except ValueError:
        return None


def _result(answer: object) -> object:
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
        noted, whole = storage_key("MinerBurned", netuid), storage_key("SubnetEmissionWeights", netuid)
        found = _values(ask, [*keys.values(), identity, noted, whole], at)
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
        withheld=withheld(found[noted], runtime) or 0.0,
        split=split(found[whole], runtime),
    )


def _returned_values(ask: Ask, keys: list[str], at: str) -> dict[str, bytes | None]:
    """Keep an omitted row distinct from a row whose storage value is unset."""
    if not keys:
        return {}
    answer = ask("state_queryStorageAt", [keys, at])
    return {key: None if value is None else bytes.fromhex(value[2:]) for key, value in answer[0]["changes"]}


def _values(ask: Ask, keys: list[str], at: str) -> dict[str, bytes | None]:
    found = _returned_values(ask, keys, at)
    return {key: found[key] for key in keys}  # an item without an answer is an error, not an unset one


def _several(ask: Ask, asked: Iterable[tuple[list[str], str]]) -> list[dict[str, bytes | None]]:
    """``_values`` for several blocks: each time the keys and the hash of the block."""
    asked = list(asked)
    given = iter(_answers_to(ask, [("state_queryStorageAt", [keys, at]) for keys, at in asked if keys]))
    return [_values(lambda method, params: next(given), keys, at) for keys, at in asked]


def _answers_to(ask: Ask, asked: Sequence[tuple[str, list]]) -> list[object]:
    """The answers to several questions that do not wait for each other.

    Threads ask them, and ``node`` puts what they ask into few requests. Where there are no threads, in a browser, the
    one who asks takes a list itself: it has ``many``.
    """
    if many := getattr(ask, "many", None):
        return many(asked)
    with ThreadPoolExecutor(max(1, min(AT_ONCE, len(asked)))) as pool:
        return list(pool.map(lambda one: ask(*one), asked))


# --------------------------------------------------------------------------
# reading what it says
# --------------------------------------------------------------------------


def _other_shape(name: str, runtime: int | None) -> ChainError:
    here = "" if runtime is None else f" (runtime {runtime})"
    return ChainError(
        f"{name} has another shape on this chain{here} than this version of the tool knows "
        f"(runtime {KNOWN_RUNTIME}): nothing about the subnet was checked"
    )


def split(data: bytes | None, runtime: int | None = None) -> Split | None:
    """SubnetEmissionWeights: five numbers in parts of 2^64 - 1. None: the chain does not have it, or not yet."""
    if data is None:
        return None
    if len(data) == 41 and data[0] == 5 << 2:
        parts = struct.unpack("<5Q", data[1:])
        if sum(parts) <= _ALL:
            return Split(*(round(part / _ALL, 4) for part in parts))
    raise _other_shape("SubnetEmissionWeights", runtime)


def withheld(data: bytes | None, runtime: int | None = None) -> float | None:
    """MinerBurned, a number with 32 bits behind the point: a part of the miners' part, and not of all."""
    if data is None:
        return None
    if len(data) != 16:
        raise _other_shape("MinerBurned", runtime)
    return min(1.0, round(int.from_bytes(data, "little") / 2**32, 4))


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


_GITHUB = re.compile(r"(?i)github\.com[/:](?!orgs/)([\w.-]+)/([\w.-]+?)(?:\.git)?(?:[/#?\s]|$)")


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


def _slug(address: str) -> str:
    """owner/name of a repository on GitHub, or nothing."""
    found = _GITHUB.search(address)
    return f"{found[1]}/{found[2]}".lower() if found else ""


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
    kept = kept.replace("](", "] (")  # a link of Markdown shows other words than where it leads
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
