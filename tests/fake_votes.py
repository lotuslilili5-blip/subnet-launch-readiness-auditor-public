"""A subnet with validators that is not there: what the chain stores of their scores, in the shapes of the real one."""

from __future__ import annotations

import hashlib
import struct
from collections.abc import Mapping, Sequence

from auditor.chain import KNOWN_RUNTIME, storage_key, twox
from auditor.update.receipt import TIME_KEY
from tests.fake_chain import text

HEAD = 9_821_433
SINCE = 210  # blocks from the last payout to the newest block
PAID_AT = HEAD - SINCE
SCORED = PAID_AT - 50


def account(number: int) -> bytes:
    return bytes([number]) * 32


def block_hash(block: int) -> str:
    return f"0x{block:064x}"


def key(name: str, *parts: bytes) -> str:
    return "0x" + (twox(b"SubtensorModule", 2) + twox(name.encode(), 2) + b"".join(parts)).hex()


def held(who: bytes) -> bytes:
    return hashlib.blake2b(who, digest_size=16).digest() + who


def u16(number: int) -> bytes:
    return struct.pack("<H", number)


def many(kind: str, values: Sequence) -> bytes:
    size = len(values) << 2
    head = bytes([size]) if len(values) < 64 else (size | 1).to_bytes(2, "little")
    return head + b"".join(
        struct.pack("<" + kind, *(one if isinstance(one, tuple) else (one,))) for one in values
    )


def payout(index: int, got: Sequence[int]) -> bytes:
    """The chain's record of a payout, as it stands among the events of its block."""
    return b"\2\7\x6f" + u16(index) + many("Q", got) + b"\0"


