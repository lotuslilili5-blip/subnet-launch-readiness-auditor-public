"""subnet-auditor validators N: who decides what the miners of a subnet are paid, and what the others would pay.

Validators write scores for the miners on the chain. For each miner the chain takes the highest score that half of the
scoring power (kappa) gives or exceeds, and cuts off what anybody gave beyond it. So an account with half of the power
decides alone, whatever the others say. Here the last payout is worked out again from the scores that the chain holds,
and compared with what the chain itself wrote down; then once more without the account that decides. Nothing here says
why somebody scores as they do: a program that differs, a judgement and a mistake look the same on the chain.
"""

from __future__ import annotations

import argparse
import json
import struct
import time
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, suppress
from dataclasses import dataclass, replace
from functools import cached_property

from auditor import owner
from auditor.accounts import address, hashed, key_of, list_in, names_of, number_in, u16
from auditor.chain import (
    AT_ONCE,
    BLOCK_SECONDS,
    RAO,
    Ask,
    ChainError,
    _identity,
    _values,
    node,
    storage_key,
    twox,
)
from auditor.invocation import started_as

SCHEMA = "slra-validators/1"
HISTORY = "https://archive.chain.opentensor.ai"  # the public node that keeps every block's state
KAPPA = 32767
SAME = 0.01  # of the miners' pay: what this and the chain may differ by, as the chain rounds the power
OTHERWISE = 0.1  # of the miners' pay: from here on the others would pay differently
_APART = 4096  # the numbers under which the chain keeps two mechanisms of one subnet
DAY = 86400 // BLOCK_SECONDS
_FEE = 33 / 65535  # of a purchase from the pool
_FRESH = 230  # blocks: a node that keeps only the newest state has it for about 250
_SHOWN = 12  # accounts of one table
_KEYS = 200  # at once
_NOW = "0x" + (twox(b"Timestamp", 2) + twox(b"Now", 2)).hex()

Scores = Mapping[int, float]  # neuron -> its part of all that one validator gives


@dataclass(frozen=True)
class Voter:
    """One validator whose scores count."""

    uid: int
    account: str  # the address of the coldkey
    share: float  # of the scoring power that counts
    scored: int  # the block of its last scores
    until: int  # and the last one at which they count
    scores: Scores  # as they count
    own: float  # the part that goes to neurons of the same account
    kept: float  # the part that the chain did not cut off


@dataclass(frozen=True)
class Account:
    """All validators of one coldkey."""

    address: str
    name: str  # as the account calls itself on the chain; empty where it does not
    mine: bool  # it is the subnet's owner
    share: float
    uids: tuple[int, ...]
    lent: float  # the part of its power that others have delegated to it
    lenders: int
    own: float
    kept: float
    scored: int
    until: int


@dataclass(frozen=True)
class Round:
    """The last payout of one mechanism."""

    mechanism: int
    part: float  # of what the miners get
    single: bool  # the owner chose that one validator decides, and no consensus is worked out
    kappa: float
    voters: tuple[Voter, ...]  # the strongest first
    accounts: tuple[Account, ...]  # the strongest first
    paid: Scores  # worked out here
    booked: Scores | None  # by the chain; None: it is not known for this block
    holders: Mapping[int, str]  # paid neuron -> its account
    owner: str
    silent: (
        float | None
    )  # the power that the owner's validator would have, if it gives no score that counts now

    @cached_property
    def decider(self) -> Account | None:
        """The account whose scores are the result, whatever the others say."""
        first = next(iter(self.accounts), None)
        return first if first and first.share >= self.kappa else None

    @cached_property
    def needed(self) -> int:
        """So many accounts, the strongest first, decide together."""
        together = 0.0
        for number, one in enumerate(self.accounts, 1):
            together += one.share
            if together >= self.kappa:
                return number
        return 0

    @cached_property
    def _others(self) -> Scores | None:
        if not self.decider or self.single:
            return None
        left = [(one.share, one.scores) for one in self.voters if one.account != self.decider.address]
        return paid(left, self.kappa) or None

    @cached_property
    def otherwise(self) -> float | None:
        """The part of the pay that would go to other neurons without the one that decides. None: nobody else scores."""
        return None if self._others is None or not self.paid else apart(self.paid, self._others)

    @cached_property
    def next(self) -> Account | None:
        """Who decides alone once the first one does not score any more; its share is that of what is left."""
        if not self.decider or self.single or len(self.accounts) < 2:
            return None
        second, left = self.accounts[1], 1 - self.decider.share
        share = second.share / left if left > 0 else 0.0
        return Account(**{**vars(second), "share": share}) if share >= self.kappa else None

    @cached_property
    def apart(self) -> float | None:
        """The part of the pay where this differs from what the chain wrote down."""
        return None if self.booked is None else apart(self.paid, self.booked)

    @cached_property
    def earners(self) -> list[tuple[str, float, int]]:
        """Account, its part of the miners' pay, its paid neurons; without the owner, the largest first."""
        sums, neurons = Counter(), Counter()
        for uid, share in self.paid.items():
            sums[self.holders.get(uid, "")] += share
            neurons[self.holders.get(uid, "")] += 1
        return [(who, share, neurons[who]) for who, share in sums.most_common() if who != self.owner]


