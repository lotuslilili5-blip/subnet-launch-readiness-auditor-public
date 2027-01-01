"""What became of the miners who took a place on a subnet: who was paid, how soon, and who was replaced with no pay observed.

Every 12 hours one block is read: which place was taken when, and which was paid. The chain is only read; no key is needed.
"""

from __future__ import annotations

import argparse
import json
import time
from collections.abc import Iterable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from statistics import median

from .accounts import hashed, key_of, list_in, number_in, u16
from .chain import (
    AT_ONCE,
    BLOCK_SECONDS,
    RAO,
    Ask,
    ChainError,
    _identity,
    _values,
    node,
    plain,
    split,
    storage_key,
)
from .invocation import started_as
from .rulebook import _all, _blocks, _hashes, _length, _tao
from .scores import _APART, _NOT_YET, DAY, HISTORY, _readable, _until, numbers
from .update.receipt import TIME_KEY
from .update.watch import _sizes

SCHEMA = "slra-newcomers/1"
EVERY = 3_600  # blocks from one reading to the next: 12 hours
DAYS = 30


@dataclass(frozen=True)
class Reading:
    """The places of one subnet at one block."""

    block: int
    born: int  # the block in which the subnet was registered
    entered: tuple[int, ...]  # place -> the block in which it was taken
    pay: Mapping[int, int]  # place of a miner that is paid -> rao of alpha with each payout
    permits: frozenset[int]  # places that may validate


@dataclass(frozen=True)
class Newcomer:
    uid: int  # its place now
    entered: int
    last: int  # the last reading at which it was there
    paid: tuple[int, int] | None = None  # its first pay came after the one block, and by the other
    pay: int = 0  # at the last reading
    gone: bool = False
    voter: bool = False  # it may validate
    account: bytes = b""
    seat: int = -1  # its place when it came


# --------------------------------------------------------------------------
# reading the chain
# --------------------------------------------------------------------------

_ONE = {
    name: "twox64" if name.startswith("Mechanism") else "identity"
    for name in ("NetworksAdded", "NetworkRegisteredAt", "SubnetworkN", "Emission", "Dividends", "ValidatorPermit", "SubnetEmissionWeights", "SubnetEpochConsensus", "MechanismCountCurrent", "MechanismEmissionSplit")
}  # fmt: skip


def readings(ask: Ask, netuids: Iterable[int], block: int, at: str) -> dict[int, Reading]:
    """These subnets, as far as they are there at this block."""
    keys = {
        (netuid, name): storage_key(name, netuid, how) for netuid in netuids for name, how in _ONE.items()
    }
    found = _all(ask, keys.values(), at)
    told = {one: found[key] for one, key in keys.items()}
    there = [netuid for netuid, name in keys if name == "NetworksAdded" and number_in(told[netuid, name], 1)]
    places = {
        (netuid, uid): key_of("BlockAtRegistration", u16(netuid), u16(uid))
        for netuid in there
        for uid in range(number_in(told[netuid, "SubnetworkN"], 2))
    }
    shares = {
        (netuid, number): key_of("Incentive", u16(netuid + number * _APART))
        for netuid in there
        for number in range(max(1, number_in(told[netuid, "MechanismCountCurrent"], 1, 1)))
    }
    more = _all(ask, [*places.values(), *shares.values()], at)
    entered: dict[int, list[int]] = {netuid: [] for netuid in there}
    for (netuid, _), key in places.items():
        entered[netuid].append(number_in(more[key], 8))
    won: dict[int, list[list[int]]] = {netuid: [] for netuid in there}
    for (netuid, _), key in shares.items():
        won[netuid].append([share for (share,) in list_in(more[key], "H")])
    result = {}
    for netuid in there:
        pays = [pay for (pay,) in list_in(told[netuid, "Emission"], "Q")]
        earned = [part for (part,) in list_in(told[netuid, "Dividends"], "H")]
        parts = split(told[netuid, "SubnetEmissionWeights"])
        permits = [may for (may,) in list_in(told[netuid, "ValidatorPermit"], "?")]
        result[netuid] = Reading(
            block,
            number_in(told[netuid, "NetworkRegisteredAt"], 8),
            tuple(entered[netuid]),
            wages(
                pays,
                won[netuid],
                _sizes(told[netuid, "MechanismEmissionSplit"], len(won[netuid])),
                earned,
                (parts.miners, parts.validators) if parts else (0.41, 0.41),
                number_in(told[netuid, "SubnetEpochConsensus"], 1) == 1,
            ),
            frozenset(uid for uid, may in enumerate(permits) if may),
        )
    return result


