"""Before you join a subnet as a miner: what a place costs, whether the last ones who came got that back, and what a place gets
today. The chain is only read; no key is needed.
"""

from __future__ import annotations

import argparse
import json
import math
from collections.abc import Callable, Iterable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from statistics import median
from typing import TypeVar

from . import rulebook, scores
from .accounts import number_in
from .chain import RAO, Ask, ChainError, node, plain
from .invocation import reading, started_as
from .newcomers import (
    DAYS,
    EVERY,
    Newcomer,
    Terms,
    _few,
    _when,
    accounts,
    foremost_of,
    grid,
    others,
    pursue,
    readings,
    share,
    terms,
    the_price,
)
from .rulebook import RULES, Change, _length
from .scores import DAY, HISTORY, _readable, _until, numbers
from .update.receipt import TIME_KEY

SCHEMA = "subnet-auditor/join/1"
SEASONED = 10 * DAY  # who came later has not had the time to be judged by
# Where at least this part of those who had the place back was seen paid at one sample only, others will have been paid between
# two samples. Held against the chain's record of every payout: see docs/join.md.
_SHORT = 0.3
_SOME = 10  # with fewer that had it back nothing is said about it


@dataclass(frozen=True)
class Worth:
    """The newcomers who have had ten days: each one is in one of the four groups."""

    came: int
    back: int  # their pay was worth what the place had cost, or more
    less: int  # paid, but less than that
    none: int  # with no pay observed
    unknown: int  # paid, but nobody knows what the place had cost
    whose: int  # accounts that took these places
    back_whose: int  # accounts of those that had it back
    lost: int  # so many of all do not have the place any more
    back_lost: int  # so many of those that had it back do not
    lasted: float | None  # blocks: half of those who lost it had it for so many or fewer
    stay: int  # so many still have it and were paid at the last sample
    within: float | None  # blocks: half of those who had it back had it within so many
    cost: float | None  # TAO: what the middle one had paid for the place
    rates: tuple[float, ...]  # TAO left after the price, for each day that it had the place; the most first
    today: int = 0  # so many got as much as a place costs today, or more
    single: int = (
        0  # so many of those who had it back were seen paid at one sample only, and no more at the next one
    )

    @property
    def short(self) -> bool:
        """Pay ends so soon that others will have been paid between two samples, and can have had the place back with that."""
        return self.came > self.back >= _SOME and self.single >= _SHORT * self.back

    @property
    def judged(self) -> int:
        """All but those who were paid for a place of which nobody knows the price."""
        return self.came - self.unknown

    def these(self, whole: str = "these") -> str:
        """In words: those of whom it can be said whether the place came back."""
        return f"the {self.judged:,} that can be judged" if self.unknown else f"{whole} {self.came:,}"

    def above(self, cost: float) -> int:
        """So many would have earned more than a machine of this cost in TAO a day, while they had the place."""
        return sum(rate > cost for rate in self.rates)


def worth(some: Iterable[Newcomer], block: int, price: int = 0) -> Worth:
    """``some``: as they were at the block ``block``, without the owner's own. ``price``: of a place today, in rao."""
    some = [one for one in some if block - one.entered >= SEASONED and (one.paid or not one.voter)]
    known = [one for one in some if one.cost is not None]
    back = [one for one in known if one.back]
    less = sum(1 for one in known if one.paid and not one.back)
    unknown = sum(1 for one in some if one.cost is None and one.paid)
    rates = ((one.got - one.cost) / RAO / max(one.held / DAY, 0.5) for one in back if one.cost is not None)
    return Worth(
        came=len(some),
        back=len(back),
        less=less,
        none=len(some) - len(back) - less - unknown,
        unknown=unknown,
        whose=len({one.account for one in some}),
        back_whose=len({one.account for one in back}),
        lost=sum(one.gone for one in some),
        back_lost=sum(one.gone for one in back),
        lasted=median([one.held for one in some if one.gone] or [0]) or None,
        stay=sum(1 for one in some if one.pay and not one.gone),
        within=median(one.back[1] - one.entered for one in back if one.back) if back else None,
        cost=median(one.cost for one in known if one.cost is not None) / RAO if known else None,
        rates=tuple(sorted((rate for rate in rates if rate > 0), reverse=True)),
        today=sum(1 for one in some if one.got and one.got >= price),
        single=sum(one.times == one.once == 1 for one in back),
    )


@dataclass(frozen=True)
class Places:
    """What the places get today as miners, without those of the subnet's owner."""

    taken: int  # with the owner's
    pays: tuple[float, ...]  # TAO a day of each one that is paid; the most first
    accounts: int  # so many have a place that is paid
    top: float  # the part of these pays that one of them gets
    held: float  # the part of all miners' pay that falls to the owner's places: the chain gives it to nobody

    def above(self, cost: float) -> int:
        return sum(pay > cost for pay in self.pays)