@dataclass(frozen=True)
class Day:
    """What the last payout of an earlier day was."""

    block: int
    decider: str | None
    otherwise: float | None


@dataclass(frozen=True)
class Found:
    """One subnet at its last payout."""

    network: str
    netuid: int
    name: str
    block: (
        int  # what was read: the block of the last payout, or the newest one if the node has forgotten that
    )
    latest: int
    born: int  # the block in which the subnet was registered
    moment: int
    owner: str
    hidden: bool  # scores are sealed for a while, so that nobody can copy them at once
    power: float  # of all that count, in the subnet's alpha
    pool: tuple[float, float]  # TAO and alpha
    tao_weight: float  # what one TAO on root counts, in alpha
    rounds: tuple[Round, ...]
    started: bool = True  # before that nobody is paid, whatever the scores say
    days: tuple[Day, ...] | None = None  # the newest first; None: nobody asked for them
    seat: owner.Seat | None = None  # who could take the subnet over; None: nobody asked

    @cached_property
    def main(self) -> Round:
        """The mechanism that gets the most of the miners' pay."""
        return max(self.rounds, key=lambda one: (one.part, -one.mechanism))

    @property
    def newcomer(self) -> float:
        """The power that somebody new needs to decide alone, in alpha."""
        kappa = self.main.kappa
        return self.power * kappa / (1 - kappa)

    @property
    def price(self) -> float | None:
        """The TAO for so much alpha from the subnet's pool as it is now; None: the pool does not hold it."""
        tao, alpha = self.pool
        return tao * self.newcomer / (alpha - self.newcomer) / (1 - _FEE) if alpha > self.newcomer else None

    @property
    def on_root(self) -> float | None:
        return self.newcomer / self.tao_weight if self.tao_weight else None


# --------------------------------------------------------------------------
# the chain's rule
# --------------------------------------------------------------------------


def agreed(voters: Sequence[tuple[float, Scores]], kappa: float) -> dict[int, float]:
    """Neuron -> the score that counts at most: the highest one that half of the power gives or exceeds."""
    whole, found = sum(power for power, _ in voters), {}
    for uid in sorted({uid for _, scores in voters for uid in scores}):
        given = defaultdict(float)
        for power, scores in voters:
            given[scores.get(uid, 0.0)] += power / whole
        below = 0.0
        for score, share in sorted(given.items()):
            if below > 1 - kappa:
                break
            found[uid], below = score, below + share
    return found


def paid(voters: Iterable[tuple[float, Scores]], kappa: float) -> dict[int, float]:
    """Neuron -> its part of the miners' pay, from the power and the scores of each validator.

    One without scores counts too: as somebody who gives nobody anything.
    """
    voters = [(power, scores) for power, scores in voters if power > 0]
    most = agreed(voters, kappa)
    ranks = {
        uid: sum(power * min(scores.get(uid, 0.0), top) for power, scores in voters)
        for uid, top in most.items()
    }
    total = sum(ranks.values())
    return {uid: rank / total for uid, rank in ranks.items() if rank > 0} if total else {}


def apart(one: Scores, other: Scores) -> float:
    """The part of the pay that goes to other neurons in the one than in the other."""
    return sum(abs(one.get(uid, 0.0) - other.get(uid, 0.0)) for uid in {*one, *other}) / 2


# --------------------------------------------------------------------------
# reading the chain
# --------------------------------------------------------------------------


def read(ask: Ask, netuid: int, network: str = "finney", newest: int | None = None) -> Found:
    """The last payout of the subnet up to the block ``newest``, or up to now.

    A node that has forgotten the payout tells how things stand at that block.
    """
    if not 0 < netuid <= 0xFFFF:
        raise ChainError("the subnet must be a number from 1 to 65535")
    with _readable():
        newest, head = _until(ask, newest)
        payout = _payouts(ask, [netuid], network, newest, head)[netuid]
        try:
            return _at(ask, netuid, network, newest, *payout)
        except ChainError as error:
            if "discarded" not in str(error):
                raise
        return _at(ask, netuid, network, newest, newest, head, None)


@contextmanager
def _readable() -> Iterator[None]:
    try:
        yield
    except (KeyError, TypeError, ValueError, AttributeError, IndexError, struct.error):
        raise ChainError("the node gave no answer that can be read") from None


def _until(ask: Ask, newest: int | None) -> tuple[int, str]:
    """This block, or the newest one, and its hash."""
    if newest is not None:
        return newest, str(ask("chain_getBlockHash", [newest]))
    head = str(ask("chain_getFinalizedHead", []))
    return int(ask("chain_getHeader", [head])["number"], 16), head


