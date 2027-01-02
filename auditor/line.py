"""Who has to go when somebody comes.

Where all places of a subnet are taken, whoever registers gets the place of somebody else. Whose, the chain decides by a
rule without any chance in it (``get_neuron_to_prune`` in its source): of those whose protection has ended the one with the
lowest pay, of equals the one that came first, and then the one with the lowest number. So the places stand in a line, and it
can be read before anybody comes.
"""

from __future__ import annotations

import time
from bisect import bisect_left
from collections.abc import Sequence
from dataclasses import dataclass, replace
from functools import cached_property
from heapq import heapify, heappop, heappush

from .accounts import address, hashed, key_of, list_in, number_in, u16
from .chain import Ask, storage_key
from .rulebook import RULES, _each
from .scores import _long
from .update.receipt import TIME_KEY

_ONE = (
    "SubnetworkN",
    "MaxAllowedUids",
    "ImmunityPeriod",
    "MinNonImmuneUids",
    "ImmuneOwnerUidsLimit",
    "NetworkRegistrationAllowed",
    "NetworkPowRegistrationAllowed",
    "SubnetOwner",
    "SubnetOwnerHotkey",
    "Emission",
)
# Where a subnet has nothing stored. So many unprotected places are never taken, if a subnet does not say another number.
_USUAL = {one.item: one.default for one in RULES} | {"MinNonImmuneUids": 10}


@dataclass(frozen=True)
class Line:
    """The places of a subnet as they stand after one block."""

    block: int
    moment: int
    places: int  # that the subnet may have
    open: bool  # can anybody take a place now?
    protection: int  # blocks for which a new one is protected
    spare: int  # so many unprotected places are never taken
    holders: tuple[bytes | None, ...]  # by number: the hotkey
    entered: tuple[int, ...]  # the block in which it came
    pays: tuple[int, ...]  # rao of alpha with the last payout, as miner and as validator
    kept: frozenset[int]  # the owner's, which nobody can take

    @property
    def taken(self) -> int:
        return len(self.holders)

    @property
    def free(self) -> int:
        """Places that nobody has: so many can come before anybody has to go."""
        return max(0, self.places - self.taken)

    def uid(self, hotkey: bytes) -> int | None:
        return self.holders.index(hotkey) if hotkey in self.holders else None

    def protected(self, uid: int) -> bool:
        """Against whoever comes in the next block."""
        return self.block + 1 - self.entered[uid] < self.protection

    def last_protected(self, uid: int) -> int:
        """The last block in which its protection holds."""
        return self.entered[uid] + self.protection - 1

    def at(self, block: int) -> Line:
        """The same some blocks later, if nobody came and all were paid as now: by then protection has ended."""
        return replace(self, block=block)

    @cached_property
    def order(self) -> tuple[int, ...]:
        """Who goes, if one after the other comes in the next block, until the first of these would have to go itself.

        They take the free places first. Whoever is not in this line keeps the place, however many come at once.
        """
        coming = self.block + 1
        free, safe = [], []
        for uid, (pay, entered) in enumerate(zip(self.pays, self.entered, strict=True)):
            if uid not in self.kept and self.holders[uid]:
                (safe if self.protected(uid) else free).append((pay, entered, uid))
        new = safe if self.protection else free
        new += [(0, coming, uid) for uid in range(self.taken, self.places)]
        heapify(free)
        heapify(safe)
        gone = []
        while line := free if len(free) > self.spare else safe:
            _, entered, uid = heappop(line)
            if entered == coming:
                break
            gone.append(uid)
            heappush(new, (0, coming, uid))
        return tuple(gone)

    @cached_property
    def standing(self) -> tuple[int, ...]:
        """Who can lose its place now. Those under protection stand in this line only if one of them would be the next: else
        the protection of many will have ended before so many have come."""
        count = next((number for number, uid in enumerate(self.order) if self.protected(uid)), None)
        return self.order[:count] if count else self.order