class Votes:
    """``ask`` for subnet 7. Neuron ``n`` belongs to ``accounts[n]``; the subnet to account 1, with neuron 0.

    ``scores``: neuron -> its scores; ``powers``: neuron -> its part of all scoring power, as the chain rounds it.
    """

    def __init__(
        self,
        accounts: Sequence[int],
        powers: Mapping[int, float],
        scores: Mapping[int, Mapping[int, int]],
        booked: Mapping[int, float] | None = None,
        *,
        netuid: int = 7,
        name: str = "Seven",
        names: Mapping[int, str] | None = None,
        scored: Mapping[int, int] | None = None,
        registered: Mapping[int, int] | None = None,
        permits: Sequence[int] | None = None,
        lent: (
            Mapping[int, Mapping[int, float]] | None
        ) = None,  # neuron -> account of the hotkey that lends -> TAO on root
        single: bool = False,
        second: Mapping[int, Mapping[int, int]] | None = None,  # the scores of a second mechanism
        parts: Sequence[int] = (),
        keeps: int = 10**6,  # so many blocks back it knows
        hidden: bool = True,
        born: int = 5_228_683,
        locked: Mapping[int, float] | None = None,  # account of a hotkey -> alpha, just locked for it
        moves: int | None = None,  # the owner has announced to move its account, from this block on
        started: bool = True,
    ) -> None:
        n, self.asked, self.keeps = len(accounts), [], keeps
        scored = {u: SCORED for u in range(n)} | dict(scored or {})
        permits = list(powers) if permits is None else permits
        i = u16(netuid)
        one = lambda number, size: number.to_bytes(size, "little")  # noqa: E731
        put = {
            storage_key("NetworksAdded", netuid): one(1, 1),
            storage_key("SubnetworkN", netuid): one(n, 2),
            storage_key("NetworkRegisteredAt", netuid): one(born, 8),
            storage_key("BlocksSinceLastStep", netuid): one(SINCE, 8),
            storage_key("StakeWeight", netuid): many(
                "H", [round(powers.get(u, 0) * 65535) for u in range(n)]
            ),
            storage_key("LastUpdate", netuid): many("Q", [scored[u] for u in range(n)]),
            storage_key("SubnetOwner", netuid): account(1),
            storage_key("SubnetOwnerHotkey", netuid): account(100),
            storage_key("CommitRevealWeightsEnabled", netuid): one(hidden, 1),
            storage_key("SubnetTAO", netuid): one(30_000 * 10**9, 8),
            storage_key("SubnetAlphaIn", netuid): one(3_000_000 * 10**9, 8),
            storage_key("SubnetIdentitiesV3", netuid, "blake2"): text(name) + text("") + text(""),
            key("TaoWeight"): one(round(0.18 * (2**64 - 1)), 8),
            TIME_KEY: one(1_798_460_000_000, 8),
        }
        if started:
            put[storage_key("SubtokenEnabled", netuid)] = one(1, 1)
        if single:
            put[storage_key("SubnetEpochConsensus", netuid)] = one(1, 1)
        if booked is not None:
            put[storage_key("Incentive", netuid)] = many(
                "H", [round(booked.get(u, 0) * 65535) for u in range(n)]
            )
        for u, who in enumerate(accounts):
            put[key("Keys", i, u16(u))] = account(100 + u)
            put[key("Owner", held(account(100 + u)))] = account(who)
            put[key("BlockAtRegistration", i, u16(u))] = one((registered or {}).get(u, 1000), 8)
        for who, said in (names or {}).items():
            put[key("IdentitiesV2", held(account(who)))] = text(said) + text("") * 6
        for u, row in scores.items():
            put[key("Weights", i, u16(u))] = many("HH", list(row.items()))
        if second is not None:
            other = u16(netuid + 4096)
            put[storage_key("MechanismCountCurrent", netuid, "twox64")] = one(2, 1)
            put[storage_key("MechanismEmissionSplit", netuid, "twox64")] = many("H", list(parts))
            put[key("LastUpdate", other)] = many("Q", [scored[u] for u in range(n)])
            for u, row in second.items():
                put[key("Weights", other, u16(u))] = many("HH", list(row.items()))
        whole = 1_000_000 * 10**9  # the counted power of all, in alpha
        for u, share in powers.items():
            given = (lent or {}).get(u, {})
            from_root = sum(given.values()) * 0.18
            put[key("TotalHotkeyAlpha", held(account(100 + u)), i)] = one(
                max(0, round(share * whole - from_root * 10**9)), 8
            )
            if given:
                put[key("ParentKeys", held(account(100 + u)), i)] = many(
                    "Q32s", [(2**64 - 1, account(who)) for who in given]
                )
            for who, tao in given.items():
                put[key("TotalHotkeyAlpha", held(account(who)), u16(0))] = one(round(tao * 10**9), 8)
        put[storage_key("SubnetAlphaOut", netuid)] = one(1_000_000 * 10**9, 8)
        put[key("MaturityRate")] = one(311_622, 8)
        for who, alpha in (locked or {}).items():
            put[key("HotkeyLock", i, held(account(who)))] = struct.pack(
                "<Q16sQ", round(alpha * 1e9), bytes(16), HEAD
            )
        if moves:
            who = account(1)
            put[key("ColdkeySwapAnnouncements", twox(who, 1) + who)] = struct.pack("<I32x", moves)
        self.stored = put
        self.permits = {True: many("?", [u in permits for u in range(n)]), False: many("?", [False] * n)}
        self.permit_key = storage_key("ValidatorPermit", netuid)

    def __call__(self, method: str, params: list) -> object:
        self.asked.append((method, params))
        if method == "chain_getFinalizedHead":
            return block_hash(HEAD)
        if method == "chain_getBlockHash":
            asked = params[0]
            return [block_hash(one) for one in asked] if isinstance(asked, list) else block_hash(asked)
        block = int(params[-1], 16)
        if HEAD - block > self.keeps:
            from auditor.chain import ChainError

            raise ChainError("the node gave no answer that can be read: State already discarded for BlockId")
        if method == "chain_getHeader":
            return {"number": hex(block)}
        if method == "state_getRuntimeVersion":
            return {"specVersion": KNOWN_RUNTIME}
        if method == "state_getKeysPaged":
            prefix, most, after, _ = params
            return sorted(one for one in self.stored if one.startswith(prefix) and one > (after or ""))[:most]
        assert method == "state_queryStorageAt", method
        # the round itself writes the permits of the next one: those that counted stand in the block before
        stored = self.stored | {self.permit_key: self.permits[block != PAID_AT]}
        found = {one: stored.get(one) for one in params[0]}
        return [
            {"changes": [[one, None if told is None else "0x" + told.hex()] for one, told in found.items()]}
        ]


