"""The rules of a subnet as the chain holds them: how they stand, how the other subnets set them, and when each changed.

An owner can change most of them at any time, and nobody is told. The chain is only read; no key is needed.
"""

from __future__ import annotations

import argparse
import json
import struct
import time
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass

from auditor.accounts import address, list_in, number_in
from auditor.chain import (
    RAO,
    Ask,
    ChainError,
    _identity,
    _other_shape,
    _several,
    _values,
    node,
    plain,
    storage_key,
    twox,
)
from auditor.invocation import reading, started_as
from auditor.scores import DAY, HISTORY, _readable, _until, numbers

SCHEMA = "slra-rules/1"
TIME_KEY = "0x" + (twox(b"Timestamp", 2) + twox(b"Now", 2)).hex()
_UPGRADE = "0x" + (twox(b"System", 2) + twox(b"LastRuntimeUpgrade", 2)).hex()
_ALL, _PART, _ONE = (1 << 64) - 1, 65535, 1 << 64
_KEYS = 1000  # that one question may name

Book = Mapping[int, Mapping[str, "bytes | None"]]  # subnet -> item of the chain -> what is stored
Key = tuple[int, str]
Span = tuple[
    Key, int, "bytes | None", int, "bytes | None"
]  # a rule, a block, its value there, a later one, its value


def _much(value: float) -> str:
    return f"{value:,.9f}".rstrip("0").rstrip(".") or "0"


def _tao(value: int) -> str:
    return "no limit" if value == _ALL else f"{_much(round(value / RAO, 6) or value / RAO)} TAO"


def _length(blocks: float) -> str:
    seconds = blocks * 12
    for size, name, most in (
        (1, "seconds", 60),
        (60, "minutes", 7200),
        (3600, "hours", 172_800),
        (86_400, "days", 0),
    ):
        if seconds < most or not most:
            long = f"{seconds / size:.1f}".removesuffix(".0") if size > 3600 else f"{seconds / size:.0f}"
            break
    return f"{long} {name}"


def _blocks(value: int) -> str:
    return f"{value:,} block{'' if value == 1 else 's'} ({_length(value)})"


def _payouts(value: float) -> str:
    return f"{_much(value)} payout period{'' if value == 1 else 's'}"


def _percent(value: float) -> str:
    return f"{value * 100:.1f}".removesuffix(".0") + " %"


def _parts(parts: tuple[int, ...]) -> dict[str, str]:
    names = ("burned", "recycled", "owner", "validators", "miners")
    told = {name: _percent(part / _ALL) for name, part in zip(names, parts, strict=True)}
    return told | {"gamma of other subnets": _percent(max(0, 1 - sum(parts) / _ALL))}


def _split(parts: tuple[int, ...]) -> str:
    return ", ".join(f"{name} {part}" for name, part in _parts(parts).items() if part != "0 %") or "nobody"


def _shares(parts: tuple[int, ...] | None) -> str:
    if not parts or not sum(parts):
        return "in equal parts"
    return " and ".join(_percent(part / sum(parts)) for part in parts)


def _words(*words: str) -> Callable[[int], str]:
    return lambda value: words[value]


_OFF_ON = _words("no", "yes")
_SIZES = {"flag": 1, "u8": 1, "u16": 2, "u32": 4, "u64": 8, "fixed": 16, "pair": 4, "who": 32, "split": 41}


@dataclass(frozen=True)
class Rule:
    """One item of the chain. ``default``: what the chain takes where a subnet has nothing stored."""

    item: str
    kind: str
    default: object
    how: Callable  # to say the value
    whom: str  # miners, validators, both, holders of the subnet's alpha, or all of these
    name: str
    means: str
    hasher: str = "identity"
    root: bool = False  # an owner cannot set it directly
    most: int = 0  # of a choice: the number of the last one


def _choice(
    item: str, default: int, words: tuple[str, ...], whom: str, name: str, means: str, **more
) -> Rule:
    return Rule(item, "u8", default, _words(*words), whom, name, means, most=len(words) - 1, **more)