def lines(ask: Ask, wanted: Sequence[tuple[int, int, str]]) -> list[Line]:
    """The line of each subnet after a block: its number, the block, and the hash of the block."""
    hashes = [at for _, _, at in wanted]
    one = [{name: storage_key(name, netuid) for name in _ONE} for netuid, _, _ in wanted]
    told = _each(ask, [([*keys.values(), TIME_KEY], at) for keys, at in zip(one, hashes, strict=True)])
    counts = [number_in(some[keys["SubnetworkN"]], 2) for some, keys in zip(told, one, strict=True)]
    hot, since = (
        [
            [key_of(name, u16(netuid), u16(uid)) for uid in range(count)]
            for (netuid, _, _), count in zip(wanted, counts, strict=True)
        ]
        for name in ("Keys", "BlockAtRegistration")
    )
    places = _each(ask, [((*keys, *more), at) for keys, more, at in zip(hot, since, hashes, strict=True)])
    holders = [[some[key] for key in keys] for some, keys in zip(places, hot, strict=True)]
    owns = [{key: key_of("Owner", hashed(key)) for key in keys if key} for keys in holders]
    colds = _each(ask, [(keys.values(), at) for keys, at in zip(owns, hashes, strict=True)])

    found = []
    for number, (_, block, _) in enumerate(wanted):
        some = {name: told[number][key] for name, key in one[number].items()}

        def count(name: str, size: int = 2, some: dict = some) -> int:
            return number_in(some[name], size, _USUAL.get(name, 0))

        entered = tuple(number_in(places[number][key], 8) for key in since[number])
        owner, hotkey = some["SubnetOwner"], some["SubnetOwnerHotkey"]
        mine = sorted(
            (entered[uid], uid)
            for uid, key in enumerate(holders[number])
            if key and owner and colds[number][owns[number][key]] == owner
        )
        most = count("ImmuneOwnerUidsLimit")
        kept = [uid for _, uid in mine][:most]
        if hotkey and hotkey in holders[number] and (first := holders[number].index(hotkey)) not in kept:
            kept = [first, *kept][:most]
        pays = [pay for (pay,) in list_in(some["Emission"], "Q")][: counts[number]]
        found.append(
            Line(
                block=block,
                moment=number_in(told[number][TIME_KEY], 8) // 1000,
                places=count("MaxAllowedUids"),
                open=bool(
                    count("NetworkRegistrationAllowed", 1) or count("NetworkPowRegistrationAllowed", 1)
                ),
                protection=count("ImmunityPeriod"),
                spare=count("MinNonImmuneUids"),
                holders=tuple(holders[number]),
                entered=entered,
                pays=(*pays, *[0] * (counts[number] - len(pays))),
                kept=frozenset(kept),
            )
        )
    return found


# --------------------------------------------------------------------------
# in words
# --------------------------------------------------------------------------


def _others(count: int) -> str:
    return f"{count:,} {'other' if count == 1 else 'others'}"


def _have(count: int) -> str:
    return "has" if count == 1 else "have"


def _spared(line: Line) -> str:
    return "the last unprotected place" if line.spare == 1 else f"the last {line.spare} unprotected places"


def rule(then: Line, now: Line) -> str:
    """Which blocks these are, and how it is settled who goes."""

    def block(line: Line) -> str:
        return f"block {line.block:,} ({time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime(line.moment))})"

    then_who = "the protected ones have to go" if now.protection else "nobody can come"
    if not now.spare:
        left = f"If none of these is left, {then_who}."
    elif now.spare == 1:
        left = f"The last one of these is never taken: if no more are left, {then_who}."
    else:
        left = f"The last {now.spare} of these are never taken: if no more are left, {then_who}."
    return (
        f"Here now is {block(now)}, and then is {block(then)}. Who goes is settled by a rule of the chain: of those whose "
        f"protection has ended the one with the lowest pay, and of equals the one that came first. {left} What a place is "
        "paid as a validator counts too. The order changes with each payout, and when the protection of a place ends."
    )


def _place(line: Line, uid: int) -> int | None:
    """Its position in the line, from 1."""
    return line.standing.index(uid) + 1 if uid in line.standing else None


def anew(then: Line, now: Line) -> bool:
    """Were the places numbered anew since? So it is where the owner took some away, also if as many came later."""
    had = {hotkey: uid for uid, hotkey in enumerate(then.holders) if hotkey}
    return now.taken < then.taken or any(
        had.get(hotkey, uid) != uid and then.entered[had[hotkey]] == entered
        for uid, (hotkey, entered) in enumerate(zip(now.holders, now.entered, strict=True))
    )


