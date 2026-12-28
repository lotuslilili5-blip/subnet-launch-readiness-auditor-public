"""Who owns a subnet, and who could take it over.

A year after its registration a subnet can get another owner without the old one's doing. Whoever holds its alpha can lock
it for a hotkey, and the longer it is locked the more of it counts; the chain calls that conviction. With each payout the
chain looks for the hotkey that has the most. If that is more than 18 % of the subnet's alpha, and the hotkey belongs to
another account than the owner's, the subnet is that account's from then on. What is locked for the owner's hotkey counts
at once. An owner can also move the whole account to another one, and with it the subnet. Most announce that first, and
then the chain lets five days pass. All of this is written on the chain and worked out here as the chain does it (runtime
603, staking/lock.rs and swap/swap_coldkey.rs).
"""

from __future__ import annotations

import math
import struct
import time
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from functools import cached_property

from auditor.accounts import address, hashed, key_of, names_of, number_in, u16
from auditor.chain import BLOCK_SECONDS, RAO, Ask, ChainError, _values, plain, storage_key, twox

DAY = 86400 // BLOCK_SECONDS
YEAR = 7200 * 365 + 1800  # blocks
LINE = 0.18  # of the alpha that counts
RATE = 934_866  # blocks, for both rates, where the chain has none written down
MOST = 1000  # keys that a node gives at once
AHEAD = 730  # days that are looked at
_DUST = 100 / RAO
_KINDS = {"HotkeyLock": True, "DecayingHotkeyLock": False}  # does it stay as long as nobody lets it go?
_CANNOT = "the node gave no answer that can be read"


@dataclass(frozen=True)
class Lock:
    """Alpha that is locked for one hotkey, and what of it counts."""

    lasting: bool  # False: its holders let it go, and it becomes less from block to block
    mass: float
    conviction: float

    def after(self, blocks: int, rates: tuple[float, float], at_once: bool) -> Lock:
        """The same so many blocks later, if nobody touches it."""
        unlock, mature = rates
        keeps = math.exp(-blocks / mature)
        if self.lasting:
            mass, grown = self.mass, 1 - keeps
        else:
            stays = math.exp(-blocks / unlock)
            mass = self.mass * stays
            grown = (
                blocks / mature * keeps if unlock == mature else unlock * (stays - keeps) / (unlock - mature)
            )
        conviction = self.conviction * keeps + self.mass * max(0.0, grown)
        return Lock(self.lasting, mass, mass if at_once else conviction)


@dataclass(frozen=True)
class Claim:
    """All that is locked for one hotkey of a subnet."""

    hotkey: str
    account: str  # that the hotkey belongs to; empty: to none
    name: str
    mine: bool  # that account is the subnet's owner
    at_once: (
        bool  # it is the hotkey that the owner named for the subnet: what is locked for it counts at once
    )
    locks: tuple[Lock, ...]

    @property
    def locked(self) -> float:
        return sum(one.mass for one in self.locks)

    @property
    def conviction(self) -> float:
        return sum(one.conviction for one in self.locks)


@dataclass(frozen=True)
class Seat:
    """One subnet's ownership at one block."""

    netuid: int
    block: int
    born: int
    owner: str
    alpha: float  # that counts: without what the chain itself holds, and what was burned
    claims: tuple[Claim, ...]  # the most conviction first
    rates: tuple[float, float] = field(default=(RATE, RATE))  # blocks: of what is let go, and of conviction
    moves: int | None = None  # the owner has announced to move its account, from this block on
    to: str = ""  # and the account that it moves to, where the announcement names it
    to_name: str = ""

    @property
    def needed(self) -> float:
        return LINE * self.alpha

    @property
    def opens(self) -> int:
        """The first block in which the chain looks."""
        return self.born + YEAR

    def _heir(self, claims: Sequence[Claim], block: int) -> Claim | None:
        most = max(claims, key=lambda one: one.conviction, default=None)
        if most is None or most.mine or not most.account or block < self.opens:
            return None
        return most if most.conviction > self.needed > 0 else None

    @property
    def heir(self) -> Claim | None:
        """Who becomes the owner with the next payout, as it is now."""
        return self._heir(self.claims, self.block)

    @property
    def rival(self) -> Claim | None:
        """The one with the most conviction that is not the owner's."""
        return next((one for one in self.claims if one.account and not one.mine), None)

    @cached_property
    def next(self) -> tuple[Claim, int] | None:
        """Who becomes the owner first, and by which block, if nobody locks, lets go, buys or burns any more."""
        if all(one.mine or one.locked <= self.needed for one in self.claims):
            return None
        first = max(0, self.opens - self.block)
        for blocks in (0, *range(first, AHEAD * DAY, DAY)):
            later = [self._after(one, blocks) for one in self.claims]
            if found := self._heir(later, self.block + blocks):
                return next(one for one in self.claims if one.hotkey == found.hotkey), self.block + blocks
        return None

    def _after(self, one: Claim, blocks: int) -> Claim:
        locks = tuple(lock.after(blocks, self.rates, one.at_once) for lock in one.locks)
        return Claim(one.hotkey, one.account, one.name, one.mine, one.at_once, locks)