def wages(
    stored: Sequence[int],
    shares: Sequence[Sequence[int]],
    sizes: Sequence[int],
    earned: Sequence[int],
    parts: tuple[float, float],
    alone: bool,
) -> dict[int, int]:
    """Place -> rao of alpha that it got as a miner with the last payout; only places that got something.

    ``stored``, the chain's Emission, is no such thing: it is what a place got as a miner and as a validator. And where
    all validators decide together it is counted as if miners and validators had equal parts of the new alpha. ``shares``: of
    the miners' pay, for each mechanism; ``sizes``: of the mechanisms; ``earned``: of the validators' pay; ``parts``: the
    miners' and the validators' of the new alpha; ``alone``: the validator with the most stake decides.
    """
    miners, validators = parts
    found = {}
    for uid, pay in enumerate(stored):
        won = sum(size * row[uid] for size, row in zip(sizes, shares, strict=True) if uid < len(row)) / sum(
            sizes
        )
        if not won or not pay or not miners:
            continue
        also = earned[uid] if uid < len(earned) else 0
        if alone:
            part = won * miners / (won * miners + also * validators)
        else:
            part = won / (won + also) * 2 * miners / (miners + validators)
        found[uid] = max(1, round(pay * part))
    return found


def accounts(ask: Ask, places: Sequence[tuple[int, int]], at: str) -> dict[tuple[int, int], bytes]:
    """(subnet, place) -> the account that its hotkey belongs to."""
    keys = {one: key_of("Keys", u16(one[0]), u16(one[1])) for one in places}
    hot = _all(ask, keys.values(), at)
    owns = {one: key_of("Owner", hashed(hot[key])) for one, key in keys.items() if hot[key]}
    cold = _all(ask, owns.values(), at)
    return {one: cold[key] or hot[keys[one]] or b"" for one, key in owns.items()}


# --------------------------------------------------------------------------
# from one reading to the next
# --------------------------------------------------------------------------


def follow(some: Iterable[Newcomer], before: Reading | None, now: Reading) -> list[Newcomer]:
    """The newcomers as they are at the reading ``now``, with those who came since ``before``."""
    if before is None or before.born != now.born:  # a number can be given to another subnet
        some, before = [], None
    known, start = list(some), before.block if before else now.born - 1
    where = _moved(known, now) if before and _trimmed(before, now) else None
    result, seen = [], set()
    for one in known:
        uid = where.get((one.uid, one.entered)) if where is not None else one.uid
        if one.gone or uid is None or uid >= len(now.entered) or now.entered[uid] != one.entered:
            result.append(replace(one, gone=True, pay=0))
        else:
            seen.add(uid)
            result.append(_there(replace(one, uid=uid), start, now))
    for uid, entered in enumerate(now.entered):
        if entered > start and uid not in seen:
            result.append(_there(Newcomer(uid, entered, now.block, seat=uid), start, now))
    return sorted(result, key=lambda one: (one.entered, one.uid))


def _there(one: Newcomer, start: int, now: Reading) -> Newcomer:
    pay = now.pay.get(one.uid, 0)
    paid = one.paid or ((max(start, one.entered), now.block) if pay else None)
    return replace(one, last=now.block, paid=paid, pay=pay, voter=one.voter or one.uid in now.permits)


def _trimmed(before: Reading, now: Reading) -> bool:
    """Places were taken away. If they are filled again, somebody stands at a place that somebody else had, and is no newcomer."""
    other = any(
        one != then and one <= before.block for then, one in zip(before.entered, now.entered, strict=False)
    )
    return other or len(now.entered) < len(before.entered)


def _moved(known: Iterable[Newcomer], now: Reading) -> dict[tuple[int, int], int]:
    """Where places were taken away the others have moved up, in the same order: they are known by their block."""
    free: dict[int, list[int]] = {}
    for uid, entered in enumerate(now.entered):
        free.setdefault(entered, []).append(uid)
    where = {}
    for one in sorted((one for one in known if not one.gone), key=lambda one: one.uid):
        if free.get(one.entered):
            where[one.uid, one.entered] = free[one.entered].pop(0)
    return where


@dataclass(frozen=True)
class Fate:
    """Every newcomer is paid, lost or waiting. Who may validate and was never paid as a miner is not counted."""

    came: int
    accounts: int
    paid: int  # at one of the readings at least
    lost: int  # replaced with no pay observed
    waiting: int  # there, without any pay so far
    first_pay: float | None  # blocks: half of those paid had their first observed pay within so many
    late: int  # lower bound of the first observed pay interval exceeds current protection
    now: int  # so many are paid at the last reading
    pay: float  # rao of alpha that the middle one of these gets with each payout