def _payouts(
    ask: Ask, netuids: Iterable[int], network: str, newest: int, head: str
) -> dict[int, tuple[int, str, str]]:
    """Subnet -> its last payout up to this block, the hash of that block, and the hash of the one before."""
    there, since = (
        {one: storage_key(name, one) for one in netuids} for name in ("NetworksAdded", "BlocksSinceLastStep")
    )
    found = _values(ask, [*there.values(), *since.values()], head)
    for netuid, key in there.items():
        if not number_in(found[key], 1):
            raise ChainError(f"there is no subnet {netuid} on {network}")
    blocks = {netuid: newest - number_in(found[key], 8) for netuid, key in since.items()}
    asked = sorted({one - back for one in blocks.values() for back in (0, 1)})
    hashes = dict(zip(asked, map(str, ask("chain_getBlockHash", [asked])), strict=True))
    return {netuid: (one, hashes[one], hashes[one - 1]) for netuid, one in blocks.items()}


def numbers(ask: Ask, at: str) -> list[int]:
    """The numbers of all subnets that there are."""
    all_: list[int] = []
    for first in range(0, 1 << 16, _KEYS):
        some = {one: storage_key("NetworksAdded", one) for one in range(max(1, first), first + _KEYS)}
        there = _values(ask, list(some.values()), at)
        found = [one for one, key in some.items() if number_in(there[key], 1)]
        if not found:
            break  # numbers are given in order
        all_ += found
    return all_


def every(
    ask: Ask,
    netuids: Iterable[int] = (),
    network: str = "finney",
    newest: int | None = None,
    live: Ask | None = None,
) -> list[Found]:
    """The last payout of every subnet, or of these, up to one and the same block.

    ``live``: a node of the same network that keeps only the newest blocks. What it still knows is asked from it, as a
    node that keeps the past answers slowly after some hundred questions.
    """
    fresh = _FRESH if live and newest is None else 0

    def one(netuid: int) -> Found:
        if newest - when[netuid][0] < fresh:
            with suppress(ChainError), _readable():
                return _at(live, netuid, network, newest, *when[netuid])
        with _readable():
            return _at(ask, netuid, network, newest, *when[netuid])

    with _readable():
        newest, head = _until(ask, newest)
        asked = sorted(set(netuids)) or numbers(ask, head)
        when = _payouts(ask, asked, network, newest, head)
    with (
        ThreadPoolExecutor(AT_ONCE) as past,
        ThreadPoolExecutor(AT_ONCE) as now,
    ):  # so that neither waits for the other
        found = [(now if newest - when[netuid][0] < fresh else past).submit(one, netuid) for netuid in asked]
        return [each.result() for each in found]


def with_days(ask: Ask, found: Found, days: int) -> Found:
    """The same with the last payout before this time on each of so many days before, as far as the node knows them."""

    def look(number: int) -> Day | None:
        newest = found.latest - number * DAY
        if newest <= found.born:  # the number belonged to another subnet, or to none
            return None
        try:
            then = read(ask, found.netuid, found.network, newest)
        except ChainError as error:
            if "discarded" in str(error) or "there is no subnet" in str(error):
                return None
            raise
        one = then.main
        return Day(then.block, one.decider and one.decider.address, one.otherwise)

    with ThreadPoolExecutor(AT_ONCE) as pool:
        return replace(found, days=tuple(one for one in pool.map(look, range(1, days + 1)) if one))


def with_seats(ask: Ask, found: Sequence[Found], live: Ask | None = None) -> list[Found]:
    """The same with who could take the subnet over, all of them at the newest block. ``live``: as for ``every``."""
    latest = max((one.latest for one in found), default=0)
    if not latest:
        return []

    def seats(who: Ask) -> dict[int, owner.Seat]:
        return owner.seats(
            who, [one.netuid for one in found], latest, str(who("chain_getBlockHash", [latest]))
        )

    try:
        told = seats(live or ask)
    except ChainError:
        if not live:
            raise
        told = seats(ask)
    return [replace(one, seat=told[one.netuid]) for one in found]


