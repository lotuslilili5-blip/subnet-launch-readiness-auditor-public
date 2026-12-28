"""Who could take a subnet over: the chain's rule on made-up locks, and what is said about it."""

from __future__ import annotations

import math
import struct
import unittest

from auditor import owner
from auditor.accounts import address, hashed, key_of, u16
from auditor.chain import ChainError, storage_key, twox
from tests.fake_votes import account, block_hash

NOW = 9_821_000
OLD = NOW - 3 * owner.YEAR
ALPHA = 1_000_000  # that counts, in alpha
OWNER, RIVAL, THIRD = 1, 2, 3
RATE = 311_622


def lock(mass: float, conviction: float, last: int = NOW) -> bytes:
    return struct.pack(
        "<Q16sQ", round(mass * 1e9), round(conviction * 1e9 * 2**64).to_bytes(16, "little"), last
    )


class Locks:
    """``ask`` for subnet 7: ``lasting`` and ``fading`` give for each hotkey what is locked for it. The hotkey 100 is the
    one of the owner; each hotkey belongs to the account in ``owns``."""

    def __init__(
        self, lasting=(), fading=(), owns=None, born=OLD, names=None, rates=(None, RATE), netuid=7, moves=None
    ):
        number = lambda value, size=8: round(value).to_bytes(size, "little")  # noqa: E731
        raw = u16(netuid)
        self.stored = {
            storage_key("SubnetOwner", netuid): account(OWNER),
            storage_key("SubnetOwnerHotkey", netuid): account(100),
            storage_key("NetworkRegisteredAt", netuid): number(born),
            storage_key("SubnetAlphaOut", netuid): number((ALPHA + 300_000) * 1e9),
            storage_key("SubnetProtocolAlpha", netuid): number(100_000 * 1e9),
            "0x"
            + (twox(b"AlphaAssets", 2) + twox(b"AlphaBurned", 2) + twox(raw, 1) + raw).hex(): number(
                200_000 * 1e9
            ),
        }
        for name, rate in zip(("UnlockRate", "MaturityRate"), rates):
            if rate is not None:
                self.stored[key_of(name)] = number(rate)
        if moves:  # the first block for it, and the account, which only newer announcements name
            block, to = moves
            who = twox(account(OWNER), 1) + account(OWNER)
            self.stored[key_of("ColdkeySwapAnnouncements", who)] = number(block, 4) + bytes(32)
            if to:
                self.stored[key_of("ColdkeySwapReservedDestination", who)] = account(to)
        for name, some in (("HotkeyLock", lasting), ("DecayingHotkeyLock", fading)):
            for hot, value in dict(some).items():
                self.stored[key_of(name, raw, hashed(account(hot)))] = value
        for hot, who in ({100: OWNER, 102: RIVAL, 103: THIRD} | (owns or {})).items():
            if who:
                self.stored[key_of("Owner", hashed(account(hot)))] = account(who)
        for who, said in (names or {}).items():
            text = said.encode()
            self.stored[key_of("IdentitiesV2", hashed(account(who)))] = (
                bytes([len(text) << 2]) + text + b"\0" * 6
            )

    def __call__(self, method, params):
        if method == "state_getKeysPaged":
            prefix, most, after, _ = params
            there = sorted(one for one in self.stored if one.startswith(prefix) and one > (after or ""))
            return there[:most]
        assert method == "state_queryStorageAt", method
        return [{"changes": [[k, self.stored.get(k) and "0x" + self.stored[k].hex()] for k in params[0]]}]


def seat(*args, **more) -> owner.Seat:
    return owner.seats(Locks(*args, **more), [7], NOW, block_hash(NOW))[7]


class RuleTests(unittest.TestCase):
    def test_what_counts_is_what_neither_the_chain_holds_nor_anybody_burned(self):
        found = seat()
        self.assertEqual((found.alpha, found.needed), (ALPHA, 0.18 * ALPHA))
        self.assertEqual((found.claims, found.heir, found.next), ((), None, None))

    def test_conviction_grows_as_the_chain_works_it_out(self):
        found = seat(lasting={102: lock(200_000, 50_000, NOW - 1000)})
        (one,) = found.claims
        keeps = math.exp(-1000 / RATE)
        self.assertAlmostEqual(one.conviction, 50_000 * keeps + 200_000 * (1 - keeps), places=3)
        self.assertEqual((one.locked, one.account, one.mine), (200_000, address(account(RIVAL)), False))

    def test_a_lock_that_was_let_go_fades(self):
        unlock = owner.RATE  # nothing is stored for it on this chain
        found = seat(fading={102: lock(200_000, 50_000, NOW - 5000)})
        (one,) = found.claims
        stays, keeps = math.exp(-5000 / unlock), math.exp(-5000 / RATE)
        self.assertAlmostEqual(one.locked, 200_000 * stays, places=3)
        grown = unlock * (stays - keeps) / (unlock - RATE)
        self.assertAlmostEqual(one.conviction, 50_000 * keeps + 200_000 * grown, places=3)

    def test_two_rates_that_are_the_same(self):
        found = seat(fading={102: lock(200_000, 0, NOW - 5000)}, rates=(RATE, RATE))
        self.assertAlmostEqual(
            found.claims[0].conviction, 200_000 * 5000 / RATE * math.exp(-5000 / RATE), places=3
        )

    def test_what_the_owner_locks_counts_at_once(self):
        (one,) = seat(lasting={100: lock(150_000, 0)}).claims
        self.assertEqual((one.conviction, one.mine), (150_000, True))

    def test_both_kinds_of_one_hotkey_count_together(self):
        (one,) = seat(lasting={102: lock(1000, 900)}, fading={102: lock(500, 400)}).claims
        self.assertEqual((one.locked, one.conviction), (1500, 1300))

    def test_dust_does_not_count(self):
        self.assertEqual(seat(lasting={102: struct.pack("<Q16sQ", 99, bytes(16), NOW)}).claims, ())