RULES = (
    # getting in
    _choice(
        "NetworkRegistrationAllowed",
        1,
        ("closed", "open"),
        "all",
        "Buying a place",
        "Whether a place can be bought. While it is closed the subnet gets no new alpha, so nobody is paid.",
    ),
    _choice(
        "NetworkPowRegistrationAllowed",
        0,
        ("closed", "open"),
        "both",
        "A place for proof of work",
        "Whether a place can be had for computing work instead of a price.",
    ),
    Rule(
        "MinBurn",
        "u64",
        500_000,
        _tao,
        "both",
        "Lowest price of a place",
        "The price falls to this, and no further.",
    ),
    Rule(
        "MaxBurn",
        "u64",
        100 * RAO,
        _tao,
        "both",
        "Highest price of a place",
        "The price rises to this, and no further.",
    ),
    Rule(
        "BurnHalfLife",
        "u16",
        360,
        _blocks,
        "both",
        "The price halves within",
        "How fast the price falls while nobody buys a place.",
    ),
    Rule(
        "BurnIncreaseMult",
        "fixed",
        round(1.26 * _ONE),
        lambda value: _much(round(value / _ONE, 6)),
        "both",
        "Each sale multiplies the price by",
        "How fast the price rises while places are bought.",
    ),
    Rule(
        "CollateralLockShare",
        "u16",
        0,
        lambda value: _percent(value / _PART),
        "both",
        "Part of the price that is kept as a pledge",
        "It is not burned but locked as the buyer's own stake. Only what the buyer earns sets it free: who earns nothing "
        "never gets it back.",
    ),
    Rule(
        "CollateralDrainRatio",
        "fixed",
        _ONE,
        lambda value: _much(round(value / _ONE, 6)),
        "both",
        "Pledge that comes free for each alpha earned",
        "The higher it is, the sooner the whole pledge is free. A change does not touch pledges that are there.",
    ),
    Rule(
        "MaxRegistrationsPerBlock",
        "u16",
        1,
        _much,
        "both",
        "Places for proof of work in one block, at most",
        "Places that are bought in that block count too, but buyers are not refused.",
        root=True,
    ),
    Rule(
        "MaxAllowedUids",
        "u16",
        256,
        _much,
        "both",
        "Places",
        "For miners and validators together. Once all are taken, each new one pushes out the one that earns least.",
    ),
    Rule(
        "ImmunityPeriod",
        "u16",
        4096,
        _blocks,
        "both",
        "A newcomer cannot be pushed out for",
        "The time in which a new miner has to begin to earn. If nearly all places are held by newcomers, it does not help.",
    ),
    Rule(
        "ImmuneOwnerUidsLimit",
        "u16",
        1,
        _much,
        "both",
        "The owner's places that are never lost",
        "So many neurons of the owner cannot be pushed out.",
    ),
    # what is paid
    Rule(
        "SubnetEmissionWeights",
        "split",
        # 18 %, 41 % and 41 %, as the chain has rounded them
        (0, 0, 3_320_329_489_486_196_244, 7_563_207_292_111_677_685, 7_563_207_292_111_677_686),
        _split,
        "all",
        "Who gets the new alpha",
        "Out of the validators' part, those who stake on root are paid first.",
    ),
    _choice(
        "RecycleOrBurn",
        0,
        ("burned", "recycled"),
        "holders",
        "Pay of the owner's own miners is",
        "The chain pays nothing to miners that belong to the owner. Recycled alpha can be given out later, burned alpha cannot.",
    ),
    Rule(
        "MechanismCountCurrent",
        "u8",
        1,
        _much,
        "both",
        "Ways of scoring",
        "Each has scores of its own, and pays out a part of what miners and validators get.",
        hasher="twox64",
    ),
    Rule(
        "MechanismEmissionSplit",
        "parts",
        None,
        _shares,
        "both",
        "How the ways of scoring share the pay",
        "It matters only with more than one way of scoring.",
        hasher="twox64",
    ),
    # scoring
    _choice(
        "SubnetEpochConsensus",
        0,
        ("all validators together", "the validator with the most stake"),
        "both",
        "Whose scores decide the pay",
        "If it is the validator with the most stake, the scores of all others do not count, and the rules on bonds, on the "
        "backing of a score and on how long scores count have no effect.",
    ),
    Rule(
        "Tempo",
        "u16",
        360,
        _blocks,
        "both",
        "Blocks between two payouts",
        "Miners and validators are paid once in this time.",
    ),
    _choice(
        "CommitRevealWeightsEnabled",
        1,
        ("open at once", "sealed at first"),
        "validators",
        "Scores are",
        "While scores are sealed, no other validator can copy them.",
    ),
    Rule(
        "RevealPeriodEpochs",
        "u64",
        1,
        _payouts,
        "validators",
        "Sealed scores are opened after",
        "It matters only while scores are sealed.",
        hasher="twox64",
    ),
    Rule(
        "WeightsVersionKey",
        "u64",
        0,
        lambda value: str(value) if value else "any",
        "validators",
        "Lowest version of the validator's program",
        "Scores that are sent with a lower number are refused.",
    ),
    Rule(
        "WeightsSetRateLimit",
        "u64",
        100,
        _blocks,
        "validators",
        "Scores can be sent again after",
        "Scores that come sooner are refused.",
        root=True,
    ),
    Rule(
        "MinAllowedWeights",
        "u16",
        1024,
        _much,
        "validators",
        "Neurons that must be scored, at least",
        "If there are fewer neurons, all of them.",
    ),
    Rule(
        "MaxAllowedValidators",
        "u16",
        128,
        _much,
        "validators",
        "Validators, at most",
        "Those with the most stake. It becomes 1 when an owner lets the strongest alone decide.",
        root=True,
    ),
    Rule(
        "ActivityCutoffFactorMilli",
        "u32",
        13_889,
        lambda value: _payouts(value / 1000),
        "validators",
        "Scores count for",
        "A validator that sends no new ones for longer is left out.",
    ),
    Rule(
        "MinChildkeyTakePerSubnet",
        "u16",
        0,
        lambda value: _percent(value / _PART),
        "validators",
        "Fee on lent stake, at least",
        "What a validator keeps of the earnings of the stake that others lend to it.",
    ),
    Rule(
        "Kappa",
        "u16",
        32_767,
        lambda value: _percent(value / _PART),
        "validators",
        "Stake that must back a score",
        "What anybody gives beyond that score is cut off.",
        root=True,
    ),
    # the validators' own pay
    _choice(
        "Yuma3On",
        0,
        ("classic Yuma", "Yuma 3"),
        "validators",
        "Bonds are worked out by",
        "Bonds decide what a validator earns.",
        hasher="blake2",
    ),
    Rule(
        "BondsMovingAverage",
        "u64",
        900_000,
        lambda value: _percent(value / 1_000_000),
        "validators",
        "Part of a bond that stays at each payout",
        "The higher it is, the longer it pays to have found a good miner early. With liquid alpha each bond has a speed "
        "of its own instead.",
    ),
    Rule(
        "BondsPenalty",
        "u16",
        _PART,
        lambda value: _percent(value / _PART),
        "validators",
        "Scores beyond the consensus are left out of bonds by",
        "At 100 % they earn no bond at all.",
    ),
    _choice(
        "BondsResetOn",
        0,
        ("no", "yes"),
        "both",
        "A miner can wipe the bonds to itself",
        "It does so with a mark in the data that it publishes on the chain.",
    ),
    _choice(
        "LiquidAlphaOn",
        0,
        ("no", "yes"),
        "validators",
        "Each bond moves at a speed of its own",
        "Known as liquid alpha. It works only with Yuma 3.",
        hasher="blake2",
    ),
    Rule(
        "AlphaValues",
        "pair",
        (45_875, 58_982),
        lambda pair: f"{_much(round(pair[0] / _PART, 2))} to {_much(round(pair[1] / _PART, 2))}",
        "validators",
        "Speed of a bond with liquid alpha",
        "It matters only with liquid alpha.",
    ),
    _choice(
        "LiquidAlphaConsensusMode",
        2,
        ("this payout", "the payout before", "chosen by the chain"),
        "validators",
        "With liquid alpha a bond follows the consensus of",
        "It matters only with liquid alpha.",
    ),
    Rule(
        "ServingRateLimit",
        "u64",
        50,
        _blocks,
        "miners",
        "A miner can publish its address again after",
        "A new address that comes sooner is refused.",
    ),
    # the subnet and its alpha
    _choice(
        "SubtokenEnabled",
        0,
        ("not yet", "yes"),
        "all",
        "Started",
        "Its owner starts it, once. Before that its alpha cannot be traded, and nobody is paid.",
    ),
    _choice(
        "SubnetEmissionEnabled",
        1,
        ("no", "yes"),
        "holders",
        "The network adds TAO to its pool",
        "Miners and validators are paid either way.",
        root=True,
    ),
    _choice(
        "TransferToggle",
        1,
        ("no", "yes"),
        "holders",
        "Stake can be handed to another account",
        "Selling it is not affected.",
    ),
    _choice(
        "OwnerCutAutoLockEnabled",
        0,
        ("no", "yes"),
        "holders",
        "The owner's part is locked as it comes in",
        "Locked alpha cannot be sold at once.",
    ),
    _choice(
        "SubnetGammaEnabled",
        0,
        ("no", "yes"),
        "holders",
        "Its alpha can be turned into gamma",
        "Gamma pays for the subnet's service. The alpha is burned for it, and the network has to allow it too.",
    ),
    Rule(
        "SubnetOwner",
        "who",
        bytes(32),
        address,
        "all",
        "Owner",
        "The account that can change most of these rules. It can move to another account, or lose the subnet to whoever "
        "locks more alpha.",
        root=True,
    ),
    Rule(
        "SubnetOwnerHotkey",
        "who",
        bytes(32),
        address,
        "holders",
        "The owner's own neuron",
        "Its key gets the owner's part.",
    ),
)
_BY_ITEM = {rule.item: rule for rule in RULES}
_GROUPS = (
    ("all", "For everybody"),
    ("both", "For miners and validators"),
    ("miners", "For miners"),
    ("validators", "For validators"),
    ("holders", "For those who hold its alpha"),
)