def _at(ask: Ask, netuid: int, network: str, latest: int, block: int, at: str, before: str | None) -> Found:
    """``before``: the block before the payout, which wrote down who may score next; None: this is no payout."""
    one = {name: storage_key(name, netuid) for name in (
        "SubnetworkN", "StakeWeight", "SubnetEpochConsensus", "Kappa", "Tempo", "ActivityCutoffFactorMilli", "SubnetOwner",
        "SubnetOwnerHotkey", "CommitRevealWeightsEnabled", "SubnetTAO", "SubnetAlphaIn", "NetworkRegisteredAt",
        "SubtokenEnabled")}  # fmt: skip
    one |= {
        name: storage_key(name, netuid, "twox64")
        for name in ("MechanismCountCurrent", "MechanismEmissionSplit")
    }
    one["name"], one["tao"], one["now"] = (
        storage_key("SubnetIdentitiesV3", netuid, "blake2"),
        key_of("TaoWeight"),
        _NOW,
    )
    told = _values(ask, list(one.values()), at)
    told = {name: told[key] for name, key in one.items()}
    permit = storage_key("ValidatorPermit", netuid)
    permits = [may for (may,) in list_in(_values(ask, [permit], before or at)[permit], "?")]
    count, me = number_in(told["SubnetworkN"], 2), u16(netuid)
    powers = [power for (power,) in list_in(told["StakeWeight"], "H")][:count]
    single = number_in(told["SubnetEpochConsensus"], 1) == 1
    mechanisms = max(1, number_in(told["MechanismCountCurrent"], 1, 1))

    hotkeys = {uid: key_of("Keys", me, u16(uid)) for uid in range(count)}
    entered = {uid: key_of("BlockAtRegistration", me, u16(uid)) for uid in range(count)}
    indexes = [u16(netuid + number * _APART) for number in range(mechanisms)]
    updated, wrote = ([key_of(name, index) for index in indexes] for name in ("LastUpdate", "Incentive"))
    strong = [uid for uid, power in enumerate(powers) if power]
    rows = {
        (number, uid): key_of("Weights", index, u16(uid))
        for number, index in enumerate(indexes)
        for uid in strong
    }
    more = _values(ask, [*hotkeys.values(), *entered.values(), *updated, *wrote, *rows.values()], at)
    hot = {uid: more[key] for uid, key in hotkeys.items() if more[key]}
    owns = {key: key_of("Owner", hashed(key)) for key in hot.values()}
    cold = _values(ask, list(owns.values()), at)
    accounts = {uid: cold[owns[key]] or key for uid, key in hot.items()}

    owner, first = told["SubnetOwner"] or b"", next(
        (uid for uid, key in hot.items() if key == told["SubnetOwnerHotkey"]), None
    )
    since = {uid: number_in(more[key], 8) for uid, key in entered.items()}
    cutoff = max(
        1, number_in(told["ActivityCutoffFactorMilli"], 4, 13889) * number_in(told["Tempo"], 2, 360) // 1000
    )
    kappa = number_in(told["Kappa"], 2, KAPPA) / 65535
    split = [part for (part,) in list_in(told["MechanismEmissionSplit"], "H")]
    split = split if len(split) == mechanisms and sum(split) else [1] * mechanisms

    drafts = []
    for number in range(mechanisms):
        last = [moment for (moment,) in list_in(more[updated[number]], "Q")] + [0] * count
        # the owner's neuron counts even without a permit; a single validator counts whatever its permit and its age
        voting = [uid for uid in strong if uid in hot and last[uid] + cutoff >= block
                  and (single or uid == first or uid < len(permits) and permits[uid])]  # fmt: skip
        if single:
            voting = sorted(strong, key=lambda uid: -powers[uid])[:1]
        given = {}
        for uid in voting:
            row = {to: score for to, score in list_in(more[rows[number, uid]], "HH")
                   if score and to < count and (to != uid or uid == first) and last[uid] > since[to]}  # fmt: skip
            given[uid] = {to: score / sum(row.values()) for to, score in row.items()}
        drafts.append((number, last, given))
    counted = sorted({uid for _, _, given in drafts for uid in given})
    names = names_of(ask, {accounts[uid] for uid in counted}, at)
    weight = number_in(told["tao"], 8) / (2**64 - 1)
    stakes = _stakes(
        ask, {uid: hot[uid] for uid in counted}, {uid: accounts[uid] for uid in counted}, me, weight, at
    )

    rounds = []
    for number, last, given in drafts:
        whole = sum(powers[uid] for uid in given)
        own = powers[first] if first is not None and first < len(powers) else 0
        heard = any(row and accounts.get(uid) == owner for uid, row in given.items())
        silent = None if single or heard else own / (whole + own * (first not in given)) if own else 0.0
        votes = {uid: (powers[uid] / whole, scores) for uid, scores in given.items()}
        most = agreed(list(votes.values()), kappa)
        voters = tuple(
            Voter(uid, address(accounts[uid]), share, last[uid], last[uid] + cutoff, scores,
                  sum(score for to, score in scores.items() if accounts.get(to) == accounts[uid]),
                  1.0 if single else sum(min(score, most[to]) for to, score in scores.items()))
            for uid, (share, scores) in sorted(votes.items(), key=lambda one: (-one[1][0], one[0]))
        )  # fmt: skip
        result = paid(votes.values(), 0.5 if single else kappa)
        if single and not result:
            result = {uid: 1 / count for uid in range(count)}  # the chain then pays every neuron the same
        wrote_ = [share for (share,) in list_in(more[wrote[number]], "H")]
        booked = (
            {uid: share / sum(wrote_) for uid, share in enumerate(wrote_) if share}
            if before and any(wrote_)
            else None
        )
        rounds.append(
            Round(number, split[number] / sum(split), single, kappa, voters, _accounts(voters, names, stakes, address(owner)),
                  result, booked, {uid: address(accounts[uid]) for uid in result if uid in accounts}, address(owner), silent)
        )  # fmt: skip
    return Found(
        network=network,
        netuid=netuid,
        name=_identity(told["name"])[0],
        block=block,
        latest=latest,
        born=number_in(told["NetworkRegisteredAt"], 8),
        moment=number_in(told["now"], 8) // 1000,
        owner=address(owner),
        hidden=bool(number_in(told["CommitRevealWeightsEnabled"], 1, 1)),
        started=bool(number_in(told["SubtokenEnabled"], 1)),
        power=sum(stakes[one.uid][0] for one in max(rounds, key=lambda one: one.part).voters),
        pool=(number_in(told["SubnetTAO"], 8) / RAO, number_in(told["SubnetAlphaIn"], 8) / RAO),
        tao_weight=weight,
        rounds=tuple(rounds),
    )


