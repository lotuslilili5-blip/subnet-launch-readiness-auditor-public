"""Why the pay of a miner changed from one payout to another.

What a miner gets is its part of what all miners get. So a change has two sources: what all get, which the network and the
owner's rules decide, and the miner's part of it, which the validators' scores decide. Both are read from the record that
the chain keeps of each payout. Whose scores moved the part is found with the chain's own rule: the payout is worked out
once more, each time with the earlier scores of one account.
"""

from __future__ import annotations

import argparse
import json
import struct
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from functools import cached_property

from .accounts import account_in, address, hashed, key_of, list_in, number_in, u16
from .chain import (
    RAO,
    Ask,
    ChainError,
    Split,
    _several,
    _values,
    node,
    plain,
    split,
    storage_key,
    twox,
)
from .invocation import started_as
from .rulebook import Change, _hashes, history, note, words
from .update.receipt import TIME_KEY
from .scores import (
    _APART,
    _NOT_YET,
    DAY,
    HISTORY,
    SAME,
    Account,
    Round,
    Voter,
    _readable,
    _until,
    called,
    paid,
)
from .scores import Found as Payout
from .scores import read as last_payout

SCHEMA = "slra-why/1"
EVENTS = "0x" + (twox(b"System", 2) + twox(b"Events", 2)).hex()
DAYS = 1
MOST_DAYS = 30
STEPS = 12  # payouts that are looked at from the one to the other
_LINES = 6  # accounts and rules in the report
# For a change that no single account explains.
TOGETHER = (
    "No account did this alone: several changed their scores, and it took them together. A score counts only as far as "
    "validators with about half of the power back it."
)

# The pay is gathered block by block, each with the split of that block.
PARTLY = "This pay was still gathered partly before that change; the next payout shows all of it."

NOTHING_TO_SHARE = (
    "With one of the two payouts no miner got anything. So there was nothing that this one had a part of, and what made the "
    "difference is not split into two sources."
)
NOT_ONE_PLACE = "Not compared, as it is not known to have held one and the same place with both payouts."
SINCE_WHEN = "The chain does not say since when it has held its place, so the two payouts are not taken for those of one place."
NOTE = (
    "What was paid is the chain's record of each payout: `rao_of_alpha`, of every mechanism too. An amount that was paid "
    "is not what reached the wallet: a part can be locked as a deposit. Worked out by this tool, with the chain's rule for "
    "scores, are `part_by_the_scores`, `scores` and `together`. null: it is not known, or the two payouts cannot be compared "
    "in that."
)


@dataclass(frozen=True)
class Pay:
    """What one miner got with one payout."""

    block: int
    moment: int
    uid: int | None  # None: it had no place
    got: int  # rao of alpha
    all: int  # rao of alpha: all miners together, with what the owner's places are given
    blocks: int  # since the payout before
    each: tuple[tuple[int, int], ...] = field(
        default=(), kw_only=True
    )  # by mechanism: this miner, all miners

    @property
    def share(self) -> float | None:
        """None: no miner got anything, so there is nothing to have a part of."""
        return self.got / self.all if self.all else None

    @property
    def whole(self) -> float:
        """Alpha a day for all miners."""
        return self.all / RAO * DAY / self.blocks

    @property
    def a_day(self) -> float:
        return self.got / RAO * DAY / self.blocks


@dataclass(frozen=True)
class Side(Pay):
    """One of the two payouts that are compared."""

    payout: Payout
    hotkey: bytes
    at: str  # the hash of the block
    entered: int | None  # the block in which it took the place
    minted: int  # rao of alpha in every block, for everybody
    parts: Split | None
    mine: bool  # the place belongs to the subnet's owner: what it is given is burned or recycled

    @property
    def price(self) -> float:
        tao, alpha = self.payout.pool
        return tao / alpha if alpha else 0.0


@dataclass(frozen=True)
class Shift:
    """One account that scores, and what its scores did to the miner's part."""

    account: Account
    gave: tuple[
        float | None, float | None
    ]  # of all its scores, to this miner, then and now; None: it gave none at all
    otherwise: float  # the miner's part now, had this account scored as it did then