@dataclass(frozen=True)
class Change:
    netuid: int
    item: str
    block: int  # the first one with the new value
    moment: int
    before: bytes | None
    after: bytes | None

    @property
    def rule(self) -> Rule:
        return _BY_ITEM[self.item]

    @property
    def said(self) -> tuple[str, str]:
        key = (self.netuid, self.item)
        return _says(key, self.before), _says(key, self.after)

    @property
    def moved(self) -> list[tuple[str, str, str]]:
        """What is different now: of a split the parts that moved, each with its name, of another rule all of it."""
        if self.rule.kind != "split":
            return [("", *self.said)]
        old, new = (_parts(read(self.rule, raw)) for raw in (self.before, self.after))
        return [(part, old[part], new[part]) for part in old if old[part] != new[part]]

    @property
    def readable(self) -> bool:
        """An upgrade of the chain can store a rule in another way: what was written before is then not understood."""
        try:
            return bool(self.said)
        except ChainError:
            return False


def note(one: Change, every: Iterable[Change]) -> str:
    """What to say beside a change that no owner can make directly. ``every``: the changes among which it stands."""
    if not one.rule.root or one.item == "SubnetOwner":
        return ""
    with_it = {other.item for other in every if (other.netuid, other.block) == (one.netuid, one.block)}
    if one.item == "MaxAllowedValidators" and "SubnetEpochConsensus" in with_it:
        return f'which the chain did with the owner\'s change of "{_BY_ITEM["SubnetEpochConsensus"].name}"'
    return "not an owner's setting"