def summary(some: Iterable[Newcomer], protection: int) -> Fate:
    some = [one for one in some if one.paid or not one.voter]
    paid = [(one.paid, one.entered) for one in some if one.paid]
    pays = [one.pay for one in some if one.pay]
    return Fate(
        came=len(some),
        accounts=len({one.account for one in some}),
        paid=len(paid),
        lost=sum(one.gone and not one.paid for one in some),
        waiting=sum(not one.gone and not one.paid for one in some),
        first_pay=median(by - entered for (_, by), entered in paid) if paid else None,
        late=sum(after - entered > protection for (after, _), entered in paid),
        now=len(pays),
        pay=median(pays) if pays else 0.0,
    )


# --------------------------------------------------------------------------
# one subnet, for whoever thinks of a place there, and for its owner
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Terms:
    """What a newcomer finds today."""

    name: str
    started: bool
    price: int  # rao of TAO
    protection: int  # blocks
    born: int
    owner: bytes
    taken: int
    places: int
    tempo: int
    alpha: float  # its price in TAO
    miners: float  # their part of the new alpha
    open: bool = True  # a place can be bought

    def a_day(self, pay: float) -> tuple[float, float]:
        """Alpha a day, and what it is worth in TAO."""
        alpha = pay / RAO * DAY / self.tempo if self.tempo else 0.0
        return alpha, alpha * self.alpha


_NOW = ("NetworkRegisteredAt", "SubnetOwner", "SubtokenEnabled", "NetworkRegistrationAllowed", "Burn", "ImmunityPeriod", "SubnetworkN", "MaxAllowedUids", "Tempo", "SubnetTAO", "SubnetAlphaIn", "SubnetEmissionWeights", "SubnetIdentitiesV3")  # fmt: skip


def terms(ask: Ask, netuids: Iterable[int], at: str) -> dict[int, Terms]:
    keys = {
        (netuid, name): storage_key(name, netuid, "blake2" if name == "SubnetIdentitiesV3" else "identity")
        for netuid in netuids
        for name in _NOW
    }
    found = _all(ask, keys.values(), at)
    result = {}
    for netuid in dict.fromkeys(netuid for netuid, _ in keys):
        one = {name: found[keys[netuid, name]] for name in _NOW}
        tao, alpha = (number_in(one[name], 8) for name in ("SubnetTAO", "SubnetAlphaIn"))
        parts = split(one["SubnetEmissionWeights"])
        result[netuid] = Terms(
            _identity(one["SubnetIdentitiesV3"])[0],
            bool(number_in(one["SubtokenEnabled"], 1)),
            number_in(one["Burn"], 8),
            number_in(one["ImmunityPeriod"], 2, 4096),
            number_in(one["NetworkRegisteredAt"], 8),
            one["SubnetOwner"] or b"",
            number_in(one["SubnetworkN"], 2),
            number_in(one["MaxAllowedUids"], 2, 256),
            number_in(one["Tempo"], 2, 360),
            tao / alpha if alpha else 0.0,
            parts.miners if parts else 0.41,
            bool(number_in(one["NetworkRegistrationAllowed"], 1, 1)),
        )
    return result


def grid(newest: int, days: int = DAYS) -> list[int]:
    """The blocks that are read: the same ones for everybody."""
    last = newest - newest % EVERY
    return [block for block in range(last - days * DAY, last + 1, EVERY) if block > 0]


def pursue(
    ask: Ask, netuids: Iterable[int], blocks: Sequence[int], known: Mapping[int, list[Newcomer]] | None = None
) -> dict[int, list[Newcomer]]:
    """The newcomers of these subnets up to the last of the blocks.

    Without ``known``, the newcomers at the first of the blocks, nobody who is there then is one.
    """
    netuids, hashes = list(netuids), _hashes(ask, blocks)
    some, before = {netuid: list(known.get(netuid, [])) for netuid in netuids} if known else {}, {}
    new: dict[int, list[tuple[int, Newcomer]]] = {}
    with ThreadPoolExecutor(AT_ONCE if len(netuids) == 1 else 3) as pool:
        for told in pool.map(lambda one: readings(ask, netuids, one, hashes[one]), blocks):
            for netuid, now in told.items():
                if now.block > blocks[0]:
                    last = before.get(netuid)
                    some[netuid] = follow(some.get(netuid, []), last, now)
                    since = last.block if last and last.born == now.born else 0
                    new.setdefault(now.block, []).extend(
                        (netuid, one) for one in some[netuid] if one.entered > since
                    )
                before[netuid] = now
            for gone in before.keys() - told.keys():
                del before[gone]
                some.pop(gone, None)
        whose = pool.map(
            lambda one: accounts(ask, [(netuid, some.seat) for netuid, some in new[one]], hashes[one]), new
        )
        of = {
            (netuid, one.seat, one.entered): found.get((netuid, one.seat), b"")
            for some_, found in zip(new.values(), whose, strict=True)
            for netuid, one in some_
        }
    return {
        netuid: [
            replace(one, account=one.account or of.get((netuid, one.seat, one.entered), b""))
            for one in some.get(netuid, [])
        ]
        for netuid in before
    }