def places(
    ask: Ask, netuids: Iterable[int], block: int, at: str, here: Mapping[int, Terms]
) -> dict[int, Places]:
    found = readings(ask, netuids, block, at)
    whose = accounts(ask, [(netuid, uid) for netuid, one in found.items() for uid in one.pay], at)
    result = {}
    for netuid, one in found.items():
        mine, by, pays = 0, {}, []
        for uid, pay in one.pay.items():
            account = whose.get((netuid, uid), b"")
            if account == here[netuid].owner:
                mine += pay
            else:
                by[account] = by.get(account, 0) + pay
                pays.append(here[netuid].a_day(pay)[1])
        rest = sum(by.values())
        result[netuid] = Places(
            len(one.entered),
            tuple(sorted(pays, reverse=True)),
            len(by),
            max(by.values()) / rest if rest else 0.0,
            mine / (mine + rest) if mine else 0.0,
        )
    return result


# --------------------------------------------------------------------------
# in words
# --------------------------------------------------------------------------


def _part(some: int, whole: int) -> str:
    return f"{some:,} ({share(some, whole)})"


def _of(part: float) -> str:
    return share(round(part, 9), 1)  # a sum of parts can miss the whole by less than that


def earned_back(one: Worth, came: int, days: int) -> list[str]:
    """Did those who came get back what the place had cost? ``came``: with those who have not had ten days."""
    if not came:
        return [f"In the last {days} days no miner took a place, so nobody can tell whether it pays."]
    if not one.came:
        whose = "a place," if came == 1 else f"{came:,} places, all of them"
        return [
            f"In the last {days} days miners took {whose} less than 10 days ago: too early to tell whether it pays."
        ]
    ago = f"10 to {days} days ago"
    if one.came == 1:
        if one.back:
            what = f"**It has earned back what the place had cost**, within {_length(one.within or 0)}."
        elif one.less:
            what = "**It was paid, but less than the place had cost.**"
        elif one.none:
            what = "**No pay was observed for it.**"
        else:
            what = "It was paid, but what the place had cost is not known."
        return [f"A miner took a place here {ago}. {what}"]
    whose = f"{one.whose:,} account{'s' * (one.whose != 1)}"
    said = [f"Miners took {one.came:,} places here {ago}, for {whose}."]
    if one.back:
        of = (
            ""
            if one.back == 1
            else f", of {one.back_whose:,} accounts," if one.back_whose > 1 else ", all of one account,"
        )
        said[0] += (
            f" **{_part(one.back, one.came).replace(' (', ' of them (')}{of} {'has' if one.back == 1 else 'have'} earned back "
            f"what the place had cost**, {'' if one.back == 1 else 'half of these '}within {_length(one.within or 0)}."
        )
    elif one.judged:
        whose = f"of {one.these()}" if one.unknown else "of them"
        said[0] += f" **None {whose} was seen to earn back what the place had cost.**"
    if one.less:
        was = "was" if one.less == 1 else "were"
        said.append(f"{_part(one.less, one.came)} {was} paid, but less than the place had cost.")
    if one.none:
        said.append(f"**For {_part(one.none, one.came)} no pay was observed.**")
    if one.unknown:
        was = "was" if one.unknown == 1 else "were"
        said.append(f"{_part(one.unknown, one.came)} {was} paid, but what the place had cost is not known.")
    if one.short:
        said.append(
            f"Pay is often short here: {_part(one.single, one.back)} of those who earned it back were seen paid at one sample "
            f"only, and no more {_length(EVERY)} later. So others will have been paid between two samples, and more of them may "
            "have earned the place back than is seen here."
        )
    return said


def kept_it(one: Worth) -> list[str]:
    """Do those who came still have the place? What it brings a day ends with it."""
    if not one.came:
        return []
    alone, here, at = one.came == 1, one.came - one.lost, "paid at the last sample."
    if one.stay == here > 1:
        paid = "all were"
    else:
        paid = "none was" if not one.stay else "one was" if one.stay == 1 else f"{one.stay:,} were"
    if not one.lost:
        if alone:
            return [f"It still has the place, {'and was' if one.stay else 'but was not'} {at}"]
        return [f"All of these still have the place, and {paid} {at}"]
    said, half = "It has" if alone else "All of these have", "" if alone else "half of them "
    if here:
        said = f"{one.lost:,} of these {one.came:,} ({share(one.lost, one.came)}) {'has' if one.lost == 1 else 'have'}"
        half = "" if one.lost == 1 else "half of these "
    said = f"**{said} lost the place since**, {half}within {_length(one.lasted or 0)}. Who wants to go on has to pay for a new one."
    if here == 1:
        said += f" The one that is still there was {'' if one.stay else 'not '}{at}"
    elif here and one.stay == here:
        said += f" The {here:,} that are still there were all {at}"
    elif here:
        said += f" Of the {here:,} that are still there, {paid} {at}"
    return [said]