def words(change: Change, mark: str = "") -> str:
    return ", ".join(f"{part} {old} → {mark}{new}{mark}".strip() for part, old, new in change.moved)


def read(rule: Rule, data: bytes | None, runtime: int | None = None) -> object:
    """The value behind what is stored; what the chain takes itself if nothing is."""
    if data is None:
        return rule.default
    try:
        if rule.kind == "parts":
            return tuple(part for (part,) in list_in(data, "H"))
        if len(data) != _SIZES[rule.kind] or rule.kind == "split" and data[0] != 5 << 2:
            raise ValueError
        if rule.kind == "who":
            return data
        if rule.kind == "pair":
            return struct.unpack("<2H", data)
        if rule.kind == "split":
            parts = struct.unpack("<5Q", data[1:])
            if sum(parts) > _ALL:
                raise ValueError
            return parts
        value = int.from_bytes(data, "little")
        if rule.most and value > rule.most:
            raise ValueError
        return value
    except (ValueError, IndexError, struct.error):
        raise _other_shape(rule.item, runtime) from None


def said(rule: Rule, value: object) -> str:
    return rule.how(value)


# --------------------------------------------------------------------------
# reading the chain
# --------------------------------------------------------------------------


def _key(key: Key) -> str:
    netuid, item = key
    return storage_key(item, netuid, _BY_ITEM[item].hasher if item in _BY_ITEM else "identity")