def seats(ask: Ask, netuids: Iterable[int], block: int, at: str) -> dict[int, Seat]:
    """These subnets at a block, all with the same few questions."""
    try:
        return _seats(ask, sorted(set(netuids)), block, at)
    except (KeyError, TypeError, ValueError, AttributeError, IndexError, struct.error):
        raise ChainError(_CANNOT) from None


def _burned(netuid: int) -> str:
    raw = u16(netuid)
    return "0x" + (twox(b"AlphaAssets", 2) + twox(b"AlphaBurned", 2) + twox(raw, 1) + raw).hex()


def _of_account(name: str, who: bytes) -> str:
    return key_of(name, twox(who, 1) + who)


def _seats(ask: Ask, netuids: list[int], block: int, at: str) -> dict[int, Seat]:
    items = "SubnetOwner", "SubnetOwnerHotkey", "NetworkRegisteredAt", "SubnetAlphaOut", "SubnetProtocolAlpha"
    where = {(one, name): storage_key(name, one) for one in netuids for name in items}
    where |= {(one, "burned"): _burned(one) for one in netuids}
    where |= {(0, name): key_of(name) for name in ("UnlockRate", "MaturityRate")}
    found = _values(ask, list(where.values()), at)
    told = {name: found[key] for name, key in where.items()}
    unlock, mature = (float(number_in(told[0, name], 8, RATE)) for name in ("UnlockRate", "MaturityRate"))

    # one subnet has its keys in one place, and for several it is one walk through all of them
    alone = [u16(one) for one in netuids] if len(netuids) == 1 else [b""]
    kept = {}
    for name, lasting in _KINDS.items():
        for part in alone:
            for key in _keys(ask, key_of(name, part), at):
                raw = bytes.fromhex(key[-100:])  # the subnet, and the hotkey behind its hash
                kept[key] = int.from_bytes(raw[:2], "little"), raw[18:], lasting
    wanted = {key: one for key, one in kept.items() if one[0] in set(netuids)}
    values = _values(ask, list(wanted), at)
    locks: dict[tuple[int, bytes], list[Lock]] = defaultdict(list)
    for key, (netuid, hot, lasting) in wanted.items():
        mass, conviction, last = struct.unpack("<Q16sQ", values[key])
        lock = Lock(lasting, mass / RAO, int.from_bytes(conviction, "little") / 2**64 / RAO)
        at_once = hot == told[netuid, "SubnetOwnerHotkey"]
        now = lock.after(max(0, block - last), (unlock, mature), at_once)
        if now.mass >= _DUST or now.conviction >= _DUST:
            locks[netuid, hot].append(now)

    owns = {hot: key_of("Owner", hashed(hot)) for _, hot in locks}
    owners = {told[one, "SubnetOwner"] or bytes(32) for one in netuids}
    said = {who: _of_account("ColdkeySwapAnnouncements", who) for who in owners}
    goes = {who: _of_account("ColdkeySwapReservedDestination", who) for who in owners}
    cold = _values(ask, [*owns.values(), *said.values(), *goes.values()], at)
    accounts = {cold[key] for key in (*owns.values(), *goes.values())}
    names = names_of(ask, {who for who in accounts if who and any(who)}, at)

    def move(who: bytes) -> tuple[int | None, str, str]:
        if not (announced := cold[said[who]]):
            return None, "", ""
        to = address(cold[goes[who]]) if cold[goes[who]] else ""
        return struct.unpack("<I32x", announced)[0], to, names.get(to, "")

    def claim(netuid: int, hot: bytes) -> Claim:
        who = cold[owns[hot]] or b""
        account = address(who) if any(who) else ""
        mine = who == told[netuid, "SubnetOwner"]
        at_once = hot == told[netuid, "SubnetOwnerHotkey"]
        return Claim(address(hot), account, names.get(account, ""), mine, at_once, tuple(locks[netuid, hot]))

    seats_ = {}
    for one in netuids:
        out, held, burned = (
            number_in(told[one, name], 8) for name in ("SubnetAlphaOut", "SubnetProtocolAlpha", "burned")
        )
        claims = [claim(netuid, hot) for netuid, hot in locks if netuid == one]
        claims.sort(key=lambda some: (-some.conviction, some.hotkey))
        seats_[one] = Seat(
            netuid=one,
            block=block,
            born=number_in(told[one, "NetworkRegisteredAt"], 8),
            owner=address(told[one, "SubnetOwner"] or bytes(32)),
            alpha=max(0, out - held - burned) / RAO,
            claims=tuple(claims),
            rates=(unlock, mature),
            **dict(zip(("moves", "to", "to_name"), move(told[one, "SubnetOwner"] or bytes(32)))),
        )
    return seats_