def left_over(one: Worth) -> list[str]:
    """What a day brought them after the price of the place."""
    if one.judged < 2 or one.cost is None:
        return []
    every = [*one.rates, *[0.0] * (one.judged - len(one.rates))]
    middle, tenth = every[len(every) // 2], every[max(len(every) // 10, 1) - 1]
    if one.cost >= 0.000001:
        paid = f"{_few(one.cost)} TAO or less for the place. When that is taken off, the"
    else:
        paid = "nothing or next to nothing for the place. The"
    return [
        f"Half of them had paid {paid} middle one of all {'that can be judged ' if one.unknown else ''}had "
        f"{f'{_few(middle)} TAO left for each day that it had the place' if middle else 'nothing left'}"
        + (
            f", and the best tenth {_few(tenth)} TAO {'' if middle else 'for each day that they had it, '}or more."
            if tenth and one.judged >= 10
            else "."
        )
    ]


def now_paid(one: Places) -> list[str]:
    of = f"Of the {one.taken:,} taken places"
    if not one.taken:
        said = ["No place is taken yet."]
    elif one.taken == 1:
        get = f": {_few(one.pays[0])} TAO a day, by the last payout alone" if one.pays else ""
        said = [f"One place is taken, and it is **{'' if get else 'not '}paid as a miner now**{get}."]
    elif not one.pays:
        said = [f"{of} **none is paid as a miner now**."]
    elif len(one.pays) == 1:
        said = [
            f"{of} **one is paid as a miner now**: {_few(one.pays[0])} TAO a day, by the last payout alone."
        ]
    else:
        whose = "all of them of one account" if one.accounts == 1 else f"those of {one.accounts:,} accounts"
        said = [
            f"{of} **{len(one.pays):,} are paid as miners now**, {whose}. By the last payout alone the middle one of these gets "
            f"{_few(one.pays[len(one.pays) // 2])} TAO a day, the best one {_few(one.pays[0])}."
        ]
        if one.accounts > 1:
            said[0] += f" The account that gets most has {_of(one.top)} of it."
    if one.held:
        said.append(
            f"{_of(one.held)} of the miners' pay falls to places of the subnet's owner: the chain gives that to nobody."
        )
    return said


def with_a_machine(one: Worth, now: Places, cost: float) -> list[str]:
    """``cost``: of the reader's own machine, in TAO a day."""
    said, a_day = [], f"{_few(cost)} TAO a day" if cost else "nothing"
    if one.judged:
        some, alone = one.above(cost), one.came == 1
        if alone:
            many = "this one" if some else "not even this one"
        else:
            many = (
                f"{some:,} of {one.these()} ({share(some, one.judged)})" if some else f"none of {one.these()}"
            )
        said.append(
            f"**With a machine that costs {a_day}, {many} would have earned more than place and machine cost, for the days "
            f"that {'it' if alone else 'they'} had the place.**"
        )
    some = now.above(cost)
    than = "more than the machine costs" if said else f"more than {a_day}"
    if not now.pays:
        said.append("No place is paid now.")
    elif not some:
        said.append(f"No place gets {than} now{'' if said else ', the cost of the machine'}.")
    else:
        said.append(
            f"Of the places that are paid now {some:,} get {than}{'' if said else ', the cost of the machine'}.".replace(
                " 1 get ", " one gets "
            )
        )
    return said


def the_work(here: Terms) -> str:
    """Where a miner finds what it has to do: that is the first thing to know, and no number here tells it."""
    where = f"this code on the chain: {here.code}" if here.code else "no repository on GitHub on the chain."
    return f"What a miner has to do here, and with which hardware, the chain does not say. The owner names {where}"


def the_price_now(here: Terms) -> str:
    said = the_price(here) if here.open else "No place can be bought now."
    if here.puzzle:
        said += " A place can be had for computing work (proof of work), too: that one costs no TAO."
    return said


def the_price_of_today(one: Worth, here: Terms) -> list[str]:
    """What was worth it at the price of that day need not be worth it at the one of today."""
    if not one.came or one.cost is None or not here.open or one.today == one.back:
        return []
    price = f"{_few(here.price / RAO)} TAO" if here.price else "nothing"
    if one.came == 1:
        many = "this one" if one.today else "not even this one"
    else:
        many = f"{_part(one.today, one.came) if one.today else 'none'} of these {one.came:,}"
    return [f"A place costs {price} today. At that price {many} would have earned it back."]


# --------------------------------------------------------------------------
# one subnet
# --------------------------------------------------------------------------

What = TypeVar("What")


@dataclass(frozen=True)
class Found:
    network: str
    netuid: int
    days: int
    block: int  # the newest one
    moment: int
    last: int  # the block of the last sample
    terms: Terms
    came: int  # with those who have not had ten days
    worth: Worth
    places: Places
    decides: str | ChainError
    changes: tuple[Change, ...] | ChainError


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
        here = terms(ask, [netuid], head)
        with ThreadPoolExecutor(3) as pool:  # each waits for the node many times
            today = pool.submit(lambda: places(ask, [netuid], newest, head, here)[netuid])
            decides = pool.submit(
                _or_why_not, lambda: scores.told(scores.read(ask, netuid, network, newest))["decides"]
            )
            changes = pool.submit(
                _or_why_not,
                lambda: tuple(rulebook.history(ask, [netuid], max(1, newest - days * DAY), newest)),
            )
            some = others(pursue(ask, [netuid], blocks).get(netuid, []), here[netuid])
        moment = number_in(rulebook._all(ask, [TIME_KEY], head)[TIME_KEY], 8) // 1000
        now = today.result()
    return Found(
        network,
        netuid,
        days,
        newest,
        moment,
        blocks[-1],
        here[netuid],
        sum(1 for one in some if one.paid or not one.voter),
        worth(some, blocks[-1], here[netuid].price),
        now,
        decides.result(),
        changes.result(),
    )


def _or_why_not(what: Callable[[], What]) -> What | ChainError:
    """One part that cannot be read leaves the others as they are."""
    try:
        with _readable():
            return what()
    except ChainError as error:
        return error


_AT_MOST = 8  # changes that are written out


def the_rules(changes: tuple[Change, ...] | ChainError, netuid: int, days: int) -> list[str]:
    if isinstance(changes, ChainError):
        return [f"Not read: {changes}."]
    if not changes:
        return [f"In the last {days} days none of the {len(RULES)} rules that are compared was changed."]
    times = "once" if len(changes) == 1 else f"{len(changes):,} times"
    lines = [
        f"**In the last {days} days a rule was changed {times}**, the last time on {_when(changes[0].moment)}:",
        "",
    ]
    lines += [rulebook.line(one, changes, starred=False) for one in changes[:_AT_MOST]]
    if len(changes) > _AT_MOST:
        lines.append(
            f"- and {len(changes) - _AT_MOST:,} before these: `{started_as()} rules {netuid} --days {days}`"
        )
    return lines


def to_markdown(found: Found, cost: float | None = None) -> str:
    here = found.terms
    name = f" ({plain(here.name)})" if here.name else ""
    lines = [
        f"# Before you join subnet {found.netuid}{name}",
        "",
        f"What the chain shows at block {found.block:,}, {_when(found.moment)}. It is no advice: what others got says what "
        "happened, not what you will get.",
    ]

    def part(title: str, paragraphs: Iterable[str]) -> None:
        lines.extend(["", f"## {title}"])
        for one in paragraphs:
            lines.extend(["", one])

    for one in foremost_of(here):
        lines += ["", one]
    lines += ["", the_work(here)]
    part("What a place costs", [the_price_now(here)])
    part(
        "Did it pay for those who came?",
        [
            " ".join(earned_back(found.worth, found.came, found.days)),
            *kept_it(found.worth),
            *left_over(found.worth),
            *the_price_of_today(found.worth, here),
        ],
    )
    part("What places get today", now_paid(found.places))
    if cost is None:
        lines += [
            "",
            "What your own machine costs is not in these numbers. Give it in TAO a day with `--cost`.",
        ]
    else:
        for one in with_a_machine(found.worth, found.places, cost):
            lines += ["", one]
    decides = f"Not read: {found.decides}." if isinstance(found.decides, ChainError) else found.decides
    part("Who decides what you get", [decides.removeprefix(f"{scores._NOT_YET} ")])  # that stands at the top
    part("Do the rules stay as they are?", ["\n".join(the_rules(found.changes, found.netuid, found.days))])
    part(
        "What this cannot tell",
        [
            f"Pay is sampled every 12 hours, the last time at block {found.last:,}, and what came between two samples is the "
            "middle of both. No pay observed is not the same as none: less than 1/65,535 of what all miners get reads as 0, and "
            "a pay can have come and gone in between. Who lost the place is counted with the last one, up to the block in "
            "which another took it. Pay "
            "is counted at the price that the subnet's alpha had at that time; selling it costs a fee and moves the price. "
            "What a place had cost is worked out from the price at the sample before, by the chain's own rule for it. The "
            "owner's places and those that only validate are left out. Hardware, electricity and work are not in any of these "
            "numbers, and the chain does not show why one miner earns more than another.",
        ],
    )
    return "\n".join(lines) + "\n"


def as_data(found: Found, cost: float | None = None) -> dict:
    one, here, now = found.worth, found.terms, found.places
    decides = None if isinstance(found.decides, ChainError) else found.decides
    changes = None
    if not isinstance(found.changes, ChainError):
        changes = [
            {"rule": change.item, "name": change.rule.name, "block": change.block, "time": _when(change.moment),
             "before": change.said[0], "after": change.said[1]}
            for change in found.changes
        ]  # fmt: skip
    return {
        "schema": SCHEMA,
        "network": found.network,
        "netuid": found.netuid,
        "name": plain(here.name),
        "repository": here.code or None,
        "block": found.block,
        "time": _when(found.moment),
        "days": found.days,
        "last_sample_block": found.last,
        "sample_interval_blocks": EVERY,
        "started": here.started,
        "open": here.open,
        "price_tao": here.price / RAO,
        "part_of_the_price_locked": round(here.pledge, 6),
        "for_computing_work": here.puzzle,
        "protection_blocks": here.protection,
        "places_taken": here.taken,
        "places": here.places,
        "came": found.came,
        "had_ten_days": one.came,
        "accounts": one.whose,
        "earned_back": one.back,
        "paid_less_than_the_price": one.less,
        "no_pay_observed": one.none,
        "price_not_known": one.unknown,
        "earned_back_within_blocks": one.within,
        "earned_back_accounts": one.back_whose,
        "earned_back_seen_paid_at_one_sample_only": one.single,
        "lost_the_place_since": one.lost,
        "lost_the_place_within_blocks": one.lasted,
        "earned_back_and_lost_the_place_since": one.back_lost,
        "still_there_and_paid": one.stay,
        "middle_price_paid_tao": one.cost,
        "got_as_much_as_a_place_costs_today": one.today,
        "left_over_tao_a_day": [float(f"{rate:.4g}") for rate in one.rates],
        "paid_places_tao_a_day": [float(f"{pay:.4g}") for pay in now.pays],
        "paid_accounts": now.accounts,
        "part_of_the_largest_account": round(now.top, 6),
        "part_of_the_owners_places": round(now.held, 6),
        "machine_tao_a_day": cost,
        "newcomers_above_the_machine": None if cost is None else one.above(cost),
        "places_above_the_machine": None if cost is None else now.above(cost),
        "who_decides": decides,
        "rules_changed": changes,
        "not_read": [str(part) for part in (found.decides, found.changes) if isinstance(part, ChainError)],
    }


MOST_TAO = 21_000_000  # there will never be more


def _cost(given: str) -> float:
    value = float(given)
    if not math.isfinite(value) or not 0 <= value <= MOST_TAO:
        raise ValueError
    return value


_cost.__name__ = "number of TAO"  # as argparse names it when it is none


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog=f"{started_as()} join",
        description="Before you take a place on a subnet as a miner: what it costs, how many of the last ones who came earned "
        "that back, what the places get today, who decides it, and whether the rules stay. No key is needed.",
        epilog="Exit code: 0, or 3 if the chain cannot be read.",
    )
    parser.add_argument("netuid", type=int, metavar="N", help="the number of the subnet")
    parser.add_argument(
        "--cost",
        type=_cost,
        metavar="TAO",
        help="what your machine costs in TAO a day: then the report says how many earned more than that",
    )
    parser.add_argument(
        "--network",
        default="finney",
        metavar="NODE",
        help="finney (default), test, local, or the address of a node; for finney the public node that keeps the past is asked",
    )
    parser.add_argument("--json", action="store_true", help="emit JSON instead of Markdown")
    given = parser.parse_args(argv)
    if not 0 < given.netuid <= 0xFFFF:
        parser.error("the subnet must be a number from 1 to 65535")
    ask = node(HISTORY if given.network == "finney" else given.network)
    reading(given.netuid, DAYS)
    found = look(ask, given.netuid, given.network)
    print(
        (
            json.dumps(as_data(found, given.cost), indent=2) + "\n"
            if given.json
            else to_markdown(found, given.cost)
        ),
        end="",
    )
    return 0