def _all(ask: Ask, keys: Iterable[str], at: str) -> dict[str, bytes | None]:
    return _each(ask, [(keys, at)])[0]


def _each(ask: Ask, wanted: Iterable[tuple[Iterable[str], str]]) -> list[dict[str, bytes | None]]:
    """What is stored under any number of keys, each time in another block."""
    wanted = [(list(keys), at) for keys, at in wanted]
    some = [
        (number, keys[first : first + _KEYS], at)
        for number, (keys, at) in enumerate(wanted)
        for first in range(0, len(keys), _KEYS)
    ]
    found: list[dict[str, bytes | None]] = [{} for _ in wanted]
    told = _several(ask, [(keys, at) for _, keys, at in some])
    for (number, _, _), one in zip(some, told, strict=True):
        found[number] |= one
    return found


def book(ask: Ask, netuids: Iterable[int], at: str) -> dict[int, dict[str, bytes | None]]:
    """Every rule of these subnets at this block, and under NetworkRegisteredAt the block in which each began."""
    return _books(ask, [(netuids, at)])[0]


def _books(ask: Ask, wanted: Iterable[tuple[Iterable[int], str]]) -> list[dict[int, dict[str, bytes | None]]]:
    items = [rule.item for rule in RULES] + ["NetworkRegisteredAt"]
    wanted = [(list(netuids), at) for netuids, at in wanted]
    key = {(netuid, item): _key((netuid, item)) for some, _ in wanted for netuid in some for item in items}
    found = _each(
        ask, [([key[netuid, item] for netuid in some for item in items], at) for some, at in wanted]
    )
    return [
        {netuid: {item: there[key[netuid, item]] for item in items} for netuid in some}
        for (some, _), there in zip(wanted, found, strict=True)
    ]


def names(ask: Ask, netuids: Iterable[int], at: str) -> dict[int, str]:
    keys = {netuid: storage_key("SubnetIdentitiesV3", netuid, "blake2") for netuid in netuids}
    found = _all(ask, keys.values(), at)
    return {netuid: _identity(found[key])[0] for netuid, key in keys.items()}


def born(some: Mapping[str, bytes | None]) -> int:
    return number_in(some["NetworkRegisteredAt"], 8)


def _hashes(ask: Ask, blocks: Iterable[int]) -> dict[int, str]:
    asked = sorted(set(blocks))
    return dict(zip(asked, map(str, ask("chain_getBlockHash", [asked])), strict=True)) if asked else {}