def _stakes(
    ask: Ask, hot: dict[int, bytes], accounts: dict[int, bytes], me: bytes, weight: float, at: str
) -> dict[int, tuple[float, float, frozenset[bytes]]]:
    """Validator -> its power in alpha, the part of it that others delegated to it, and the hotkeys that did."""
    parents = {uid: key_of("ParentKeys", hashed(key), me) for uid, key in hot.items()}
    children = {uid: key_of("ChildKeys", hashed(key), me) for uid, key in hot.items()}
    found = _values(ask, [*parents.values(), *children.values()], at)
    lend = {uid: list_in(found[key], "Q32s") for uid, key in parents.items()}
    give = {
        uid: sum(part for part, _ in list_in(found[key], "Q32s")) / (2**64 - 1)
        for uid, key in children.items()
    }
    keys = {*hot.values(), *(who for all_ in lend.values() for _, who in all_)}
    staked = {
        (key, net): key_of("TotalHotkeyAlpha", hashed(key), net) for key in keys for net in (me, u16(0))
    }
    owned = {key: key_of("Owner", hashed(key)) for key in keys}
    more = _values(ask, [*staked.values(), *owned.values()], at)

    def power(key: bytes) -> float:
        return (number_in(more[staked[key, me]], 8) + weight * number_in(more[staked[key, u16(0)]], 8)) / RAO

    told = {}
    for uid, key in hot.items():
        lent = [(who, power(who) * part / (2**64 - 1)) for part, who in lend[uid]]
        whole = power(key) * max(0.0, 1 - give[uid]) + sum(much for _, much in lent)
        others = [(who, much) for who, much in lent if much and more[owned[who]] != accounts[uid]]
        told[uid] = whole, sum(much for _, much in others), frozenset(who for who, _ in others)
    return told


def _accounts(
    voters: tuple[Voter, ...], names: dict[str, str], stakes: dict, owner: str
) -> tuple[Account, ...]:
    groups: dict[str, list[Voter]] = defaultdict(list)
    for one in voters:
        groups[one.account].append(one)
    found = []
    for account, some in groups.items():
        share = sum(one.share for one in some)
        whole = sum(stakes[one.uid][0] for one in some)

        def mean(name: str) -> float:
            return sum(one.share * getattr(one, name) for one in some) / share  # noqa: B023

        found.append(
            Account(
                address=account,
                name=names.get(account, ""),
                mine=account == owner,
                share=share,
                uids=tuple(one.uid for one in some),
                lent=sum(stakes[one.uid][1] for one in some) / whole if whole else 0.0,
                lenders=len({who for one in some for who in stakes[one.uid][2]}),
                own=mean("own"),
                kept=mean("kept"),
                scored=max(one.scored for one in some),
                until=max(one.until for one in some),
            )
        )
    return tuple(sorted(found, key=lambda one: (-one.share, one.address)))


# --------------------------------------------------------------------------
# in words
# --------------------------------------------------------------------------


def called(one: Account) -> str:
    """The account as it calls itself, or its address."""
    return one.name or f"{one.address[:6]}…{one.address[-4:]}"


def _part(share: float) -> str:
    return f"{share * 100:.0f} %" if share >= 0.01 or not share else "under 1 %"


def _many(count: int, what: str) -> str:
    return f"{count:,} {what}{'' if count == 1 else 's'}"