@dataclass(frozen=True)
class Why:
    network: str
    then: Side
    now: Side
    between: tuple[Pay, ...]  # some payouts from the one to the other, with both
    jump: tuple[Pay, Pay] | None  # two payouts in a row, with the largest change that was found
    changes: tuple[Change, ...]

    @property
    def same_place(self) -> bool:
        return (
            None not in (self.then.uid, self.then.entered)
            and (self.then.uid, self.then.entered) == (self.now.uid, self.now.entered)
        )  # fmt: skip

    @property
    def split(self) -> bool:
        """Can the change be split into its two sources? One place, and a part of something, both times."""
        return self.same_place and None not in (self.then.share, self.now.share)

    @property
    def by_all(self) -> float | None:
        """The part of the change, in alpha a day, that came with what all miners get."""
        if not self.split:
            return None
        return (self.now.whole - self.then.whole) * (self.now.share + self.then.share) / 2

    @property
    def by_share(self) -> float | None:
        if not self.split:
            return None
        return (self.now.share - self.then.share) * (self.now.whole + self.then.whole) / 2

    @cached_property
    def shifts(self) -> tuple[Shift, ...]:
        """The accounts whose scores moved the miner's part, the strongest effect first."""
        if not self.split or not self._sure:
            return ()
        uid, found = self.now.uid, {}
        for here in self.now.payout.rounds:
            before = self._before(here.mechanism)
            if before is None or not here.part:
                continue
            for account in _accounts(before, here):
                mixed = _mixed(before, here, account.address)
                one = found.setdefault(account.address, [account, None, None, 0.0])
                one[1] = _sum(one[1], _gave(before, account.address, uid), here.part)
                one[2] = _sum(one[2], _gave(here, account.address, uid), here.part)
                one[3] += here.part * (mixed.get(uid, 0.0) - here.paid.get(uid, 0.0))
        some = [Shift(one, (then, now), self._share + moved) for one, then, now, moved in found.values()]
        return tuple(sorted(some, key=lambda one: -abs(one.otherwise - self._share)))

    @property
    def together(self) -> bool:
        """Did the scores move the part, and no account alone as much as half of that?"""
        if not self.shifts:
            return False
        moved = self.now.share - self.then.share
        if abs(moved) < max(0.000005, self.now.share / 200):
            return False
        by_one = [(self._share - one.otherwise) / moved for one in self.shifts]
        others = sum(one.gave[0] != one.gave[1] for one in self.shifts)
        return others > 1 and max(*by_one, (self._share - self.by_power) / moved) < 0.5

    @cached_property
    def by_power(self) -> float:
        """The miner's part now, had each account the power that it had then, and scored as it does now."""
        total = 0.0
        for here in self.now.payout.rounds:
            before = self._before(here.mechanism)
            had, has = _power(before.voters if before else ()), _power(here.voters)
            voters = [
                replace(one, share=had.get(one.account, 0.0) * one.share / (has[one.account] or 1))
                for one in here.voters
            ]
            total += here.part * _paid(here, voters if sum(one.share for one in voters) else here.voters).get(
                self.now.uid, 0.0
            )
        return total

    @cached_property
    def by_mechanisms(self) -> float:
        """The miner's part now, had each mechanism the part of the pay that it had then."""
        parts = {one.mechanism: one.part for one in self.then.payout.rounds}
        return sum(
            parts.get(one.mechanism, 0.0) * one.paid.get(self.now.uid, 0.0) for one in self.now.payout.rounds
        )

    @cached_property
    def _share(self) -> float:
        """The miner's part, worked out from the scores."""
        return sum(one.part * one.paid.get(self.now.uid, 0.0) for one in self.now.payout.rounds)

    @property
    def _sure(self) -> bool:
        """Is what was worked out from the scores what the chain has written down?"""
        every = [one for side in (self.then, self.now) for one in side.payout.rounds if one.part]
        return bool(every) and all(one.apart is not None and one.apart <= SAME for one in every)

    def _before(self, mechanism: int) -> Round | None:
        return next((one for one in self.then.payout.rounds if one.mechanism == mechanism), None)