def _was(then: Line, now: Line, uid: int) -> int | None:
    """The number that this place had then, if the miner has it since."""
    if now.entered[uid] > then.block:
        return None
    if (before := then.uid(now.holders[uid])) is not None:
        return before
    # under another hotkey: a miner can move its place to a new one, and then the block of its registration stays
    same = uid < then.taken and then.entered[uid] == now.entered[uid] and not anew(then, now)
    return uid if same else None


def moved(then: Line, now: Line, hotkey: bytes) -> int | None:
    """The number of its place, if that has another hotkey now and nobody took it."""
    had = then.uid(hotkey)
    gone = had is None or now.uid(hotkey) is not None or anew(then, now)
    return None if gone or now.entered[had] != then.entered[had] else had


def _before(line: Line, count: int) -> str:
    """What those were paid who have to go first."""
    unpaid = sum(not line.pays[uid] for uid in line.order[:count])
    if count == 1:
        return (
            "That one got nothing with the last payout."
            if unpaid
            else "That one was paid with the last payout."
        )
    if not unpaid:
        return "All of these were paid with the last payout, so the next payouts decide who stands where."
    if unpaid < count:
        return f"{unpaid:,} of these {count:,} got nothing with the last payout."
    if line.pays[line.order[count]]:
        return "None of these got anything with the last payout."
    return (
        "None of these got anything with the last payout, and neither did this miner: of those without pay, the one that "
        "came first goes first."
    )


def _free(now: Line) -> str:
    return f"{now.free:,} of {now.places:,} places {'is' if now.free == 1 else 'are'} free"


def _by_then(later: Line, uid: int) -> str:
    """Where it would stand some blocks later."""
    place = _place(later, uid)
    if place is None:
        return f"it would be {'' if later.spare == 1 else 'one of '}{_spared(later)}, which the chain does not take"
    return "it would be the first to go" if place == 1 else f"{_others(place - 1)} would have to go before it"


def _under_protection(now: Line, uid: int) -> list[str]:
    last = now.last_protected(uid)
    said = [f"It is protected up to block {last:,}, for about {_long(last - now.block)} more."]
    if uid in now.order:
        many = now.free + now.order.index(uid) + 1
        spared = f"the chain never takes {_spared(now)}, and then" if now.spare else "then"
        said.append(
            f"But if {many:,} came at once, it would go all the same: {spared} the protected ones have to go."
        )
    said.append(f"After that, if nobody came before and all were paid as now, {_by_then(now.at(last), uid)}.")
    if now.free:
        said.append(f"Nobody has to go now: {_free(now)}.")
    elif not now.open:
        said.append("Nobody can take a place now: the registration is closed.")
    return said


def _among_the_last(now: Line, uid: int) -> list[str]:
    """Unprotected, and not in the line."""
    first = [one for one in now.standing if not now.protected(one)]
    if now.protection or now.taken - len(now.kept) + now.free <= now.spare:
        which = (
            ("which this is" if first else "and this is it")
            if now.spare == 1
            else ("of which this is one" if first else "and this is one of them")
        )
        why = f"the chain never takes {_spared(now)}, {which}"
        if first:
            why = f"{_others(len(first))} {_have(len(first))} to go first, and {why}"
    else:
        why = "newcomers are not protected on this subnet, and without pay they go before it"
    keeps = f"it keeps its place, however many come at once: {why}. The next payout can change that."
    if now.free:
        said = [f"Nobody has to go now: {_free(now)}. Once {_these(now)} taken, {keeps}"]
    elif not now.open:
        said = [f"Nobody can take a place now: the registration is closed. As it stands, {keeps}"]
    else:
        said = [f"As it stands now, {keeps}"]
    # each protection that ends lets one more be taken: so once it stands in the line, it stays there
    ends = sorted({now.last_protected(one) for one in range(now.taken) if now.protected(one)})
    when = bisect_left(ends, True, key=lambda block: uid in now.at(block).standing)
    if when < len(ends):
        end = ends[when]
        said.append(
            f"That can also end with block {end + 1:,}, in about {_long(end + 1 - now.block)}, when others have lost their "
            f"protection: if nobody came before and all were paid as now, {_by_then(now.at(end), uid)}."
        )
    return said