class Together:
    """Several of these on one chain. Their neurons of one number belong to the same account."""

    def __init__(self, *subnets: Votes) -> None:
        self.subnets = subnets

    def __call__(self, method: str, params: list) -> object:
        told = [one(method, params) for one in self.subnets]
        if method == "state_getKeysPaged":
            return sorted({key for keys in told for key in keys})
        if method != "state_queryStorageAt":
            return told[0]
        known = [dict(one[0]["changes"]) for one in told]
        return [{"changes": [[key, next((k[key] for k in known if k[key]), None)] for key in params[0]]}]


class Steps:
    """``ask`` for one subnet with several payouts: block of the payout -> (the votes, rao of alpha for all miners).

    Each ``Votes`` says how things stood from that payout on, and who had taken which place by then, in the block it says.
    What is taken in the block of a payout is taken after it: the one before is paid once more, and its share is wiped.
    ``rules``: what is stored from the last payout on.
    """

    def __init__(self, steps: Mapping[int, tuple[Votes, int]], netuid: int = 7, **rules: bytes) -> None:
        self.steps, self.netuid, self.asked = dict(sorted(steps.items())), netuid, []
        self.rules = rules  # name of a rule -> what is stored from the last payout on

    def stored(self, block: int) -> dict[str, bytes | None]:
        from auditor.why import EVENTS

        first = min(self.steps)
        last = max(
            (one for one in self.steps if one <= block), default=first - 360
        )  # one more before the first
        votes, whole = self.steps.get(last) or self.steps[first]
        one = lambda number, size: number.to_bytes(size, "little")  # noqa: E731
        stored = dict(votes.stored)
        count = int.from_bytes(stored[storage_key("SubnetworkN", self.netuid)], "little")
        coming, taken = next((self.steps[one][0].stored for one in self.steps if one > block), stored), []
        if block + 1 in self.steps:  # places are closed before a payout, too
            left = int.from_bytes(coming[storage_key("SubnetworkN", self.netuid)], "little")
            for uid in range(left, count):
                del stored[key("Keys", u16(self.netuid), u16(uid))]
            count = min(count, left)
        for uid in range(count):
            since, whose = (key(name, u16(self.netuid), u16(uid)) for name in ("BlockAtRegistration", "Keys"))
            if last < int.from_bytes(coming.get(since) or b"", "little") <= block:
                stored[since], stored[whose] = coming[since], coming[whose]
            if int.from_bytes(stored.get(since) or b"", "little") == block:
                taken.append(uid)
            hotkey = stored[whose]
            stored[key("Uids", u16(self.netuid), held(hotkey))] = u16(uid)
        stored[storage_key("BlocksSinceLastStep", self.netuid)] = one(block - last, 8)
        stored[storage_key("LastMechansimStepBlock", self.netuid)] = one(last, 8)
        stored[storage_key("LastUpdate", self.netuid)] = many("Q", [last - 50] * count)
        stored[storage_key("ValidatorPermit", self.netuid)] = votes.permits[True]
        stored[TIME_KEY] = one((1_798_460_000 - (HEAD - block) * 12) * 1000, 8)
        if block == last:
            stored[EVENTS] = b"\4"
            split = stored.get(storage_key("MechanismEmissionSplit", self.netuid, "twox64")) or b""
            sizes = struct.unpack(f"<{len(split) // 2}H", split[1:]) or (1,)
            for mechanism, size in enumerate(sizes):
                shares = [
                    share
                    for (share,) in struct.iter_unpack(
                        "<H", stored[key("Incentive", u16(self.netuid + 4096 * mechanism))][1:]
                    )
                ]
                mine = whole * size // sum(sizes)
                stored[EVENTS] += payout(
                    self.netuid + 4096 * mechanism, [mine * share // (sum(shares) or 1) for share in shares]
                )
                for uid in taken:
                    shares[uid] = 0
                stored[key("Incentive", u16(self.netuid + 4096 * mechanism))] = many("H", shares)
        stored[storage_key("RegistrationsThisBlock", self.netuid)] = one(len(taken), 2)
        if last == max(self.steps):
            stored |= {storage_key(name, self.netuid): value for name, value in self.rules.items()}
        return stored

    def __call__(self, method: str, params: list) -> object:
        self.asked.append((method, params))
        if method != "state_queryStorageAt":
            return next(iter(self.steps.values()))[0](method, params)
        stored = self.stored(int(params[-1], 16))
        found = {one: stored.get(one) for one in params[0]}
        return [
            {"changes": [[one, None if told is None else "0x" + told.hex()] for one, told in found.items()]}
        ]