def _keys(ask: Ask, prefix: str, at: str) -> list[str]:
    found: list[str] = []
    while True:
        some = ask("state_getKeysPaged", [prefix, MOST, found[-1] if found else None, at])
        if not isinstance(some, list) or not all(one.startswith(prefix) for one in some):
            raise ValueError("not the keys that were asked for")
        found += some
        if len(some) < MOST:
            return found


# --------------------------------------------------------------------------
# what is said about it
# --------------------------------------------------------------------------


def called(one: Claim) -> str:
    return _called(one.account, one.name)


def _called(account: str, name: str) -> str:
    return plain(name) or f"{account[:6]}…{account[-4:]}"


def _of(part: float, whole: float) -> str:
    share = part / whole if whole else 0.0
    return f"{share * 100:.1f} %" if share >= 0.001 or not part else "under 0.1 %"


def _date(found: Seat, block: int, moment: int | None) -> str:
    """The day of a block. ``moment``: the second of the seat's own one; without it that is now."""
    second = (int(time.time()) if moment is None else moment) + (block - found.block) * BLOCK_SECONDS
    day = time.gmtime(second)
    return f"{day.tm_mday} {time.strftime('%B %Y', day)}"


def coming(found: Seat, moment: int | None = None) -> str:
    """Who becomes the owner and when, in a sentence; empty if nobody does."""
    if not found.next:
        return ""
    who, block = found.next
    if block <= found.block:
        return f"{called(who)} becomes the owner with the next payout."
    return f"{called(who)} becomes the owner around {_date(found, block, moment)}, if nothing else changes."


def moving(found: Seat, moment: int | None = None) -> str:
    """What the owner has announced, in a sentence or two; empty if nothing. The chain wants that five days ahead."""
    if found.moves is None:
        return ""
    day = _date(found, found.moves, moment)
    said = "The owner has announced that it moves its account, and this subnet with it, to"
    said += f" {_called(found.to, found.to_name)}" if found.to else " another one"
    return f"{said}, from {day} on." if found.moves > found.block else f"{said}. It can do so since {day}."


def told(found: Seat, moment: int | None = None) -> str:
    """In a few sentences: what was found, and then the rule."""
    most, rival, whole = next(iter(found.claims), None), found.rival, "of the subnet's alpha locked"
    said = [one for one in (coming(found, moment), moving(found, moment)) if one]
    if most is None:
        said.append("No account has locked alpha to take it over.")
    elif rival is None:
        said.append(
            f"No other account has locked alpha to take it over; the owner has {_of(most.conviction, found.alpha)}."
        )
    else:
        its = f"{_of(rival.conviction, found.alpha)}, with {_of(rival.locked, found.alpha)} {whole}"
        if most.mine:
            said.append(f"The owner has the most conviction, {_of(most.conviction, found.alpha)}.")
            said.append(f"The nearest other account, {called(rival)}, has {its}.")
        else:
            mine = next((one for one in found.claims if one.mine), None)
            whom = "It" if found.next and found.next[0] == rival else f"{called(rival)}, not the owner,"
            has = _of(mine.conviction, found.alpha) if mine else "none"
            said.append(f"{whom} has the most conviction, {its}; the owner has {has}.")
    opened = found.block >= found.opens
    day, half = _date(found, found.opens, moment), round(found.rates[1] * math.log(2) / DAY)
    said.append(
        f"The rule: {f'since {day}' if opened else f'from {day} on'}, a year after its registration, the subnet goes to "
        "the account whose hotkey has the most conviction, if that is more than 18 % of the subnet's alpha"
        f"{f' (now {found.needed:,.0f})' if opened else ''}. The owner need not agree. Conviction is alpha that is locked "
        f"for a hotkey: half of it counts after {half} days, and for the owner's own hotkey all of it at once."
    )
    return " ".join(said)


def as_data(found: Seat) -> dict:
    """What the sentences say, for a program."""
    return {
        "block": found.block,
        "owner": found.owner,
        "alpha": round(found.alpha, 3),
        "needed": round(found.needed, 3),
        "possible_from_block": found.opens,
        "claims": [
            {
                "hotkey": one.hotkey,
                "account": one.account or None,
                "name": plain(one.name),
                "owner": one.mine,
                "locked": round(one.locked, 3),
                "conviction": round(one.conviction, 3),
            }
            for one in found.claims[:12]
        ],
        "announced_move": (
            None if found.moves is None else {"from_block": found.moves, "to": found.to or None}
        ),
        "next_owner": found.next and {"account": found.next[0].account, "around_block": found.next[1]},
    }