def _these(now: Line) -> str:
    return "that one is" if now.free == 1 else "these are"


def _stands(now: Line, uid: int) -> list[str]:
    """Where it stands now."""
    if uid in now.kept:
        return ["Nobody can take this place: the chain keeps it for the owner of the subnet."]
    place = _place(now, uid)
    if place is None:
        return _under_protection(now, uid) if now.protected(uid) else _among_the_last(now, uid)
    first = place == 1
    before = "" if first else f"{_others(place - 1)} {_have(place - 1)} to go before it"
    if now.free:
        words = f"Nobody has to go now: {_free(now)}. Once {_these(now)} taken, {before or 'it is the first to go'}."
    elif not now.open:
        words = "Nobody can take a place now: the registration is closed. Were it open, " + (
            "it would be the first to go." if first else f"{_others(place - 1)} would have to go before it."
        )
    elif first:
        words = "It is the first to go: as the line stands now, whoever comes next gets this place."
    else:
        words = f"{before}. As the line stands now, whoever comes next gets UID {now.order[0]}."
    if now.protected(uid):
        some = sum(
            one not in now.kept and not now.protected(one) for one in range(now.taken) if now.holders[one]
        )
        words += f" It is protected up to block {now.last_protected(uid):,}, but that does not help" + (
            f": the chain never takes {_spared(now)}, and there {'is' if some == 1 else 'are'} only {some}."
            if some
            else ", as no place is unprotected."
        )
    return [words] if first else [words, _before(now, place - 1)]


def _went(then: Line, now: Line) -> tuple[int, list[int], list[int]]:
    """Since then: how many places got somebody new, the positions in the line of those who had them then, and the numbers
    of those who had not stood in it. A place that was taken twice counts once."""
    new = [uid for uid, entered in enumerate(now.entered) if entered > then.block]
    if anew(then, now):  # the owner took places away
        return len(new), [], []
    lost = {uid: _place(then, uid) for uid in new if uid < then.taken}
    return len(new), sorted(place for place in lost.values() if place), [uid for uid in lost if not lost[uid]]


def _outside(then: Line, others: list[int]) -> str:
    """Why these had not stood in the line."""
    kinds = {
        (
            "protected"
            if then.protected(uid)
            else "last" if uid not in then.kept and then.protection and then.spare else ""
        )
        for uid in others
    }
    last = f"{'' if then.spare == 1 else 'among '}{_spared(then)}"
    words = {
        frozenset({"protected"}): ", being protected",
        frozenset({"last"}): f", being {last}",
        frozenset({"protected", "last"}): f", being protected or {last}",
    }
    return words.get(frozenset(kinds), "")


def _since(then: Line, now: Line, uid: int) -> str:
    """What has happened in the line since then."""
    taken, lost, others = _went(then, now)
    was = _was(then, now, uid)
    had = None if was is None else _place(then, was)
    here = _place(now, uid)
    moved = "as now" if here == had else f"and at position {here:,} now" if here else "and is not in it now"
    first = (
        then.uid(now.holders[uid]) if was is None else None
    )  # the place it had then, if it took this one since
    span = _long(now.block - then.block)
    said = f"In the {'minute' if span == '1 minute' else span} before, "
    if now.taken < then.taken:
        said += f"the subnet went from {then.taken:,} to {now.taken:,} places"
        said += f", and {taken:,} of these got somebody new." if taken else "."
        if had:
            said += f" This miner stood at position {had:,} of the line then, {moved}."
    elif anew(then, now):
        said += f"{taken:,} {'place' if taken == 1 else 'places'} got somebody new, and the places were numbered anew."
        if had:
            said += f" This miner stood at position {had:,} of the line then, {moved}."
    elif not taken:
        said += "nobody took a place."
        if had:
            said += f" This miner stood at position {had:,} of the line then, {moved}."
    else:
        said += f"{taken:,} {'place' if taken == 1 else 'places'} got somebody new"
        free = taken - len(lost) - len(others)
        if free:
            said += ", and had been free" if free == taken else f", {free:,} of which had been free"
        said += "." + _losers(then, lost, others, bool(free), had)
    if first is None:
        return said
    if not anew(then, now) and now.entered[first] > then.block:
        return f"{said} This miner had lost its place, too, and took one again."
    return f"{said} This miner had a place then, too, and has this one only since."