class HeirTests(unittest.TestCase):
    ENOUGH = {102: lock(200_000, 180_001)}

    def test_more_than_the_line_and_more_than_anybody(self):
        self.assertEqual(seat(lasting=self.ENOUGH).heir.account, address(account(RIVAL)))
        self.assertIsNone(seat(lasting={102: lock(200_000, 180_000)}).heir)

    def test_not_in_the_first_year(self):
        found = seat(lasting=self.ENOUGH, born=NOW - owner.YEAR + 1)
        self.assertIsNone(found.heir)
        self.assertEqual(found.opens, NOW + 1)
        self.assertEqual(
            seat(lasting=self.ENOUGH, born=NOW - owner.YEAR).heir.account, address(account(RIVAL))
        )

    def test_two_hotkeys_below_the_line_do_not_add_up(self):
        self.assertIsNone(seat(lasting={102: lock(1e5, 1e5), 103: lock(1e5, 1e5)}, owns={103: RIVAL}).heir)

    def test_the_owner_holds_against_it_with_more_of_its_own(self):
        both = self.ENOUGH | {100: lock(180_002, 0)}
        self.assertIsNone(seat(lasting=both).heir)

    def test_another_hotkey_of_the_owner_holds_against_it_too(self):
        both = self.ENOUGH | {103: lock(300_000, 200_000)}
        self.assertIsNone(seat(lasting=both, owns={103: OWNER}).heir)

    def test_a_hotkey_that_belongs_to_nobody_takes_nothing(self):
        self.assertIsNone(seat(lasting=self.ENOUGH, owns={102: 0}).heir)


class NextTests(unittest.TestCase):
    def test_when_it_would_pass_the_line_if_nothing_else_changes(self):
        found = seat(lasting={102: lock(200_000, 0)})
        who, block = found.next
        self.assertEqual(who.account, address(account(RIVAL)))
        exactly = NOW + RATE * math.log(200_000 / 20_000)
        self.assertTrue(exactly <= block <= exactly + 7200, block)

    def test_never_with_less_than_the_line_locked(self):
        self.assertIsNone(seat(lasting={102: lock(179_000, 0)}).next)

    def test_not_before_the_first_year_is_over(self):
        found = seat(lasting={102: lock(200_000, 190_000)}, born=NOW - 1000)
        self.assertTrue(found.opens <= found.next[1] < found.opens + 7200)

    def test_not_past_what_the_owner_has(self):
        self.assertIsNone(seat(lasting={100: lock(200_001, 0), 102: lock(200_000, 0)}).next)

    def test_a_lock_that_fades_may_never_get_there(self):
        self.assertIsNone(seat(fading={102: lock(200_000, 0)}).next)

    def test_it_is_now_where_it_has_it_already(self):
        self.assertEqual(seat(lasting=HeirTests.ENOUGH).next[1], NOW)


class ManyTests(unittest.TestCase):
    def test_all_subnets_in_one_go(self):
        first, second = Locks(lasting={102: lock(5, 4)}), Locks(lasting={103: lock(3, 2)}, netuid=9)
        both = Locks()
        both.stored = first.stored | second.stored
        found = owner.seats(both, [7, 9], NOW, block_hash(NOW))
        self.assertEqual([round(found[one].claims[0].locked) for one in (7, 9)], [5, 3])

    def test_more_keys_than_a_node_gives_at_once(self):
        many = {hot: lock(hot, hot) for hot in range(101, 131)}
        ask, asked = Locks(lasting=many, owns=dict.fromkeys(many, RIVAL)), []

        def few(method, params):
            if method == "state_getKeysPaged":
                asked.append(params)
                params = [params[0], min(params[1], 1000), *params[2:]]
            return ask(method, params)

        old, owner.MOST = owner.MOST, 7
        self.addCleanup(setattr, owner, "MOST", old)
        self.assertEqual(len(owner.seats(few, [7], NOW, block_hash(NOW))[7].claims), 30)
        self.assertGreater(len(asked), 5)

    def test_another_shape_is_an_error(self):
        with self.assertRaises(ChainError):
            seat(lasting={102: b"\0" * 31})