@dataclass(frozen=True)
class Found:
    network: str
    netuid: int
    days: int
    block: int  # of the last reading
    moment: int
    terms: Terms
    fate: Fate
    terms_moment: int | None = None


def look(ask: Ask, netuid: int, network: str = "finney", days: int = DAYS) -> Found:
    if not 0 < netuid <= 0xFFFF:
        raise ChainError("the subnet must be a number from 1 to 65535")
    with _readable():
        newest, head = _until(ask, None)
        if netuid not in numbers(ask, head):
            raise ChainError(f"there is no subnet {netuid} on {network}")
        blocks = grid(newest, days)
        if len(blocks) < 2:
            raise ChainError("the chain is younger than a day, too young for this question")
        here = terms(ask, [netuid], head)[netuid]
        some = pursue(ask, [netuid], blocks).get(netuid, [])
        moment = number_in(_values(ask, [TIME_KEY], head)[TIME_KEY], 8) // 1000
    terms_moment = moment
    moment -= (newest - blocks[-1]) * BLOCK_SECONDS
    fate = summary(others(some, here), here.protection)
    return Found(network, netuid, days, blocks[-1], moment, here, fate, terms_moment)


def others(some: Iterable[Newcomer], here: Terms) -> list[Newcomer]:
    """Without the owner's own, and without those of another subnet that had this number before."""
    return [one for one in some if one.account != here.owner and one.entered >= here.born]


def _when(moment: int) -> str:
    return time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(moment))


def share(part: int, whole: int) -> str:
    """In per cent, and never nothing for something, nor all for less than all."""
    said = min(max(round(100 * part / whole), 1), 99) if 0 < part < whole else 100 * part // whole
    return f"{'under ' if part / whole < 0.005 and part else ''}{said} %"


def foremost(found: Found) -> list[str]:
    """What has to be known before anything else."""
    said = []
    if not found.terms.started:
        said.append(f"**{_NOT_YET}**")
    if not found.terms.miners:
        said.append("**The owner has set the miners' part of the new alpha to 0 %: miners get none of it.**")
    if not found.terms.open:
        said.append("**The owner has closed the registration: no place can be bought now.**")
    return said


def told(found: Found) -> list[str]:
    """What there is to say, a sentence or two in each: who came and what became of them."""
    fate = found.fate
    if not fate.came:
        said = [f"In the last {found.days} days no miner took a place."]
    else:
        places = "a place" if fate.came == 1 else f"{fate.came:,} places"
        whose = "one account" if fate.accounts == 1 else f"{fate.accounts:,} accounts"
        said = [f"In the last {found.days} days miners took {places}, for {whose}."]
        if fate.paid:
            alone = fate.paid == 1
            if alone:
                still = "it was" if fate.now else "it was not"
            elif fate.now > 1:
                still = f"{fate.now:,} ({share(fate.now, fate.came)}) were"
            else:
                still = "one of them was" if fate.now else "none of them were"
            said.append(
                f"**{fate.paid:,} ({share(fate.paid, fate.came)}) {'has' if alone else 'have'} been paid at least once.** "
                f"{'First pay was observed within' if alone else 'Median time to first observed pay was'} "
                f"{_length(fate.first_pay or 0)}. "
                f"**At the last sample, {still} paid.**"
            )
        else:
            said.append("**No pay was observed for these newcomers.**")
        if fate.lost:
            was = "was" if fate.lost == 1 else "were"
            said.append(
                f"**{fate.lost:,} ({share(fate.lost, fate.came)}) {was} replaced with no pay observed.**"
            )
        if fate.waiting:
            are = "is" if fate.waiting == 1 else "are"
            said.append(
                f"**{fate.waiting:,} ({share(fate.waiting, fate.came)}) {are} still there, with no pay observed.**"
            )
    return said