def _losers(then: Line, lost: list[int], others: list[int], free: bool, had: int | None) -> str:
    """Where those who lost a place had stood in the line, and where this miner had."""
    if not lost and not others:
        return f" This miner stood at position {had:,} of the line then." if had else ""
    if len(lost) + len(others) == 1:
        who = "Who lost the other" if free else "Who lost it"
    else:
        who = "Those who lost them"
    if not lost:
        said = f" {who} had not stood in the line then{_outside(then, others)}."
        return said + (f" This miner stood at position {had:,}." if had else "")
    if others:
        who = f"{'One' if len(lost) == 1 else f'{len(lost):,}'} of those who lost them"
    # the last one says little where others went from far back
    half = (
        f", half of them among the first {lost[(len(lost) - 1) // 2]:,}"
        if len(lost) > 3 and lost[-1] > len(lost)
        else ""
    )
    me = f", and this miner at position {had:,}" if had else ""
    more = f"; {len(others):,} more had not stood in it{_outside(then, others)}" if others else ""
    return f" {who} had stood {_at(lost)} of the line then{half}{me}{more}."


def _at(lost: list[int]) -> str:
    """Only where it is each one from the first to the last, it may sound like that."""
    first, last = lost[0], lost[-1]
    if len(lost) == 1:
        return f"at position {first:,}"
    if len(lost) == 2:
        return f"at the positions {first:,} and {last:,}"
    if len(lost) == last - first + 1:
        return f"at the positions {first:,} to {last:,}"
    return f"between the positions {first:,} and {last:,}"


def told(then: Line, now: Line, hotkey: bytes) -> list[str]:
    """Is the place of this miner in danger? ``then``: the line some time before."""
    uid = now.uid(hotkey)
    if uid is None:
        had = then.uid(hotkey)
        if had is None:
            return [f"It has no place at block {now.block:,}."]
        if now.taken < then.taken:
            return [
                f"It has lost its place: the subnet went from {then.taken:,} to {now.taken:,} places, and at block "
                f"{now.block:,} this hotkey has none of them."
            ]
        if anew(then, now):
            return [
                f"It has lost its place: the places were numbered anew, and at block {now.block:,} this hotkey has none."
            ]
        if moved(then, now, hotkey) is None:
            return [
                f"It has lost its place: at block {now.block:,} somebody else has it. To ask about that one, ask for UID "
                f"{had}."
            ]
        other = now.holders[had]
        return [
            f"Nobody took its place, but at block {now.block:,} UID {had} has another hotkey: a miner can move its place to a "
            f"new one. What it is paid since is asked for with that one: `{address(other)}`.",
            *told(then, now, other),
        ]
    said = _stands(now, uid)
    return said if uid in now.kept else [*said, _since(then, now, uid)]


def drawn(then: Line, now: Line, hotkey: bytes) -> dict:
    """The same for a program, or for a picture. Positions count from 1; null: it is not in the line."""
    uid = now.uid(hotkey)
    if uid is None:  # the same place under another hotkey
        uid = moved(then, now, hotkey)
    before = then.uid(hotkey)
    if before is None and uid is not None:
        before = _was(then, now, uid)

    def unpaid(line: Line) -> int:
        return next(
            (number for number, one in enumerate(line.standing) if line.pays[one]), len(line.standing)
        )

    def protected(line: Line, uid: int | None) -> bool:
        return uid is not None and line.protected(uid)

    return {
        "then": {
            "block": then.block,
            "time": then.moment,
            "length": len(then.standing),
            "without_pay": unpaid(then),
            "position": None if before is None else _place(then, before),
            "protected": protected(then, before),
            "lost_since": _went(then, now)[1],
        },
        "now": {
            "block": now.block,
            "time": now.moment,
            "length": len(now.standing),
            "without_pay": unpaid(now),
            "position": None if uid is None else _place(now, uid),
            "protected": protected(now, uid),
            "first_to_go": now.order[0] if now.order and not now.free and now.open else None,
            "free_places": now.free,
        },
    }