class WordTests(unittest.TestCase):
    """What was found stands first, and the rule after it."""

    def test_nobody(self):
        said = owner.told(seat())
        self.assertTrue(
            said.startswith("No account has locked alpha to take it over. The rule: since "), said
        )
        self.assertIn("more than 18 % of the subnet's alpha (now 180,000)", said)
        self.assertIn("The owner need not agree.", said)
        self.assertIn("half of it counts after 30 days", said)

    def test_only_the_owner(self):
        said = owner.told(seat(lasting={100: lock(120_000, 0)}))
        self.assertTrue(
            said.startswith(
                "No other account has locked alpha to take it over; the owner has 12.0 %. The rule: "
            )
        )

    def test_the_owner_and_a_rival(self):
        said = owner.told(
            seat(lasting={100: lock(120_000, 0), 102: lock(30_000, 20_000)}, names={RIVAL: "Rival <b>"})
        )
        self.assertTrue(
            said.startswith(
                "The owner has the most conviction, 12.0 %. The nearest other account, Rival (b), has 2.0 %, "
                "with 3.0 % of the subnet's alpha locked. The rule: "
            ),
            said,
        )

    def test_one_that_is_on_its_way(self):
        said = owner.told(seat(lasting={102: lock(200_000, 37_000)}, names={RIVAL: "Rival"}))
        self.assertRegex(said, r"^Rival becomes the owner around \d+ \w+ 2027, if nothing else changes\. ")
        self.assertIn(
            "It has the most conviction, 3.7 %, with 20.0 % of the subnet's alpha locked; the owner has none.",
            said,
        )

    def test_one_that_has_more_than_the_owner_and_not_enough(self):
        said = owner.told(seat(lasting={102: lock(100_000, 37_000)}, names={RIVAL: "Rival"}))
        self.assertTrue(
            said.startswith("Rival, not the owner, has the most conviction, 3.7 %, with 10.0 %"), said
        )
        self.assertNotIn("becomes", said)

    def test_the_first_to_pass_need_not_be_the_nearest(self):
        said = owner.told(
            seat(
                lasting={102: lock(60_000, 50_000), 103: lock(400_000, 0)},
                names={RIVAL: "Rival", THIRD: "Third"},
            )
        )
        self.assertRegex(
            said, r"^Third becomes the owner around .*, if nothing else changes\. Rival, not the owner, has"
        )

    def test_one_that_waits_for_the_year(self):
        said = owner.told(seat(lasting={102: lock(1e5, 98_000)}, born=NOW - 100))
        self.assertRegex(
            said, r"The rule: from \d+ \w+ 20\d\d on, a year after its registration, the subnet goes to "
        )
        self.assertNotIn("(now", said)
        self.assertNotIn("becomes the owner", said)

    def test_one_that_has_it(self):
        found = seat(lasting=HeirTests.ENOUGH, names={RIVAL: "Rival"})
        self.assertTrue(owner.told(found).startswith("Rival becomes the owner with the next payout. It has "))
        self.assertEqual(owner.coming(found), "Rival becomes the owner with the next payout.")
        self.assertEqual(owner.coming(seat()), "")

    def test_the_owner_has_announced_a_move(self):
        found = seat(moves=(NOW + 7200, RIVAL), names={RIVAL: "Rival"})
        self.assertEqual((found.moves, found.to), (NOW + 7200, address(account(RIVAL))))
        self.assertRegex(
            owner.told(found, 1_798_000_000),
            r"^The owner has announced that it moves its account, and this subnet with it, to Rival, from "
            r"24 December 2026 on\. No account has locked alpha",
        )
        said = owner.told(seat(moves=(NOW - 7200, None)), 1_798_000_000)
        self.assertTrue(
            said.startswith(
                "The owner has announced that it moves its account, and this subnet with it, to another one. It can do so "
                "since 22 December 2026. "
            ),
            said,
        )
        self.assertEqual(seat().moves, None)
        self.assertEqual(
            owner.as_data(found)["announced_move"], {"from_block": NOW + 7200, "to": address(account(RIVAL))}
        )
        self.assertIsNone(owner.as_data(seat())["announced_move"])

    def test_for_a_program(self):
        told = owner.as_data(seat(lasting={102: lock(200_000, 37_000)}))
        self.assertEqual((told["needed"], told["possible_from_block"]), (180_000, OLD + owner.YEAR))
        self.assertEqual(told["claims"][0]["conviction"], 37_000)
        self.assertEqual(told["next_owner"]["account"], address(account(RIVAL)))


if __name__ == "__main__":
    unittest.main()