def today(found: Found) -> list[str]:
    fate, here = found.fate, found.terms
    said = []
    if here.open:
        full = here.taken >= here.places
        said.append(
            f"A place (UID) costs {_tao(here.price)} now; that is not given back, and the price moves with every place that "
            f"is taken. The place is protected for {_blocks(here.protection)}. "
            + (
                f"All {here.places:,} places are taken: whoever comes pushes out one that is no longer protected and is paid "
                "least."
                if full
                else f"{here.taken:,} of {here.places:,} places are taken: nobody is pushed out now."
            )
        )
    if fate.now:
        alpha, tao = here.a_day(fate.pay)
        whom = (
            "The newcomer that is paid"
            if fate.now == 1
            else f"The middle one of the {fate.now:,} newcomers that are paid"
        )
        said.append(f"{whom} gets {_few(alpha)} alpha a day, worth {_few(tao)} TAO.")
        if tao and here.price and here.open:
            days = here.price / RAO / tao
            many = (
                f"as much as {round(days):,} day{'s' * (round(days) != 1)}"
                if days >= 1
                else "less than one day"
            )
            said[-1] += f" A place costs {many} of that."
    if fate.late:
        whom = "one newcomer" if fate.late == 1 else f"{fate.late:,} newcomers"
        said.append(
            f"For {whom} the first pay was seen only after a time longer than today's protection. In between, when all places "
            "are taken, one without pay is among the first to be pushed out. The protection may have been another one when "
            "they came, and the owner can set a longer one."
        )
    return said


def _few(value: float) -> str:
    """Two digits that count."""
    return f"{float(f'{value:.2g}'):,.6f}".rstrip("0").rstrip(".") if value >= 0.000001 else "almost 0"


def to_markdown(found: Found) -> str:
    name = f" ({plain(found.terms.name)})" if found.terms.name else ""
    came, *rest = told(found)
    lines = [f"# The newcomers of subnet {found.netuid}{name}", ""]
    lines += [
        "Pay is sampled every 12 hours. Payments between samples can be missed. "
        f"The last sample was at block {found.block:,} (about {_when(found.moment)}).",
        "",
    ]
    for one in foremost(found):
        lines += [one, ""]
    lines += [came, ""]
    if rest:
        lines += [*(f"- {one}" for one in rest), ""]
    if found.terms_moment is not None:
        lines += [f"Current rules and prices read at {_when(found.terms_moment)}.", ""]
    for one in today(found):
        lines += [one, ""]
    lines += [
        "Newcomers who joined and left between readings can be missed. The sample excludes the owner's places and "
        "validator permit holders with no observed miner pay. Possible reasons for missing pay include a program that "
        "does not run, others that are better, or a "
        "subnet that pays only the best few.",
    ]
    return "\n".join(lines) + "\n"


def as_data(found: Found) -> dict:
    fate, here = found.fate, found.terms
    alpha, tao = here.a_day(fate.pay)
    return {
        "schema": SCHEMA,
        "network": found.network,
        "netuid": found.netuid,
        "name": plain(here.name),
        "days": found.days,
        "block": found.block,
        "time": _when(found.moment),
        "terms_time": _when(found.terms_moment) if found.terms_moment is not None else None,
        "sample_interval_blocks": EVERY,
        "protection_basis": "current",
        "started": here.started,
        "came": fate.came,
        "accounts": fate.accounts,
        "paid": fate.paid,
        "pushed_out_without_pay": fate.lost,
        "waiting": fate.waiting,
        "first_pay_within_blocks": fate.first_pay,
        "first_pay_after_protection": fate.late,
        "paid_now": fate.now,
        "alpha_a_day": round(alpha, 6),
        "worth_tao_a_day": round(tao, 9),
        "price_tao": here.price / RAO,
        "protection_blocks": here.protection,
        "places_taken": here.taken,
        "places": here.places,
        "miners_part": round(here.miners, 6),
    }


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog=f"{started_as()} newcomers",
        description="What became of the miners who took a place on a subnet: who was paid, how soon, and who was pushed out "
        "without any pay. For whoever thinks of a place there, and for the owner who sets the rules. No key is needed.",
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
        default=DAYS,
        metavar="N",
        help=f"who came in so many days, 1 to 90 (default {DAYS})",
    )
    parser.add_argument("--json", action="store_true", help="emit JSON instead of Markdown")
    given = parser.parse_args(argv)
    if not 0 < given.netuid <= 0xFFFF:
        parser.error("the subnet must be a number from 1 to 65535")
    if not 1 <= given.days <= 90:
        parser.error("--days must be a number from 1 to 90")
    ask = node(HISTORY if given.network == "finney" else given.network)
    found = look(ask, given.netuid, given.network, given.days)
    print(json.dumps(as_data(found), indent=2) + "\n" if given.json else to_markdown(found), end="")
    return 0