def who_decides(one: Round) -> str:
    """The first sentences of the report, and the ones for the launch board and the bulletin."""
    if one.single:
        first = next(iter(one.accounts), None)
        if first is None:
            return "The subnet lets one validator alone decide, and none has any power yet."
        whose = "the subnet's owner" if first.mine else f"{called(first)}, which is not the subnet's owner"
        return f"The subnet lets one validator alone decide, the one with the most power: that of {whose}."
    if not one.paid:
        return "No score counts yet, so the chain pays no miner."
    if one.decider is None:
        first, second = one.accounts[0], one.accounts[1]
        return (
            f"No account decides alone: it takes {one.needed} together. The strongest are {_whose(first)}, with "
            f"{_part(first.share)} of the scoring power, and {_whose(second)}, with {_part(second.share)}."
        )
    whose = (
        "the subnet's owner"
        if one.decider.mine
        else f"{called(one.decider)}, which is not the subnet's owner"
    )
    said = f"One account decides alone: {whose}, with {_part(one.decider.share)} of the scoring power."
    return f"{said} {the_others(one)}"


def _whose(one: Account) -> str:
    return "the subnet's owner" if one.mine else called(one)


def the_others(one: Round) -> str:
    """What would be paid without the account that decides."""
    left = len(one.accounts) - 1
    if one.otherwise is None:
        return "Nobody else gives a score, so nobody's scores can be compared with it."
    some = "the other account" if left == 1 else f"the other {left} accounts"
    if one.otherwise < SAME:
        return f"Without it, {some} would pay the same."
    return f"Without it, {some} would pay {_part(one.otherwise)} of the miners' pay to other neurons."


def _checked(found: Found, one: Round) -> str:
    if one.apart is None:
        why = (
            "the chain wrote down no pay"
            if found.block != found.latest
            else "the node has forgotten the last payout"
        )
        return f"not compared with the chain, as {why}"
    if one.apart <= SAME:
        return f"within the {SAME:.0%} tolerance for the recorded payout distribution"
    return (
        f"it does not agree with what the chain wrote down, by {_part(one.apart)} of the pay: "
        "do not rely on what follows"
    )


def to_markdown(found: Found) -> str:
    named = f", {found.name}" if found.name else ""
    when = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(found.moment))
    lines = [f"# Subnet {found.netuid}{named}: who decides what the miners are paid", ""]
    if not found.started:
        lines += [_NOT_YET, ""]
    for one in found.rounds:
        if not one.part:
            lines += [f"Mechanism {one.mechanism} gets none of the miners' pay.", ""]
            continue
        if sum(bool(some.part) for some in found.rounds) > 1:
            lines += [f"## Mechanism {one.mechanism}, {_part(one.part)} of the miners' pay", ""]
        lines += [f"**{who_decides(one)}**", ""]
        what = (
            f"The last payout, at block {found.block:,}"
            if found.block != found.latest
            else f"Block {found.latest:,}"
        )
        lines += [
            f"{what} ({when}), worked out again from the validators' scores: {_checked(found, one)}.",
            "",
        ]
        lines += [*_table(found, one), *_owner(one), *_after(found, one), *_earners(one)]
    return "\n".join([*lines, *_before(found), *_new(found), *_seat(found), *_limits(found)]) + "\n"


_NOT_YET = "The subnet is not started yet: until its owner does that, nobody is paid."


def told(found: Found) -> dict[str, str]:
    """The sentences of the report, for the page that draws the rest."""
    one = found.main
    parts = {"after": _after(found, one), "earners": _earners(one), "need": _new(found)[2:]}
    return {
        "decides": who_decides(one) if found.started else f"{_NOT_YET} {who_decides(one)}",
        "checked": _checked(found, one),
        "owner": the_owner(one),
        "seat": the_seat(found),
        **{name: " ".join(line for line in lines if line) for name, lines in parts.items()},
    }


def _table(found: Found, one: Round) -> list[str]:
    if not one.accounts:
        return []
    lines = [
        "| Account | Scoring power | Of it lent by others | Last scores | To its own neurons | Counted by the chain |",
        "|---|---|---|---|---|---|",
    ]
    for some in one.accounts[:_SHOWN]:
        lent = f"{_part(some.lent)}, by {_many(some.lenders, 'validator')}" if some.lenders else "nothing"
        own = f"{_part(some.own)}{', held back' if some.mine and some.own else ''}"
        gave = any(vote.scores for vote in one.voters if vote.uid in some.uids)
        name = f"{called(some)} (the owner)" if some.mine else called(some)
        ago = f"{_long(found.block - some.scored)} before"
        lines.append(f"| {name} | {_part(some.share)} | {lent} | {ago} | {own if gave else '-'} | "
                     f"{_part(some.kept) if gave else 'gives no score that counts'} |")  # fmt: skip
    if len(one.accounts) > _SHOWN:
        rest = sum(some.share for some in one.accounts[_SHOWN:])
        lines.append(f"| {len(one.accounts) - _SHOWN} more | {_part(rest)} together | | | | |")
    return [*lines, ""]