def _sum(one: float | None, more: float | None, part: float) -> float | None:
    return one if more is None else (one or 0.0) + part * more


def _accounts(before: Round, now: Round) -> list[Account]:
    known = {one.address: one for one in before.accounts} | {one.address: one for one in now.accounts}
    return list(known.values())


def _gave(one: Round, account: str, uid: int) -> float | None:
    """What part of its scores the account gives to this miner; its validators by their power."""
    some = [voter for voter in one.voters if voter.account == account and voter.scores]
    power = sum(voter.share for voter in some)
    return sum(voter.share * voter.scores.get(uid, 0.0) for voter in some) / power if power else None


def _mixed(before: Round, now: Round, account: str) -> dict[int, float]:
    """The payout ``now``, had this account scored as it did ``before``.

    A validator that is new under this account scores as the others of the account did then, by their power.
    """
    mine = [one for one in before.voters if one.account == account]
    then, power = {one.uid: one.scores for one in mine}, sum(one.share for one in mine if one.scores)
    other: dict[int, float] = {}
    for one in mine:
        for uid, score in one.scores.items() if power else ():
            other[uid] = other.get(uid, 0.0) + one.share * score / power
    voters = [
        replace(one, scores=then.get(one.uid, other)) if one.account == account else one for one in now.voters
    ]
    return _paid(now, voters)


def _power(voters: Sequence[Voter]) -> dict[str, float]:
    """The scoring power of each account."""
    power: dict[str, float] = {}
    for one in voters:
        power[one.account] = power.get(one.account, 0.0) + one.share
    return power


def _paid(one: Round, voters: Sequence[Voter]) -> dict[int, float]:
    return paid([(voter.share, voter.scores) for voter in voters], 0.5 if one.single else one.kappa)


# --------------------------------------------------------------------------
# reading the chain
# --------------------------------------------------------------------------


_BEGINS = b"\2\7"  # an event of the chain's own work at the start of a block, and of the module for subnets


def record(events: bytes, index: int, shares: Sequence[int]) -> list[int] | None:
    """What each place of a mechanism got, from the events of the block of the payout: IncentiveAlphaEmittedToMiners.

    The event is the mechanism's number and the list of the amounts. It counts only as a whole: written at the start of the
    block, by the module for subnets, with nothing after the list (the 0 of an event without topics), and paying exactly
    those who have a share. A share under 1/65,535 is written as none, and so is one that the chain's rounding puts a hair
    under it. If two fit, neither is taken. (The number of the kind of event is not looked at: it moves with the version of
    the chain, and was 110 until the summer of 2026 and 111 after it.)
    """
    head, size = u16(index) + _count(len(shares)), 8 * len(shares)
    found, at = [], events.find(head)
    while at >= 0:
        there = events[at + len(head) : at + len(head) + size + 1]
        if len(there) == size + 1 and not there[-1] and at > 2 and events[at - 3 : at - 1] == _BEGINS:
            got = struct.unpack(f"<{len(shares)}Q", there[:-1])
            whole = sum(got)
            fits = all(
                (pay > 0) >= (share > 0) and (share > 0 or pay * 65535 <= whole * 1.001)
                for pay, share in zip(got, shares, strict=True)
            )
            if fits or not whole:  # a subnet that is not started yet has nothing to give
                found.append(list(got))
        at = events.find(head, at + 1)
    return found[0] if len(found) == 1 else None


def _count(number: int) -> bytes:
    """The length of a list, as the chain writes it."""
    if number < 1 << 6:
        return bytes([number << 2])
    return struct.pack("<H", number << 2 | 1) if number < 1 << 14 else struct.pack("<I", number << 2 | 2)


def booked(ask: Ask, netuid: int, block: int, at: str) -> list[int]:
    """Place -> rao of alpha that the chain gave it as a miner with the payout in this block."""
    return [sum(some) for some in zip(*_booked(ask, netuid, [(block, at)])[0], strict=True)]