def changes(ask: Ask, spans: Iterable[Span]) -> list[Change]:
    """The block of each change, the newest first.

    What came and went between the two blocks of a span is not seen. What an upgrade of the chain itself wrote is left
    out, and so is a value that says the same as before.
    """
    found: list[Span] = []
    hashes: dict[int, str] = {}
    left = [one for one in spans if one[2] != one[4]]
    while left:
        found += [one for one in left if one[3] - one[1] <= 1]
        left = [one for one in left if one[3] - one[1] > 1]
        # A few are cut in four, and the blocks of three rounds are named at once: that saves waiting. Many are halved: that
        # saves questions, and a public node counts how much of the past it has to look up.
        few = len({(one[1], one[3]) for one in left}) <= 8
        parts, rounds = (4, 3) if few else (2, 1)
        middle: dict[int, list[Key]] = {}
        for key, first, _, last, _ in left:
            for at in _between(first, last, parts):
                middle.setdefault(at, []).append(key)
        if middle.keys() - hashes.keys():
            hashes = _hashes(ask, {at for one in left for at in _between(one[1], one[3], parts, rounds)})
        told = _each(ask, [([_key(key) for key in keys], hashes[at]) for at, keys in middle.items()])
        held = dict(zip(middle, told, strict=True))
        pieces = []
        for key, at, was, last, new in left:
            for block in (*_between(at, last, parts), last):
                now = new if block == last else held[block][_key(key)]
                pieces += [(key, at, was, block, now)] if now != was else []
                at, was = block, now
        left = pieces
    blocks = {one[3] for one in found}
    hashes = _hashes(ask, {block - back for block in blocks for back in (0, 1)})
    told = dict(
        zip(hashes, _several(ask, [([TIME_KEY, _UPGRADE], at) for at in hashes.values()]), strict=True)
    )
    result = [
        Change(*key, block, number_in(told[block][TIME_KEY], 8) // 1000, old, new)
        for key, _, old, block, new in found
        if told[block][_UPGRADE] == told[block - 1][_UPGRADE]
    ]
    result = [one for one in result if one.readable and one.said[0] != one.said[1]]
    order = {rule.item: number for number, rule in enumerate(RULES)}
    return sorted(result, key=lambda one: (-one.block, one.netuid, order[one.item]))


def _between(first: int, last: int, parts: int, rounds: int = 1) -> list[int]:
    """The blocks that cut a span into so many parts, or fewer if it is short; with more rounds, each part again."""
    cuts = sorted({first + (last - first) * number // parts for number in range(1, parts)} - {first})
    if rounds > 1:
        cuts += [
            at
            for one, other in zip([first, *cuts], [*cuts, last], strict=True)
            for at in _between(one, other, parts, rounds - 1)
        ]
    return cuts


def history(ask: Ask, netuids: Iterable[int], first: int, last: int, now: Book | None = None) -> list[Change]:
    """What changed on these subnets from the block ``first`` to the block ``last``, by one reading of each day."""
    netuids = sorted(netuids)
    at = _hashes(ask, [last])[last]
    now = now or book(ask, netuids, at)
    began = {netuid: born(now[netuid]) for netuid in netuids}
    blocks = sorted(
        {last, *range(last - DAY, first, -DAY), first, *(one for one in began.values() if one > first)}
    )
    hashes = _hashes(ask, blocks)
    there = {block: [one for one in netuids if began[one] <= block] for block in blocks}
    books = dict(zip(blocks, _books(ask, [(there[one], hashes[one]) for one in blocks]), strict=True))
    spans: list[Span] = []
    for one, other in zip(blocks, blocks[1:], strict=False):
        for netuid in there[one]:
            for item, old in books[one][netuid].items():
                if item in _BY_ITEM and old != books[other][netuid][item]:
                    spans.append(((netuid, item), one, old, other, books[other][netuid][item]))
    return changes(ask, spans)


def _says(key: Key, data: bytes | None) -> str:
    rule = _BY_ITEM[key[1]]
    return said(rule, read(rule, data))


def common(rule: Rule, books: Book) -> list[tuple[str, int]]:
    """What the subnets have, and how many of them; the most frequent first."""
    return Counter(said(rule, read(rule, one[rule.item])) for one in books.values()).most_common()


# --------------------------------------------------------------------------
# one subnet, for its owner and for whoever wants to join it
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Found:
    network: str
    netuid: int
    name: str
    block: int
    moment: int
    books: Book  # of all subnets
    days: int  # looked back
    changes: tuple[Change, ...] | None  # None: the node does not know the past


def look(ask: Ask, netuid: int, network: str = "finney", days: int = 30) -> Found:
    if not 0 < netuid <= 0xFFFF:
        raise ChainError("the subnet must be a number from 1 to 65535")
    with _readable():
        block, head = _until(ask, None)
        every = numbers(ask, head)
        if netuid not in every:
            raise ChainError(f"there is no subnet {netuid} on {network}")
        books = book(ask, every, head)
        moment = number_in(_values(ask, [TIME_KEY], head)[TIME_KEY], 8) // 1000
        name = names(ask, [netuid], head)[netuid]
        past: tuple[Change, ...] | None = ()
        if days:
            try:
                past = tuple(history(ask, [netuid], max(0, block - days * DAY), block, books))
            except ChainError as error:
                if "discarded" not in str(error):
                    raise
                past = None
    return Found(network, netuid, name, block, moment, books, days, past)


def _when(moment: int) -> str:
    return time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(moment))


def _others(rule: Rule, found: Found) -> tuple[str, str, int]:
    """What this subnet has, what is most frequent, and how many of all have that."""
    most, count = common(rule, found.books)[0]
    return _says((found.netuid, rule.item), found.books[found.netuid][rule.item]), most, count


def line(one: Change, every: Iterable[Change], starred: bool = True) -> str:
    """One change for a list of them. ``starred``: the text above it says what a star means."""
    said = note(one, every)
    star = " *" if starred and one.rule.root and not said.startswith("which") else ""
    return f"- {_when(one.moment)}, block {one.block:,}: **{one.rule.name}**{star}: {words(one, '**')}" + (
        f", {said}" if said and not star else ""
    )


def to_markdown(found: Found) -> str:
    title = f" ({plain(found.name)})" if found.name else ""
    lines = [
        f"# The rules of subnet {found.netuid}{title}",
        "",
        f"As they stood on {found.network} in block {found.block:,}, {_when(found.moment)}. The owner can change most of "
        "them, and the chain sends nobody a message. Those marked with * an owner cannot set directly. "
        "What the chain calls each rule stands at the end of its line.",
    ]
    if found.days:
        lines += ["", f"## Changed in the last {found.days} days", ""]
        if found.changes is None:
            lines.append("The node does not know the days before, so nothing is said about changes.")
        elif not found.changes:
            lines.append(f"No rule was changed in the last {found.days} days.")
        for one in found.changes or ():
            lines.append(line(one, found.changes or ()))
        if found.changes is not None:
            lines += [
                "",
                "One reading of each day was compared, and each difference followed to its block. What came and went "
                "between two readings is not here.",
            ]
    count = len(found.books)
    for whom, title in _GROUPS:
        lines += [
            "",
            f"## {title}",
            "",
            f"| Rule | Here | Most frequent on {count} subnets | What it means |",
            "|---|---|---|---|",
        ]
        for rule in RULES:
            if rule.whom != whom:
                continue
            here, most, same = _others(rule, found)
            star = " *" if rule.root else ""
            if rule.kind == "who":
                here, there = f"`{here}`", "each its own"
            elif here == most:
                there = f"the same ({same} of {count})"
            else:
                here, there = f"**{here}**", f"{most} ({same} of {count})"
            lines.append(f"| {rule.name}{star} | {here} | {there} | {rule.means} `{rule.item}` |")
    lines += [
        "",
        "Another value than the most frequent one is no mistake: every subnet needs rules of its own. It is a place to look "
        "whether the value was chosen, or never thought about.",
    ]
    return "\n".join(lines) + "\n"


def as_data(found: Found) -> dict:
    rules = []
    for rule in RULES:
        here, most, same = _others(rule, found)
        rules.append(
            {
                "rule": rule.item,
                "name": rule.name,
                "means": rule.means,
                "for": rule.whom,
                "owner_can_set": not rule.root,
                "here": here,
                "same": sum(_says((0, rule.item), one[rule.item]) == here for one in found.books.values()),
                "most": most,
                "of_them": same,
                "subnets": len(found.books),
            }
        )
    told = None
    if found.changes is not None:
        told = [
            {
                "rule": one.item,
                "name": one.rule.name,
                "block": one.block,
                "time": _when(one.moment),
                "before": one.said[0],
                "after": one.said[1],
            }
            for one in found.changes
        ]
    return {
        "schema": SCHEMA,
        "network": found.network,
        "netuid": found.netuid,
        "name": plain(found.name),
        "block": found.block,
        "time": _when(found.moment),
        "days": found.days,
        "changes": told,
        "rules": rules,
    }


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog=f"{started_as()} rules",
        description="The rules of a subnet as the chain holds them: how they stand, how the other subnets set them, and "
        "what was changed in which block. No key is needed.",
        epilog="Exit code: 0, or 3 if the chain cannot be read.",
    )
    parser.add_argument("netuid", type=int, metavar="N", help="the number of the subnet")
    parser.add_argument(
        "--network",
        default="finney",
        metavar="NODE",
        help="finney (default), test, local, or the address of a node; for changes on finney the public node that keeps the past is asked",
    )
    parser.add_argument(
        "--days",
        type=int,
        default=30,
        metavar="N",
        help="look for changes in so many days, 0 to 90 (default 30)",
    )
    parser.add_argument("--json", action="store_true", help="emit JSON instead of Markdown")
    given = parser.parse_args(argv)
    if not 0 < given.netuid <= 0xFFFF:
        parser.error("the subnet must be a number from 1 to 65535")
    if not 0 <= given.days <= 90:
        parser.error("--days must be a number from 0 to 90")
    # only the past needs the node that keeps it
    ask = node(HISTORY if given.network == "finney" and given.days else given.network)
    reading(given.netuid, given.days)
    found = look(ask, given.netuid, given.network, given.days)
    print(json.dumps(as_data(found), indent=2) + "\n" if given.json else to_markdown(found), end="")
    return 0