def the_owner(one: Round) -> str:
    """What the subnet's owner leaves to others by not scoring; empty if it does score."""
    if one.silent is None:
        return ""
    said = "The subnet's owner gives no score that counts"
    if not one.silent:
        return f"{said}, and has no validator with scoring power."
    enough = "and decide alone" if one.silent >= one.kappa else "which is not enough to decide alone"
    power = f"{said}. With its validator scoring too, it would have {_part(one.silent)} of the power"
    return f"{power} {enough}." if one.silent >= one.kappa else f"{power}, {enough}."


def _owner(one: Round) -> list[str]:
    said = the_owner(one)
    return [said, ""] if said else []


def _before(found: Found) -> list[str]:
    """Whether what the last payout shows was so on the days before."""
    if found.days is None:
        return []
    if not found.days:
        return [
            "The days before were not read: the node keeps no state from then, or the subnet is younger.",
            "",
        ]
    count, now = len(found.days), found.main.decider
    lines = [f"## The {count} days before" if count > 1 else "## The day before", ""]
    if now:
        same = sum(one.decider == now.address for one in found.days)
        said = f"The same account decided alone on {same} of {_many(count, 'day')}."
    else:
        said = f"No account decided alone on {sum(one.decider is None for one in found.days)} of {_many(count, 'day')}."
    known = [one.otherwise for one in found.days if one.otherwise is not None]
    if known:
        often = sum(one >= OTHERWISE for one in known)
        said += (
            f" The others would have paid at least 10 % differently on {often or 'none'} of them."
            if often or len(known) == count
            else f" The others would have paid at least 10 % differently on none of the {len(known)} on which any scored."
        )
        if often and often < len(known):
            said += " A difference on single days often only means that not all had renewed their scores yet."
    return [*lines, said, ""]


def _after(found: Found, one: Round) -> list[str]:
    """What follows if the account that decides does not score any more."""
    if one.single or one.decider is None:
        return []
    ends = max(0, one.decider.until + 1 - found.latest)
    who = "the subnet's owner" if one.decider.mine else called(one.decider)
    said = (
        f"If {who} gives no new scores, its scores stop counting {_long(ends)} from now"
        if ends
        else f"If {who} has given no new scores since this payout, its scores have stopped counting"
    )
    if len(one.accounts) == 1:
        return [f"{said}, and then nobody's do: the chain pays no miner.", ""]
    if one.next:
        whose = "the subnet's owner" if one.next.mine else called(one.next)
        return [
            f"{said}. Then {whose} decides alone, with {_part(one.next.share)} of the power that is left.",
            "",
        ]
    return [f"{said}. Then no account decides alone.", ""]


def _earners(one: Round) -> list[str]:
    """How the pay is spread; without names, as an account that gets much of it can be a pool of many."""
    if not one.paid:
        return []
    back = 1 - sum(share for _, share, _ in one.earners)
    if not one.earners:
        return ["All of the miners' pay goes to neurons of the subnet's owner: the chain holds it back.", ""]
    who, share, neurons = one.earners[0]
    if len(one.earners) == 1:
        rest = "All of the pay" if back <= 0.0005 else f"The rest, {_part(share)} of the pay,"
        said = f"{rest} goes to one account that is not the owner's, with {_many(neurons, 'neuron')}."
    else:
        rest = "The pay" if back <= 0.0005 else "The rest"
        said = (
            f"{rest} goes to {len(one.earners):,} accounts that are not the owner's; the largest gets {_part(share)}, "
            f"with {_many(neurons, 'neuron')}."
        )
    held = (
        f"{_part(back)} of the miners' pay goes to neurons of the subnet's owner: the chain holds it back. "
        * (back > 0.0005)
    )
    same = next((some for some in one.accounts if some.address == who and not some.mine), None)
    also = (
        f" That account also scores: {called(same)}, with {_part(same.share)} of the power." if same else ""
    )
    return [f"{held}{said}{also}", ""]


def _new(found: Found) -> list[str]:
    first = found.main
    if first.single or not first.voters:
        return []
    alpha = f"{found.newcomer:,.0f} alpha"
    if found.price is None:
        pool = f"The subnet's pool holds {found.pool[1]:,.0f}, so that much cannot be bought from it."
    else:
        pool = f"From the subnet's pool that would cost about {found.price:,.0f} TAO, as it is now."
    root = f" On root, {found.on_root:,.0f} TAO weigh as much." if found.on_root else ""
    sealed = (
        "Scores are sealed at first, so that nobody can copy them at once."
        if found.hidden
        else "Scores can be read as soon as they are given, so that others can copy them."
    )
    return [
        "## What somebody new would need",
        "",
        f"To decide alone against all who score now: the weight of {alpha}. {pool}{root}",
        "",
        sealed,
        "",
    ]


def the_seat(found: Found) -> str:
    """Who could take the subnet over; empty if nobody asked."""
    if found.seat is None:
        return ""
    return owner.told(found.seat, found.moment + (found.seat.block - found.block) * BLOCK_SECONDS)


def _seat(found: Found) -> list[str]:
    said = the_seat(found)
    return ["## Who could take over the subnet", "", said, ""] if said else []