def _booked(ask: Ask, netuid: int, payouts: Sequence[tuple[int, str]]) -> list[list[list[int]]]:
    """The same for several payouts, each mechanism for itself."""
    count, size = storage_key("MechanismCountCurrent", netuid, "twox64"), storage_key("SubnetworkN", netuid)
    told = _several(ask, [([count, size, EVENTS], at) for _, at in payouts])
    indexes = [
        [netuid + number * _APART for number in range(max(1, number_in(one[count], 1, 1)))] for one in told
    ]
    keys = [[key_of("Incentive", u16(index)) for index in some] for some in indexes]
    found = _several(ask, [(some, at) for some, (_, at) in zip(keys, payouts, strict=True)])
    result = []
    for (block, _), one, some, stored in zip(payouts, told, indexes, found, strict=True):
        got = []
        for index, shares in zip(some, stored.values(), strict=True):
            there = record(one[EVENTS] or b"", index, [share for (share,) in list_in(shares, "H")])
            if there is None:
                raise ChainError(f"no clear record of the payout of subnet {netuid} in block {block:,}")
            got.append(there)
        result.append(got)
    return result


def _pays(ask: Ask, netuid: int, hotkey: bytes, blocks: Sequence[int]) -> list[Pay]:
    """What the miner got with the payouts in these blocks."""
    hashes = _hashes(ask, [one - back for one in blocks for back in (0, 1)])
    place, last = key_of("Uids", u16(netuid), hashed(hotkey)), storage_key("LastMechansimStepBlock", netuid)
    told = _several(ask, [([place, TIME_KEY], hashes[one]) for one in blocks])
    before = _several(ask, [([last], hashes[one - 1]) for one in blocks])
    got = _booked(ask, netuid, [(one, hashes[one]) for one in blocks])
    pays = []
    for block, here, earlier, each in zip(blocks, told, before, got, strict=True):
        uid = None if here[place] is None else number_in(here[place], 2)
        by_mechanism = tuple((0 if uid is None else some[uid], sum(some)) for some in each)
        pays.append(
            Pay(
                block=block,
                moment=number_in(here[TIME_KEY], 8) // 1000,
                uid=uid,
                got=sum(mine for mine, _ in by_mechanism),
                all=sum(whole for _, whole in by_mechanism),
                blocks=block - number_in(earlier[last], 8),
                each=by_mechanism,
            )
        )
    return pays


def _sides(ask: Ask, netuid: int, hotkey: bytes, payouts: Sequence[Payout]) -> list[Side]:
    holder = key_of("Owner", hashed(hotkey))
    minted, parts = (
        storage_key(name, netuid) for name in ("SubnetAlphaOutEmission", "SubnetEmissionWeights")
    )
    pays = _pays(ask, netuid, hotkey, [one.block for one in payouts])
    hashes = _hashes(ask, [one.block for one in payouts])
    taken = [
        [] if one.uid is None else [key_of("BlockAtRegistration", u16(netuid), u16(one.uid))] for one in pays
    ]
    told = _several(
        ask,
        [
            ([holder, minted, parts, *some], hashes[one.block])
            for some, one in zip(taken, payouts, strict=True)
        ],
    )
    return [
        Side(
            **vars(pay),
            payout=payout,
            hotkey=hotkey,
            at=hashes[payout.block],
            entered=number_in(here[some[0]], 8) if some and here[some[0]] else None,
            minted=number_in(here[minted], 8),
            parts=split(here[parts]),
            mine=here[holder] is not None and address(here[holder]) == payout.owner,
        )
        for payout, pay, some, here in zip(payouts, pays, taken, told, strict=True)
    ]


def _last(ask: Ask, netuid: int, blocks: Sequence[int]) -> list[int]:
    """The last payout up to each of these blocks."""
    hashes, since = _hashes(ask, blocks), storage_key("BlocksSinceLastStep", netuid)
    told = _several(ask, [([since], hashes[one]) for one in blocks])
    return [block - number_in(one[since], 8) for block, one in zip(blocks, told, strict=True)]


def _jump(pays: Sequence[Pay], look: Callable[[int], Pay]) -> tuple[Pay, Pay] | None:
    """The two payouts in a row between which the pay changed most, as far as these lead to them.

    ``look``: the last payout up to a block.
    """
    pairs = [(one, other) for one, other in zip(pays, pays[1:], strict=False) if one.a_day != other.a_day]
    if not pairs:
        return None

    def far(pair: tuple[Pay, Pay]) -> float:
        return abs(pair[0].a_day - pair[1].a_day)

    one, other = max(pairs, key=far)
    while other.block - one.block > 1:
        middle = look((one.block + other.block) // 2)
        if middle.block <= one.block:  # no payout in the first half: is there one in the second?
            middle = look(other.block - 1)
        if middle.block <= one.block:
            break
        one, other = max((one, middle), (middle, other), key=far)
    return one, other


def look(
    ask: Ask,
    netuid: int,
    who: int | str,
    network: str = "finney",
    days: int = DAYS,
    first: int | None = None,
    last: int | None = None,
    steps: int = STEPS,
) -> Why:
    """``who``: the number of the place (UID) or the address of the hotkey. Compared are the last payout up to the block
    ``last``, or up to now, and the last one up to ``first``, or up to so many days before.

    ``steps``: so many parts of the time between the two are looked at, for the largest change from one payout to the next.
    """
    if not 0 < netuid <= 0xFFFF:
        raise ChainError("the subnet must be a number from 1 to 65535")
    with _readable():
        newest, _ = _until(ask, last)
        now = last_payout(ask, netuid, network, newest)
        then = last_payout(ask, netuid, network, newest - days * DAY if first is None else first)
        if then.born != now.born:
            raise ChainError(
                f"subnet {netuid} was registered only in block {now.born:,}: there is nothing to compare"
            )
        if then.block >= now.block:
            raise ChainError(f"there is only one payout up to block {newest:,} that could be compared")
        hotkey = _hotkey(ask, netuid, who, now.block)
        then, now = sides = _sides(ask, netuid, hotkey, [then, now])
        for one in sides:
            if one.block - one.blocks < one.payout.born:
                raise ChainError(
                    f"the payout in block {one.block:,} was the first one of subnet {netuid}: over how many blocks it was "
                    "gathered is not written down, so it cannot be compared"
                )
        wide = now.block - then.block
        some = _last(ask, netuid, [then.block + wide * number // steps for number in range(1, steps)])
        more = _pays(ask, netuid, hotkey, sorted(set(some) - {then.block, now.block}))
        pays = [then, *more, now]
        jump = _jump(pays, lambda block: _pays(ask, netuid, hotkey, _last(ask, netuid, [block]))[0])
        changes = history(ask, [netuid], then.block, now.block)
    return Why(network, *sides, tuple(pays), jump, tuple(changes))


def _hotkey(ask: Ask, netuid: int, who: int | str, block: int) -> bytes:
    if isinstance(who, str) and not who.isdecimal():
        try:
            return account_in(who)
        except ValueError:
            raise ChainError(f"{plain(who)} is neither a number nor the address of a hotkey") from None
    key = key_of("Keys", u16(netuid), u16(int(who))) if int(who) <= 0xFFFF else ""
    found = _values(ask, [key], _hashes(ask, [block])[block])[key] if key else None
    if found is None:
        raise ChainError(f"there is no place {who} on subnet {netuid}")
    return found


# --------------------------------------------------------------------------
# in words
# --------------------------------------------------------------------------


def _when(moment: int) -> str:
    return time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(moment))


def _few(value: float) -> str:
    """Three digits that count."""
    if not value:
        return "0"
    return f"{float(f'{value:.3g}'):,.6f}".rstrip("0").rstrip(".") if abs(value) >= 0.000001 else "almost 0"


def _part(share: float | None) -> str:
    if share is None:
        return "none was paid"
    if not share:
        return "0 %"
    return f"{float(f'{share * 100:.3g}'):g} %" if share >= 0.00001 else "under 0.001 %"


def _more(change: float | None) -> str:
    if change is None:
        return ""
    sign = "" if abs(change) < 0.000001 else "+" if change > 0 else "−"
    return sign + _few(abs(change))


def _change(then: float, now: float) -> str:
    """How much more or less the second is than the first, in words."""
    if then == now:
        return "the same as"
    if not then or not now:
        return ""
    part = abs(now / then - 1)
    how = "more" if now > then else "less"
    if now > 2 * then:
        return f"{float(f'{now / then:.2g}'):g} times as much as"
    return f"{'under 1' if part < 0.01 else round(part * 100)} % {how} than"


def headline(found: Why) -> str:
    then, now, netuid = found.then, found.now, found.now.payout.netuid
    who = f"Miner {now.uid} of subnet {netuid}" if now.uid is not None else f"This miner of subnet {netuid}"
    numbers = f"{_few(then.a_day)} → {_few(now.a_day)} alpha a day"
    if now.uid is None:
        if then.uid is None:
            return f"{who} had no place with either payout."
        return f"{who} has lost its place, UID {then.uid}: {numbers}."
    if not then.got and not now.got:
        return f"{who} got nothing with either payout."
    if not then.got:
        return f"{who} is paid now and was not before: {numbers}."
    if not now.got:
        return f"{who} is not paid any more: {numbers}."
    if then.a_day == now.a_day:
        return f"{who} gets the same as before: {_few(now.a_day)} alpha a day."
    return f"{who} gets {_change(then.a_day, now.a_day)} before: {numbers}."


def reasons(found: Why) -> list[str]:
    """What stands behind the change, a sentence or two in each."""
    then, now = found.then, found.now
    said = []
    if not now.payout.started:
        said.append(_NOT_YET)
    if now.mine and now.got:
        said.append(
            "The place belongs to the subnet's owner. What is given to it is burned or recycled, and paid to nobody."
        )
    if now.uid is not None and not found.same_place:
        if now.entered is None or (then.uid is not None and then.entered is None):
            said.append(SINCE_WHEN)
        elif then.uid is None:
            said.append(f"It took its place in block {now.entered:,}, after the first of the two payouts.")
        else:
            said.append(
                f"In between it lost its place, UID {then.uid}, and took {'it again' if then.uid == now.uid else 'another'} in "
                f"block {now.entered:,}. Scores from before that do not count."
            )
    if found.same_place and not found.split:
        said.append(NOTHING_TO_SHARE)
    return said


def _pool(found: Why) -> list[str]:
    """Why all miners together get more or less than then."""
    then, now = found.then, found.now
    if not then.whole or abs(now.whole / then.whole - 1) < 0.01:
        return []
    said = []
    if then.parts and now.parts and then.parts.miners != now.parts.miners:
        said.append(
            f"the owner changed the miners' part of the new alpha from {_part(then.parts.miners)} to {_part(now.parts.miners)}"
        )
    if then.minted and abs(now.minted / then.minted - 1) >= 0.01:
        said.append(
            f"the network makes {_few(now.minted / RAO)} new alpha in a block, and it was {_few(then.minted / RAO)}"
        )
    if not said:
        return []
    began = now.block - now.blocks
    partly = any(one.item == "SubnetEmissionWeights" and one.block > began for one in found.changes)
    return [
        f"All miners together get {_change(then.whole, now.whole)} before: {' and '.join(said)}."
        + (f" {PARTLY}" if partly else "")
    ]


def _whose(one: Account) -> str:
    return "The subnet's owner" if one.mine else called(one)


def _table(found: Why) -> list[str]:
    then, now = found.then, found.now
    return [
        "| | Then | Now | What that did to the pay, in alpha a day |",
        "|---|---:|---:|---:|",
        f"| All miners together, alpha a day | {_few(then.whole)} | {_few(now.whole)} | {_more(found.by_all)} |",
        f"| This miner's part of it | {_part(then.share)} | {_part(now.share)} | {_more(found.by_share)} |",
        f"| **This miner, alpha a day** | {_few(then.a_day)} | {_few(now.a_day)} | **{_more(now.a_day - then.a_day)}** |",
        f"| An alpha is worth, in TAO | {_few(then.price)} | {_few(now.price)} | |",
        f"| This miner, in TAO a day | {_few(then.a_day * then.price)} | {_few(now.a_day * now.price)} | |",
        "",
    ]


def _scores(found: Why) -> list[str]:
    lines = ["## Whose scores moved its part", ""]
    if not found.same_place:
        return [*lines, NOT_ONE_PLACE, ""]
    if not found.split:
        return [*lines, "Not compared, as no miner got anything with one of the two payouts.", ""]
    if not found._sure:
        return [
            *lines,
            "Not said: what this tool works out from the scores is not what the chain wrote down, or the chain wrote down "
            "no pay.",
            "",
        ]
    now = found._share
    together = [TOGETHER, ""] if found.together else []
    some = [one for one in found.shifts if abs(one.otherwise - now) >= max(0.000005, now / 200)]
    if not some:
        lines += together or ["No account's new scores made a difference that counts.", ""]
    else:
        lines += [
            "Each line is the payout worked out once more, with the earlier scores of this one account, and everything else "
            "as it is now.",
            "",
            "| Account | Its scoring power | Of its scores, this miner gets | Had it scored as then, the miner's part would be |",
            "|---|---:|---|---:|",
        ]
        for one in some[:_LINES]:
            gave = " → ".join("none given" if part is None else _part(part) for part in one.gave)
            lines.append(
                f"| {_whose(one.account)} | {_part(one.account.share)} | {gave} | {_part(one.otherwise)} |"
            )
        if len(some) > _LINES:
            lines.append(f"| {len(some) - _LINES} more, each with a smaller effect | | | |")
        lines += ["", f"Its part now: {_part(now)}.", "", *together]
    if abs(found.by_power - now) >= max(0.000005, now / 100):
        lines += [
            f"The scoring power has moved too: with that of then it would be {_part(found.by_power)}.",
            "",
        ]
    if abs(found.by_mechanisms - now) >= max(0.000005, now / 100):
        lines += [
            "The subnet scores in more than one way (mechanism), and these have other parts of the miners' pay than then: "
            f"with those of then, its part would be {_part(found.by_mechanisms)}.",
            "",
        ]
    return lines


def _between(found: Why) -> list[str]:
    if not found.jump:
        return []
    one, other = found.jump
    return [
        f"The largest step from one payout to the next that was found is at block {other.block:,}, {_when(other.moment)}: "
        f"{_few(one.a_day)} → {_few(other.a_day)} alpha a day.",
        "",
    ]


def _rules(found: Why) -> list[str]:
    lines = ["## Rules that were changed in between", ""]
    if not found.changes:
        return [*lines, "None.", ""]
    for one in found.changes[:_LINES]:
        said = note(one, found.changes)
        lines.append(
            f"- {_when(one.moment)}, block {one.block:,}: **{one.rule.name}**: {words(one, '**')}"
            + (f", {said}" if said else "")
        )
    if len(found.changes) > _LINES:
        lines.append(f"- {len(found.changes) - _LINES} more")
    return [*lines, ""]


def to_markdown(found: Why) -> str:
    then, now = found.then.payout, found.now.payout
    name = f" ({plain(now.name)})" if now.name else ""
    lines = [
        f"# Why the pay of a miner changed: subnet {now.netuid}{name}",
        "",
        f"**{headline(found)}**",
        "",
        f"Then: the payout at block {then.block:,}, {_when(then.moment)}. Now: the one at block {now.block:,}, "
        f"{_when(now.moment)}. The miner's hotkey is `{address(found.now.hotkey)}`.",
        "",
    ]
    for one in reasons(found):
        lines += [one, ""]
    if found.then.got or found.now.got:
        lines += [*_table(found)]
        for one in _pool(found):
            lines += [one, ""]
        lines += [*_between(found), *_scores(found)]
    lines += _rules(found)
    lines += [
        "What the miner got is from the chain's own record of each payout. The chain does not say why a validator scores as "
        "it does, and a part of the pay can be locked as a deposit, by a rule of the subnet.",
    ]
    return "\n".join(lines) + "\n"


def as_data(found: Why) -> dict:
    def some(value: float | None, digits: int) -> float | None:
        return None if value is None else round(value, digits)

    def side(one: Side) -> dict:
        return {
            "block": one.payout.block,
            "block_hash": one.at,
            "time": _when(one.payout.moment),
            "uid": one.uid,
            "place_taken_in_block": one.entered,
            "rao_of_alpha": one.got,
            "rao_of_alpha_all_miners": one.all,
            "blocks_since_the_payout_before": one.blocks,
            "mechanisms": [
                {"mechanism": number, "rao_of_alpha": mine, "rao_of_alpha_all_miners": whole}
                for number, (mine, whole) in enumerate(one.each)
            ],
            "part": some(one.share, 9),
            "alpha_a_day": round(one.a_day, 6),
            "tao_for_an_alpha": round(one.price, 9),
            "belongs_to_the_owner": one.mine,
        }

    return {
        "schema": SCHEMA,
        "network": found.network,
        "netuid": found.now.payout.netuid,
        "name": plain(found.now.payout.name),
        "hotkey": address(found.now.hotkey),
        "said": [headline(found), *reasons(found), *_pool(found)],
        "then": side(found.then),
        "now": side(found.now),
        "note": NOTE,
        "alpha_a_day_by_what_all_get": some(found.by_all, 6),
        "alpha_a_day_by_its_part": some(found.by_share, 6),
        "same_place": found.same_place,
        "part_by_the_scores": some(found._share if found.split else None, 9),
        "together": found.together,
        "scores": [
            {
                "account": one.account.address,
                "name": plain(one.account.name),
                "owner": one.account.mine,
                "power": round(one.account.share, 6),
                "gave_then": one.gave[0],
                "gave_now": one.gave[1],
                "part_had_it_scored_as_then": round(one.otherwise, 9),
            }
            for one in found.shifts
        ],
        "payouts": [
            {"block": one.block, "time": _when(one.moment), "alpha_a_day": round(one.a_day, 6)}
            for one in found.between
        ],
        "largest_step_at_block": found.jump[1].block if found.jump else None,
        "rules_changed": [
            {
                "rule": one.item,
                "name": one.rule.name,
                "block": one.block,
                "time": _when(one.moment),
                "before": one.said[0],
                "after": one.said[1],
            }
            for one in found.changes
        ],
    }


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog=f"{started_as()} why",
        description="Why the pay of a miner changed: what all miners get, this miner's part of it, whose scores moved that "
        "part, and which rules were changed in between. No key is needed.",
        epilog="Exit code: 0, or 3 if the chain cannot be read.",
    )
    parser.add_argument("netuid", type=int, metavar="N", help="the number of the subnet")
    parser.add_argument(
        "who", metavar="UID", help="the miner: the number of its place (UID), or the address of its hotkey"
    )
    parser.add_argument(
        "--network",
        default="finney",
        metavar="NODE",
        help="finney (default), test, local, or the address of a node; for finney the public node that keeps the past is asked",
    )
    parser.add_argument(
        "--days",
        type=int,
        default=DAYS,
        metavar="D",
        help=f"compare the last payout with the last one of so many days before, 1 to {MOST_DAYS} (default {DAYS})",
    )
    parser.add_argument(
        "--from",
        type=int,
        dest="first",
        metavar="BLOCK",
        help="compare with the last payout up to this block",
    )
    parser.add_argument(
        "--to",
        type=int,
        dest="last",
        metavar="BLOCK",
        help="instead of the newest payout, the last one up to this block",
    )
    parser.add_argument("--json", action="store_true", help="emit JSON instead of Markdown")
    given = parser.parse_args(argv)
    if not 0 < given.netuid <= 0xFFFF:
        parser.error("the subnet must be a number from 1 to 65535")
    if not 1 <= given.days <= MOST_DAYS:
        parser.error(f"--days must be a number from 1 to {MOST_DAYS}")
    if given.first is not None and given.last is not None and given.first >= given.last:
        parser.error("--from must be a block before --to")
    ask = node(HISTORY if given.network == "finney" else given.network)
    found = look(ask, given.netuid, given.who, given.network, given.days, given.first, given.last)
    print(json.dumps(as_data(found), indent=2) + "\n" if given.json else to_markdown(found), end="")
    return 0