def _limits(found: Found) -> list[str]:
    return [
        "An account here is a coldkey; one person can have several, and one account can stand for many people. "
        "Accounts that score the same may run the same program. The chain does not show why somebody scores as they do.",
    ]


def _long(blocks: int) -> str:
    minutes = blocks * BLOCK_SECONDS // 60
    for size, name in ((1440, "day"), (60, "hour")):
        if minutes >= 2 * size:
            return _many(round(minutes / size), name)
    return _many(max(1, minutes), "minute")


def as_data(found: Found) -> dict:
    """What the report says, for a program."""

    def account(one: Account) -> dict:
        return {
            "account": one.address,
            "name": one.name,
            "owner": one.mine,
            "neurons": list(one.uids),
            "power": round(one.share, 6),
            "lent": round(one.lent, 6),
            "lenders": one.lenders,
            "to_own_neurons": round(one.own, 6),
            "counted": round(one.kept, 6),
            "last_scores": one.scored,
            "count_until": one.until,
        }

    def of(one: Round) -> dict:
        return {
            "mechanism": one.mechanism,
            "part": round(one.part, 6),
            "one_validator_by_choice": one.single,
            "decides": who_decides(one),
            "needed": one.needed,
            "decider": one.decider and one.decider.address,
            "owner_silent_with": None if one.silent is None else round(one.silent, 6),
            "next": one.next and one.next.address,
            "otherwise": None if one.otherwise is None else round(one.otherwise, 6),
            "differs_from_chain": None if one.apart is None else round(one.apart, 6),
            "accounts": [account(some) for some in one.accounts],
            "paid": [
                {"account": who, "part": round(share, 6), "neurons": neurons}
                for who, share, neurons in one.earners
            ],
            "to_the_owner": round(1 - sum(share for _, share, _ in one.earners), 6) if one.paid else None,
        }

    voted = bool(found.main.voters) and not found.main.single
    return {
        "schema": SCHEMA,
        "network": found.network,
        "netuid": found.netuid,
        "name": found.name,
        "block": found.block,
        "latest_block": found.latest,
        "time": found.moment,
        "owner": found.owner,
        "sealed": found.hidden,
        "power": round(found.power, 3),
        "to_decide_alone": (
            {
                "alpha": round(found.newcomer, 3),
                "tao_from_the_pool": None if found.price is None else round(found.price, 3),
                "tao_on_root": None if found.on_root is None else round(found.on_root, 3),
            }
            if voted
            else None
        ),
        "takeover": found.seat and owner.as_data(found.seat),
        "rounds": [of(one) for one in found.rounds],
        "days": (
            None
            if found.days is None
            else [
                {
                    "block": one.block,
                    "decider": one.decider,
                    "otherwise": None if one.otherwise is None else round(one.otherwise, 6),
                }
                for one in found.days
            ]
        ),
    }


def brief(found: Found) -> dict:
    """The answer in a few words, for the launch board."""
    one = found.main
    first = next(iter(one.accounts), None) if one.single else one.decider
    return {
        "who": (
            "none"
            if not one.paid or not one.accounts
            else first and ("owner" if first.mine else "other") or "several"
        ),
        "single": one.single,
        "said": who_decides(one),
        "owner": the_owner(one),
        "owner_would_decide": bool(one.silent and one.silent >= one.kappa),
        "otherwise": one.otherwise,
        "as_the_chain": None if one.apart is None else one.apart <= SAME,
    }


def to_json(found: Found) -> str:
    return json.dumps(as_data(found), indent=2) + "\n"


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog=f"{started_as()} validators",
        description="Who decides what the miners of a subnet are paid: the last payout, worked out again from the "
        "validators' scores on the chain, and once more without the account that decides. No key is needed.",
        epilog="Exit code: 0, or 3 if the chain cannot be read.",
    )
    parser.add_argument("netuid", type=int, metavar="N", help="the number of the subnet")
    parser.add_argument(
        "--network",
        default="finney",
        metavar="NODE",
        help="finney (default), test, local, or the address of a node; for finney the public node that keeps the past is asked",
    )
    parser.add_argument(
        "--days",
        type=int,
        default=7,
        metavar="N",
        help="look at so many days before too, 0 to 90 (default 7)",
    )
    parser.add_argument("--json", action="store_true", help="emit JSON instead of Markdown")
    given = parser.parse_args(argv)
    if not 0 < given.netuid <= 0xFFFF:
        parser.error("the subnet must be a number from 1 to 65535")
    if not 0 <= given.days <= 90:
        parser.error("--days must be a number from 0 to 90")
    ask = node(HISTORY if given.network == "finney" else given.network)
    found = read(ask, given.netuid, given.network)
    if given.days:
        found = with_days(ask, found, given.days)
    (found,) = with_seats(ask, [found])
    print((to_json if given.json else to_markdown)(found), end="")
    return 0
