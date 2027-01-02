"""Who has to go when somebody comes: the chain's rule, and what is read for it."""

import random
import re
import unittest
from dataclasses import replace

from auditor.accounts import address
from auditor.chain import storage_key
from auditor.line import Line, drawn, lines, moved, rule, told
from tests.fake_votes import HEAD, Votes, account, block_hash, held, key, many, u16


def chosen(now: int, pays: list, entered: list, kept: set, protection: int, spare: int) -> int | None:
    """``get_neuron_to_prune`` of the chain's source (runtime 603), line by line."""
    free_count = 0
    best_non_immune = best_immune = None
    for uid, (pay, since) in enumerate(zip(pays, entered, strict=True)):
        if uid in kept:
            continue
        one = (pay, since, uid)
        if max(0, now - since) < protection:
            if best_immune is None or one < best_immune:
                best_immune = one
        else:
            free_count += 1
            if best_non_immune is None or one < best_non_immune:
                best_non_immune = one
    if best_non_immune is None and best_immune is None:
        return None
    if free_count > spare and best_non_immune:
        return best_non_immune[2]
    return best_immune[2] if best_immune else None


def one_after_another(line: Line) -> list[int]:
    """Who goes if one after the other comes in the next block, until the first of these has to go itself. They get the free
    places first."""
    now, pays, entered = line.block + 1, list(line.pays), list(line.entered)
    pays += [0] * line.free
    entered += [now] * line.free
    gone = []
    while (uid := chosen(now, pays, entered, line.kept, line.protection, line.spare)) is not None:
        if entered[uid] == now:
            return gone
        gone.append(uid)
        pays[uid], entered[uid] = 0, now
    return gone


def line(pays, entered, kept=(), protection=100, spare=0, block=1000, **more) -> Line:
    count = len(pays)
    return Line(
        block=block,
        moment=0,
        places=count,
        open=True,
        protection=protection,
        spare=spare,
        holders=tuple(account(100 + uid) for uid in range(count)),
        entered=tuple(entered),
        pays=tuple(pays),
        kept=frozenset(kept),
        **more,
    )


class RuleTests(unittest.TestCase):
    def test_the_lowest_pay_then_who_came_first_then_the_lowest_number(self) -> None:
        self.assertEqual(line([5, 0, 0, 0, 3], [1, 30, 20, 20, 1]).order, (2, 3, 1, 4, 0))

    def test_as_the_chain_does_it(self) -> None:
        draw = random.Random(603)
        lengths = set()
        for _ in range(4000):
            count = draw.randint(1, 14)
            block = 1000
            one = line(
                [draw.choice((0, 0, 1, 2, 7)) for _ in range(count)],
                [draw.choice((block, block - 1, block - 99, block - 98, 500, 1)) for _ in range(count)],
                {uid for uid in range(count) if draw.random() < 0.1},
                draw.choice((0, 1, 2, 100, 5000)),
                draw.choice((0, 1, 3, 10)),
                block,
            )
            one = replace(one, places=count + draw.choice((-1, 0, 0, 0, 1, 2, 20)))
            with self.subTest(one):
                self.assertEqual(list(one.order), one_after_another(one))
            lengths.add(len(one.order))
        self.assertGreater(len(lengths), 10)

    def test_some_blocks_later(self) -> None:
        """Miner 3 is protected until block 1,089 and miner 4 until 1,099. By then both stand in the line."""
        one = line([0, 1, 9, 5, 4], [1, 1, 1, 990, 1000])
        self.assertEqual(one.order, (0, 1, 2))
        self.assertEqual((one.last_protected(3), one.last_protected(4)), (1089, 1099))
        self.assertEqual(one.at(1088).order, (0, 1, 2))
        self.assertEqual(one.at(1089).order, (0, 1, 3, 2))
        self.assertEqual(one.at(1099).order, (0, 1, 4, 3, 2))

    def test_who_comes_takes_the_free_places_first(self) -> None:
        """And then goes before those with pay, where nobody unprotected can go."""
        one = replace(line([3, 5], [990, 990], spare=10), places=4)
        self.assertEqual(one.order, ())
        self.assertEqual(replace(one, pays=(0, 5)).order, (0,))
        self.assertEqual(replace(line([0], [1], spare=3, protection=0), places=4).order, (0,))

    def test_a_number_without_a_hotkey_is_passed_over(self) -> None:
        one = line([0, 1, 2], [1, 1, 1])
        self.assertEqual(replace(one, holders=(None, *one.holders[1:])).order, (1, 2))


class ReadingTests(unittest.TestCase):
    def chain(self, pays=(0, 9, 9, 0, 5, 0), accounts=(1, 2, 3, 4, 5, 6), **more) -> Votes:
        votes = Votes(accounts, {0: 1.0}, {}, registered={3: HEAD - 50, 5: 2000})
        votes.stored[storage_key("Emission", 7)] = many("Q", pays)
        for name, (number, size) in {"MaxAllowedUids": (6, 2), "MinNonImmuneUids": (0, 2), **more}.items():
            votes.stored[storage_key(name, 7)] = number.to_bytes(size, "little")
        return votes

    def read(self, votes: Votes) -> Line:
        (one,) = lines(votes, [(7, HEAD, block_hash(HEAD))])
        return one

    def test_what_is_read(self) -> None:
        one = self.read(self.chain())
        self.assertEqual((one.block, one.places, one.taken, one.free, one.spare), (HEAD, 6, 6, 0, 0))
        self.assertEqual(one.protection, 4096)
        self.assertTrue(one.open)
        self.assertEqual(one.moment, 1_798_460_000)
        self.assertEqual(one.uid(account(103)), 3)
        self.assertIsNone(one.uid(account(77)))
        self.assertEqual(one.kept, {0})  # the owner's hotkey
        self.assertEqual(one.order, (5, 4, 1, 2, 3))  # 3 is protected, and has no pay

    def test_the_owners_first_places_are_kept(self) -> None:
        """Account 1 owns the subnet and the neurons 0, 2 and 5; its first ones are kept, as many as the limit says."""
        mine = (1, 2, 1, 4, 5, 1)
        self.assertEqual(self.read(self.chain(accounts=mine)).kept, {0})
        self.assertEqual(self.read(self.chain(accounts=mine, ImmuneOwnerUidsLimit=(2, 2))).kept, {0, 2})

    def test_the_owners_hotkey_stands_before_its_other_places(self) -> None:
        votes = self.chain(accounts=(1, 2, 1, 4, 5, 1))
        votes.stored[storage_key("SubnetOwnerHotkey", 7)] = account(105)
        self.assertEqual(self.read(votes).kept, {5})
        votes.stored[storage_key("ImmuneOwnerUidsLimit", 7)] = b"\2\0"
        self.assertEqual(self.read(votes).kept, {5, 0})

    def test_the_hotkey_of_the_subnet_can_belong_to_another_account(self) -> None:
        votes = self.chain(accounts=(1, 2, 3, 4, 5, 6))
        votes.stored[storage_key("SubnetOwnerHotkey", 7)] = account(104)
        self.assertEqual(self.read(votes).kept, {4})

    def test_free_places_and_a_closed_door(self) -> None:
        one = self.read(self.chain(MaxAllowedUids=(256, 2), NetworkRegistrationAllowed=(0, 1)))
        self.assertEqual((one.free, one.open), (250, False))
        one = self.read(self.chain(NetworkRegistrationAllowed=(0, 1), NetworkPowRegistrationAllowed=(1, 1)))
        self.assertTrue(one.open)  # by computing work

    def test_what_is_usual_where_nothing_is_stored(self) -> None:
        votes = self.chain()
        for name in ("MaxAllowedUids", "MinNonImmuneUids", "Emission"):
            del votes.stored[storage_key(name, 7)]
        one = self.read(votes)
        self.assertEqual((one.places, one.spare, one.pays), (256, 10, (0,) * 6))

    def test_several_blocks_in_few_questions(self) -> None:
        votes = self.chain()
        some = lines(votes, [(7, one, block_hash(one)) for one in (HEAD - 7200, HEAD)])
        self.assertEqual([one.block for one in some], [HEAD - 7200, HEAD])
        self.assertLessEqual(len(votes.asked), 6)

    def test_a_subnet_without_anybody(self) -> None:
        votes = self.chain()
        votes.stored[storage_key("SubnetworkN", 7)] = b"\0\0"
        one = self.read(votes)
        self.assertEqual((one.taken, one.order), (0, ()))

    def test_an_account_without_an_owner_belongs_to_nobody(self) -> None:
        votes = self.chain()
        del votes.stored[key("Owner", held(account(102)))]
        self.assertEqual(self.read(votes).kept, {0})
        self.assertEqual(u16(7), b"\7\0")


DAY = 7200


def pair(now: dict, then: dict | None = None) -> tuple[Line, Line]:
    """A day apart. ``holders``: the hotkeys by number, if they are not those of ``line``."""
    made = []
    for given, block in ((then or now, 100_000 - DAY), (now, 100_000)):
        given = dict(given)
        holders, places, door = (given.pop(name, None) for name in ("holders", "places", "door"))
        one = line(block=block, **given)
        change = {"holders": holders, "places": places, "open": door}
        made.append(replace(one, **{name: value for name, value in change.items() if value is not None}))
    return made[0], made[1]


class WordTests(unittest.TestCase):
    """Miner 3 is asked about; its hotkey is account 103."""

    def told(self, *some: dict, who: int = 103) -> list[str]:
        return told(*pair(*some), account(who))

    def test_others_go_before_it(self) -> None:
        now = {"pays": [0, 0, 5, 7, 9], "entered": [10, 5, 1, 1, 1]}
        self.assertEqual(
            self.told(now),
            [
                "3 others have to go before it. As the line stands now, whoever comes next gets UID 1.",
                "2 of these 3 got nothing with the last payout.",
                "In the 24 hours before, nobody took a place. This miner stood at position 4 of the line then, as now.",
            ],
        )

    def test_it_is_the_first(self) -> None:
        now = {"pays": [5, 6, 7, 1, 9], "entered": [1] * 5}
        self.assertEqual(
            self.told(now)[0],
            "It is the first to go: as the line stands now, whoever comes next gets this place.",
        )
        self.assertEqual(len(self.told(now)), 2)

    def test_one_other(self) -> None:
        now = {"pays": [0, 6, 7, 1, 9], "entered": [1] * 5}
        self.assertEqual(
            self.told(now)[:2],
            [
                "1 other has to go before it. As the line stands now, whoever comes next gets UID 0.",
                "That one got nothing with the last payout.",
            ],
        )

    def test_it_has_no_pay_itself(self) -> None:
        now = {"pays": [0, 0, 0, 0, 9], "entered": [1, 2, 3, 4, 1]}
        self.assertEqual(
            self.told(now)[1],
            "None of these got anything with the last payout, and neither did this miner: of those without pay, the one "
            "that came first goes first.",
        )

    def test_all_before_it_are_paid(self) -> None:
        now = {"pays": [3, 4, 5, 6, 9], "entered": [1] * 5}
        self.assertEqual(
            self.told(now)[1],
            "All of these were paid with the last payout, so the next payouts decide who stands where.",
        )

    def test_who_went_in_the_day_before(self) -> None:
        """Places 0 and 1 were taken anew. In the line of then they stood at 1 and 3; the miner at 4, and now at 2."""
        then = {"pays": [0, 2, 1, 3, 9], "entered": [1] * 5}
        now = {
            "pays": [0, 0, 1, 3, 9],
            "entered": [99_990, 99_991, 1, 1, 1],
            "holders": tuple(account(one) for one in (90, 91, 102, 103, 104)),
        }
        self.assertEqual(
            self.told(now, then)[-1],
            "In the 24 hours before, 2 places got somebody new. Those who lost them had stood at the positions 1 and 3 of the line "
            "then, and this miner at position 4.",
        )

    def test_the_protected_do_not_stand_in_the_line(self) -> None:
        """Unless they would be the next. Else the time passes before so many have come."""
        then = {"pays": [0, 2, 1, 0, 9], "entered": [1, 1, 1, 92_799, 92_799]}
        now = {"pays": [0, 2, 1, 3, 9], "entered": [1, 1, 99_990, 92_799, 99_991]}
        self.assertEqual(
            self.told(now, then)[-1],
            "In the 24 hours before, 2 places got somebody new. One of those who lost them had stood at position 2 of the line "
            "then; 1 more had not stood in it, being protected.",
        )
        first, second = pair(now, then)
        self.assertEqual((first.order, first.standing), ((0, 2, 1, 3), (0, 2, 1)))
        self.assertEqual(line([0, 0, 0], [999, 990, 980]).standing, (2, 1, 0))
        found = drawn(first, second, account(103))
        self.assertEqual((found["then"]["position"], found["then"]["protected"]), (None, True))
        self.assertEqual((found["now"]["position"], found["now"]["protected"]), (3, False))

    def test_half_of_those_who_went(self) -> None:
        """Where the places that were lost are not simply the first ones, the last of them says little."""
        then = {"pays": [0, 0, 0, 5, 6, 7, 8, 9], "entered": [1] * 8}
        now = {"pays": then["pays"], "entered": [99_990, 99_990, 99_990, 1, 1, 1, 1, 99_990]}
        self.assertIn(
            "4 places got somebody new. Those who lost them had stood between the positions 1 and 8 of the line then, half of them among "
            "the first 2, and this miner at position 4.",
            self.told(now, then)[-1],
        )

    def test_half_is_named_only_where_it_says_more(self) -> None:
        then = {"pays": list(range(9)), "entered": [1] * 9}

        def went(*some: int) -> str:
            entered = [99_990 if uid in some else 1 for uid in range(9)]
            return self.told({"pays": then["pays"], "entered": entered}, then)[-1]

        self.assertIn(
            "between the positions 1 and 9 of the line then, half of them among the first 5,",
            went(0, 2, 4, 6, 8),
        )
        self.assertIn("between the positions 1 and 9 of the line then, and this miner", went(0, 1, 8))
        self.assertIn("at the positions 1 to 4 of the line then.", went(0, 1, 2, 3))

    def test_nobody_who_went_had_stood_in_the_line(self) -> None:
        then = {"pays": [0, 2, 8, 3, 9], "entered": [1, 1, 92_799, 1, 92_799]}
        now = {"pays": [0, 2, 0, 3, 9], "entered": [1, 1, 99_990, 1, 1]}
        self.assertEqual(
            self.told(now, then)[-1],
            "In the 24 hours before, 1 place got somebody new. Who lost it had not stood in the line then, being "
            "protected. This miner stood at position 3.",
        )
        now["entered"][4] = 99_991
        self.assertIn(
            "2 places got somebody new. Those who lost them had not stood in the line then,",
            self.told(now, then)[-1],
        )

    def test_places_that_had_been_free(self) -> None:
        then = {"pays": [0, 2, 8], "entered": [1] * 3, "places": 9}
        now = {"pays": [0, 2, 8, 0], "entered": [1, 1, 1, 99_990], "places": 9}
        self.assertEqual(
            self.told(now, then)[-1], "In the 24 hours before, 1 place got somebody new, and had been free."
        )
        now["entered"][0] = 99_990
        self.assertEqual(
            self.told(now, then)[-1],
            "In the 24 hours before, 2 places got somebody new, 1 of which had been free. Who lost the other had stood at "
            "position 1 of the line then.",
        )

    def test_who_came_in_the_first_block_was_there(self) -> None:
        now = {"pays": [0, 2, 8, 9, 7], "entered": [1, 100_000 - DAY, 1, 1, 1]}
        self.assertIn("nobody took a place", self.told(now)[-1])

    def test_one_went(self) -> None:
        then = {"pays": [0, 2, 1, 3, 9], "entered": [1] * 5}
        now = {"pays": [0, 2, 1, 3, 9], "entered": [99_990, 1, 1, 1, 1]}
        self.assertEqual(
            self.told(now, then)[-1],
            "In the 24 hours before, 1 place got somebody new. Who lost it had stood at position 1 of the line then, and this miner "
            "at position 4.",
        )

    def test_some_who_went_had_not_been_in_the_line(self) -> None:
        """Place 2 was protected and paid then."""
        then = {"pays": [0, 2, 8, 3, 9], "entered": [1, 1, 92_799, 1, 1]}
        now = {"pays": [0, 2, 0, 3, 9], "entered": [99_990, 1, 99_991, 1, 1]}
        self.assertEqual(
            self.told(now, then)[-1],
            "In the 24 hours before, 2 places got somebody new. One of those who lost them had stood at position 1 of the line "
            "then, and this miner at position 3; 1 more had not stood in it, being protected.",
        )

    def test_protected(self) -> None:
        now = {"pays": [0, 2, 8, 3, 9], "entered": [1, 1, 1, 99_951, 1]}
        after = "After that, if nobody came before and all were paid as now, "
        self.assertEqual(
            self.told(now)[:2],
            [
                "It is protected up to block 100,050, for about 10 minutes more.",
                f"{after}2 others would have to go before it.",
            ],
        )
        now["spare"] = 3
        now["pays"] = [0, 2, 8, 9, 5]
        self.assertEqual(
            self.told(now)[1],
            f"{after}it would be one of the last 3 unprotected places, which the chain does not take.",
        )
        now["spare"] = 1
        self.assertEqual(
            self.told(now)[1],
            f"{after}it would be the last unprotected place, which the chain does not take.",
        )

    def test_by_then_the_protection_of_others_has_ended_too(self) -> None:
        """Miner 2 came before miner 3, so it loses its protection before, and has less pay."""
        now = {"pays": [5, 6, 1, 3, 9], "entered": [1, 1, 99_940, 99_951, 99_960]}
        self.assertIn("as now, 1 other would have to go before it.", self.told(now)[1])
        now["pays"][2] = 4
        self.assertIn("as now, it would be the first to go.", self.told(now)[1])

    def test_so_many_at_once_that_protection_ends_nowhere(self) -> None:
        """Without pay itself: after the unprotected ones it is the turn of those who are protected."""
        now = {"pays": [0, 2, 8, 0, 0], "entered": [1, 1, 1, 99_951, 99_950], "spare": 1}
        self.assertEqual(
            self.told(now)[1],
            "But if 4 came at once, it would go all the same: the chain never takes the last unprotected place, and then the "
            "protected ones have to go.",
        )
        now |= {"spare": 0, "places": 8}
        said = self.told(now)
        self.assertEqual(
            said[1], "But if 8 came at once, it would go all the same: then the protected ones have to go."
        )
        self.assertEqual(said[3], "Nobody has to go now: 3 of 8 places are free.")
        now |= {"places": 5, "door": False}
        self.assertEqual(self.told(now)[3], "Nobody can take a place now: the registration is closed.")

    def test_protection_does_not_help(self) -> None:
        """Only two are unprotected, and these are never taken."""
        now = {"pays": [0, 2, 0, 0, 9], "entered": [1, 1, 99_950, 99_951, 99_952], "spare": 2}
        said = self.told(now)
        self.assertEqual(
            said[0],
            "1 other has to go before it. As the line stands now, whoever comes next gets UID 2. It is protected up to block "
            "100,050, but that does not help: the chain never takes the last 2 unprotected places, and there are only 2.",
        )
        self.assertTrue(drawn(*pair(now), account(103))["now"]["protected"])
        now["pays"] = [0, 2, 0, 3, 9]
        self.assertEqual(self.told(now)[0], "It is protected up to block 100,050, for about 10 minutes more.")
        now = {"pays": [0] * 5, "entered": [99_950] * 5, "spare": 2}
        self.assertIn(
            "up to block 100,049, but that does not help, as no place is unprotected.", self.told(now)[0]
        )
        now["entered"] = [1, *[99_950] * 4]
        self.assertIn("never takes the last 2 unprotected places, and there is only 1.", self.told(now)[0])

    def test_the_last_unprotected_places(self) -> None:
        now = {"pays": [0, 2, 8, 9, 7], "entered": [1] * 5, "spare": 2}
        keeps = "As it stands now, it keeps its place, however many come at once: "
        said = self.told(now)
        self.assertEqual(
            said[0],
            f"{keeps}3 others have to go first, and the chain never takes the last 2 unprotected places, of which this is one. "
            "The next payout can change that.",
        )
        self.assertEqual(len(said), 2)  # nobody else is protected, so nothing changes with time alone
        now["spare"] = 1
        self.assertIn("never takes the last unprotected place, which this is.", self.told(now)[0])
        now = {"pays": [0, 2, 8, 9, 7], "entered": [99_950, 99_950, 99_950, 1, 99_950], "spare": 1}
        self.assertEqual(
            self.told(now)[0],
            f"{keeps}the chain never takes the last unprotected place, and this is it. The next payout can change that.",
        )

    def test_the_last_ones_are_safe_only_until_others_lose_their_protection(self) -> None:
        now = {"pays": [0, 2, 8, 1, 7], "entered": [99_950, 1, 99_920, 1, 99_960], "spare": 2}
        said = self.told(now)
        self.assertIn("the last 2 unprotected places, and this is one of them.", said[0])
        self.assertEqual(
            said[1],
            "That can also end with block 100,020, in about 4 minutes, when others have lost their protection: if nobody came "
            "before and all were paid as now, it would be the first to go.",
        )
        now["pays"][2] = 0  # and now this one goes before it
        self.assertEqual(
            self.told(now)[1],
            "That can also end with block 100,060, in about 12 minutes, when others have lost their protection: if nobody came "
            "before and all were paid as now, 2 others would have to go before it.",
        )

    def test_newcomers_without_protection_go_before_it(self) -> None:
        now = {"pays": [0, 2, 8, 9, 7], "entered": [1] * 5, "protection": 0}
        self.assertEqual(
            self.told(now)[0],
            "As it stands now, it keeps its place, however many come at once: newcomers are not protected on this subnet, "
            "and without pay they go before it. The next payout can change that.",
        )
        now["pays"][3] = 0
        self.assertEqual(
            self.told(now)[0],
            "1 other has to go before it. As the line stands now, whoever comes next gets UID 0.",
        )

    def test_without_protection_the_last_ones_are_kept_as_well(self) -> None:
        """Newcomers count as unprotected at once, and so do those who take the free places."""
        now = {"pays": [0, 2, 8, 9, 7], "entered": [1] * 5, "protection": 0}
        unprotected, last = "newcomers are not protected", "the chain never takes the last"
        for more, why in (
            ({"spare": 4}, unprotected),
            ({"spare": 5}, last),
            ({"spare": 4, "kept": {0}}, last),
            ({"spare": 5, "places": 6}, unprotected),
            ({"spare": 6, "places": 6}, last),
        ):
            found = pair(now | more)[1]
            self.assertNotIn(3, one_after_another(found))
            self.assertIn(why, self.told(now | more)[0], more)

    def test_it_came_in_the_very_block_that_is_compared(self) -> None:
        now = {"pays": [0, 2, 8, 9, 7], "entered": [1, 1, 1, 100_000 - DAY, 1]}
        self.assertEqual(self.told(now)[-1], "In the 24 hours before, nobody took a place.")
        self.assertTrue(drawn(*pair(now), account(103))["then"]["protected"])

    def test_a_place_of_the_owner(self) -> None:
        now = {"pays": [0, 2, 8, 9, 7], "entered": [1] * 5, "kept": {3}}
        self.assertEqual(
            self.told(now), ["Nobody can take this place: the chain keeps it for the owner of the subnet."]
        )

    def test_free_places(self) -> None:
        now = {"pays": [0, 2, 8, 9, 7], "entered": [1] * 5, "places": 9}
        self.assertEqual(
            self.told(now)[0],
            "Nobody has to go now: 4 of 9 places are free. Once these are taken, 4 others have to go before it.",
        )
        now["pays"] = [0, 20, 8, 1, 7]
        self.assertIn("Once these are taken, 1 other has to go before it.", self.told(now)[0])
        now |= {"pays": [3, 2, 8, 0, 7], "places": 6}
        self.assertEqual(
            self.told(now)[0],
            "Nobody has to go now: 1 of 6 places is free. Once that one is taken, it is the first to go.",
        )
        now["spare"] = 10
        self.assertEqual(
            self.told(now)[0],
            "Nobody has to go now: 1 of 6 places is free. Once that one is taken, it keeps its place, however many come at "
            "once: the chain never takes the last 10 unprotected places, and this is one of them. The next payout can change that.",
        )

    def test_a_closed_door(self) -> None:
        now = {"pays": [0, 2, 8, 9, 7], "entered": [1] * 5, "door": False}
        closed = "Nobody can take a place now: the registration is closed. "
        self.assertEqual(self.told(now)[0], f"{closed}Were it open, 4 others would have to go before it.")
        now["pays"] = [3, 2, 8, 0, 7]
        self.assertEqual(self.told(now)[0], f"{closed}Were it open, it would be the first to go.")
        now["spare"] = 10
        self.assertIn(f"{closed}As it stands, it keeps its place, however many", self.told(now)[0])

    def test_it_has_none(self) -> None:
        now = {"pays": [0, 2, 8, 9, 7], "entered": [1] * 5}
        self.assertEqual(self.told(now, who=77), ["It has no place at block 100,000."])
        gone = now | {
            "holders": tuple(account(one) for one in (100, 101, 102, 77, 104)),
            "entered": [1, 1, 1, 99_000, 1],
        }
        self.assertEqual(
            self.told(gone, now),
            [
                "It has lost its place: at block 100,000 somebody else has it. To ask about that one, ask for UID 3."
            ],
        )

    def test_it_has_moved_to_another_hotkey(self) -> None:
        """Nobody came: the block of the registration is the old one."""
        then = {"pays": [0, 2, 8, 1, 7], "entered": [1] * 5}
        now = then | {"holders": tuple(account(one) for one in (100, 101, 102, 77, 104))}
        self.assertEqual(
            self.told(now, then),
            [
                "Nobody took its place, but at block 100,000 UID 3 has another hotkey: a miner can move its place to a new one. "
                f"What it is paid since is asked for with that one: `{address(account(77))}`.",
                *self.told(now, then, who=77),
            ],
        )
        self.assertEqual(
            self.told(now, then, who=77)[-1],
            "In the 24 hours before, nobody took a place. This miner stood at position 2 of the line then, as now.",
        )
        for who in (77, 103):
            self.assertEqual(drawn(*pair(now, then), account(who))["then"]["position"], 2)
            self.assertEqual(drawn(*pair(now, then), account(who))["now"]["position"], 2)

    def test_the_owner_took_places_away(self) -> None:
        """Then the others get new numbers, and who stood where is not compared by number."""
        then = {"pays": [0, 2, 8, 9, 7], "entered": [1] * 5}
        now = {
            "pays": [0, 9, 7],
            "entered": [1] * 3,
            "holders": tuple(account(one) for one in (100, 103, 104)),
        }
        self.assertEqual(
            self.told(now, then)[-1],
            "In the 24 hours before, the subnet went from 5 to 3 places. This miner stood at position 5 of the line then, and "
            "at position 3 now.",
        )
        self.assertEqual(
            self.told(now, then, who=102),
            [
                "It has lost its place: the subnet went from 5 to 3 places, and at block 100,000 this hotkey has none of them."
            ],
        )
        now["entered"][0] = 99_000
        self.assertIn("went from 5 to 3 places, and 1 of these got somebody new.", self.told(now, then)[-1])
        self.assertEqual(drawn(*pair(now, then), account(103))["then"]["lost_since"], [])

    def test_it_lost_its_place_and_took_one_again(self) -> None:
        then = {"pays": [0, 2, 8, 1, 7], "entered": [1] * 5}
        now = {"pays": [0, 2, 8, 0, 7], "entered": [1, 1, 1, 99_990, 1]}
        self.assertEqual(
            self.told(now, then)[-1],
            "In the 24 hours before, 1 place got somebody new. Who lost it had stood at position 2 of the line then. This "
            "miner had lost its place, too, and took one again.",
        )

    def test_it_lost_its_place_and_took_another_one(self) -> None:
        """It stands under another number, but the places were not numbered anew."""
        then = {"pays": [0, 2, 8, 1, 7], "entered": [1] * 5}
        now = {
            "pays": [0, 0, 8, 0, 7],
            "entered": [1, 99_990, 1, 92_801, 1],
            "holders": tuple(account(one) for one in (100, 103, 102, 77, 104)),
        }
        self.assertEqual(
            self.told(now, then)[-1],
            "In the 24 hours before, 2 places got somebody new. Those who lost them had stood at the positions 2 and 3 of the "
            "line then. This miner had lost its place, too, and took one again.",
        )

    def test_where_the_places_were_numbered_anew_it_is_not_known_who_lost_which(self) -> None:
        """Number 3 has somebody new, but the one that had it can have been put on another number first."""
        then = {"pays": [0, 2, 8, 1, 7, 9], "entered": [1] * 6}
        now = {
            "pays": [0, 2, 8, 0, 9, 0],
            "entered": [1, 1, 1, 99_980, 1, 99_990],
            "holders": tuple(account(one) for one in (100, 101, 102, 77, 105, 103)),
        }
        said = self.told(now, then)[-1]
        self.assertIn("2 places got somebody new, and the places were numbered anew.", said)
        self.assertTrue(
            said.endswith(" This miner had a place then, too, and has this one only since."), said
        )

    def test_its_first_place_was_moved_and_not_lost(self) -> None:
        """The place went on under another hotkey, and the one from before came anew."""
        then = {"pays": [0, 2, 8, 1, 7], "entered": [1] * 5}
        now = {
            "pays": [0, 2, 8, 1, 7],
            "entered": [99_990, 1, 1, 1, 1],
            "holders": tuple(account(one) for one in (103, 101, 102, 77, 104)),
        }
        said = self.told(now, then)[-1]
        self.assertNotIn("had lost its place", said)
        self.assertTrue(
            said.endswith(" This miner had a place then, too, and has this one only since."), said
        )

    def test_places_that_were_taken_away_and_given_back(self) -> None:
        """As many as before: that the numbers are new ones is seen by who has them."""
        then = {"pays": [5, 0, 6, 1, 7], "entered": [1, 2, 3, 4, 5]}
        now = {
            "pays": [5, 6, 7, 0, 0],
            "entered": [1, 3, 5, 99_990, 99_991],
            "holders": tuple(account(one) for one in (100, 102, 104, 90, 91)),
        }
        self.assertEqual(
            self.told(now, then, who=104)[-1],
            "In the 24 hours before, 2 places got somebody new, and the places were numbered anew. This miner stood at position 5 "
            "of the line then, and at position 3 now.",
        )
        self.assertEqual(drawn(*pair(now, then), account(104))["then"]["lost_since"], [])
        self.assertIsNone(moved(*pair(now, then), account(101)))
        self.assertEqual(
            self.told(now, then, who=101),
            [
                "It has lost its place: the places were numbered anew, and at block 100,000 this hotkey has none."
            ],
        )

    def test_who_had_been_among_the_last_ones(self) -> None:
        """Neither protected nor in the line: the chain did not take these places then."""
        then = {"pays": [0, 2, 8, 3, 9], "entered": [1, 1, 1, 1, 92_799], "spare": 3}
        now = {"pays": [0, 2, 8, 3, 9], "entered": [1, 1, 99_990, 1, 1], "spare": 3}
        self.assertIn(
            "Who lost it had not stood in the line then, being among the last 3 unprotected places.",
            self.told(now, then)[-1],
        )
        now["entered"][4] = 99_990
        self.assertIn(
            "had not stood in the line then, being protected or among the last 3 unprotected places.",
            self.told(now, then)[-1],
        )
        now["entered"][0] = 99_990
        self.assertIn(
            "1 of the line then; 2 more had not stood in it, being protected or among the last 3 unprotected places.",
            self.told(now, then)[-1],
        )
        then["spare"] = 1
        then["entered"][4] = 1
        now["entered"] = [1, 1, 1, 1, 99_990]
        self.assertIn(
            "had not stood in the line then, being the last unprotected place.", self.told(now, then)[-1]
        )
        then["kept"] = {4}  # the owner's then: for that there is no reason to name
        self.assertIn("Who lost it had not stood in the line then. This", self.told(now, then)[-1])

    def test_one_minute(self) -> None:
        one = line([0, 2, 8, 1, 7], [1] * 5)
        self.assertIn("In the minute before, nobody took a place.", told(one, one.at(1005), account(103))[-1])

    def test_which_blocks_and_by_which_rule(self) -> None:
        then, now = pair({"pays": [1], "entered": [1], "spare": 10})
        then, now = replace(then, moment=1_798_768_800), replace(now, moment=1_798_855_200)
        self.assertEqual(
            rule(then, now),
            "Here now is block 100,000 (2027-01-02 02:00 UTC), and then is block 92,800 (2027-01-01 02:00 UTC). Who goes is "
            "settled by a rule of the chain: of those whose protection has ended the one with the lowest pay, and of equals "
            "the one that came first. The last 10 of these are never taken: if no more are left, the protected ones have to "
            "go. What a place is paid as a validator counts too. The order changes with each payout, and when the protection "
            "of a place ends.",
        )
        self.assertIn(
            "The last one of these is never taken: if no more are left,", rule(then, replace(now, spare=1))
        )
        self.assertIn(
            "If none of these is left, the protected ones have to go.", rule(then, replace(now, spare=0))
        )

    def test_without_protection_nobody_is_left_to_go(self) -> None:
        """Then the chain finds no place, and refuses the newcomer."""
        then, now = pair({"pays": [1], "entered": [1], "spare": 10, "protection": 0})
        self.assertIsNone(chosen(100_001, [1], [1], set(), 0, 10))
        self.assertIn(
            "The last 10 of these are never taken: if no more are left, nobody can come.", rule(then, now)
        )
        self.assertIn(
            "is never taken: if no more are left, nobody can come.", rule(then, replace(now, spare=1))
        )
        self.assertIn("If none of these is left, nobody can come.", rule(then, replace(now, spare=0)))

    def test_it_came_in_between(self) -> None:
        then = {
            "pays": [0, 2, 8, 9, 7],
            "entered": [1] * 5,
            "holders": tuple(account(one) for one in (1, 2, 3, 4, 5)),
        }
        now = {"pays": [0, 2, 8, 9, 7], "entered": [1, 1, 1, 99_000, 1]}
        self.assertEqual(
            self.told(now, then)[-1],
            "In the 24 hours before, 1 place got somebody new. Who lost it had stood at position 5 of the line then.",
        )


class ClaimTests(unittest.TestCase):
    """What is said, held against the chain's rule: each claim is played through, in many small subnets made by chance."""

    @staticmethod
    def fate(one: Line, uid: int) -> tuple[int | None, int | None]:
        """If one after the other comes in the next block: how many of those there now go before it, and with which newcomer
        it goes itself."""
        now, pays, entered = one.block + 1, list(one.pays), list(one.entered)
        before = 0
        for came in range(1, 3 * one.places + 30):
            if len(pays) < one.places:
                pays.append(0)
                entered.append(now)
                continue
            gone = chosen(now, pays, entered, one.kept, one.protection, one.spare)
            if gone is None:
                return None, None
            if gone == uid and entered[uid] != now:
                return before, came
            before += entered[gone] != now
            pays[gone], entered[gone] = 0, now
        return None, None

    def position(self, words: str) -> int | None:
        if "first to go" in words:
            return 0
        found = re.search(r"([\d,]+) others? (?:has|have|would have) to go before it", words)
        return int(found[1]) if found else None

    def test_each_claim(self) -> None:
        draw, seen = random.Random(11), {}
        block = 100_000
        for _ in range(2500):
            count = draw.randint(1, 12)
            one = line(
                [draw.choice((0, 0, 1, 2, 7, 9)) for _ in range(count)],
                [block - draw.choice((0, 1, 3, 50, 60, 97, 98, 99, 100, 5000, 9000)) for _ in range(count)],
                {uid for uid in range(count) if draw.random() < 0.1},
                draw.choice((0, 1, 5, 50, 100, 100, 100)),
                draw.choice((0, 1, 2, 3, 10)),
                block,
            )
            one = replace(one, places=count + draw.choice((-1, 0, 0, 0, 1, 2)))
            uid = draw.randrange(count)
            said = told(one, one, one.holders[uid])
            before, came = self.fate(one, uid)
            with self.subTest(said=said, line=one, uid=uid):
                if uid in one.kept:
                    self.assertIsNone(came)
                    continue
                if said[0].startswith("It is protected up to block "):
                    kind = "protected"
                    last = one.last_protected(uid)
                    self.assertIn(f"It is protected up to block {last:,}, ", said[0])
                    self.assertTrue(one.at(last - 1).protected(uid))
                    self.assertFalse(one.at(last).protected(uid))
                    at_once = re.match(r"But if ([\d,]+) came at once", said[1])
                    self.assertEqual(int(at_once[1]) if at_once else None, came)
                    later = said[2] if at_once else said[1]
                    self.assertEqual(self.position(later), self.fate(one.at(last), uid)[0])
                elif "it keeps its place, however many come at once" in said[0]:
                    kind = "kept"
                    self.assertIsNone(came)
                    first = re.search(r"([\d,]+) others? (?:has|have) to go first", said[0])
                    if first:
                        self.assertEqual(int(first[1]), len(one.standing))  # then come the protected ones
                    ends = [at for at in range(block + 1, block + 100) if self.fate(one.at(at), uid)[1]]
                    if ends:
                        kind = "kept for some time"
                        self.assertIn(f"That can also end with block {ends[0] + 1:,}, ", said[1])
                        self.assertEqual(self.position(said[1]), self.fate(one.at(ends[0]), uid)[0])
                        self.assertEqual(ends, list(range(ends[0], block + 100)))
                    else:
                        self.assertTrue(said[1].startswith("In the "), said[1])
                else:
                    kind = "in the line"
                    self.assertEqual(self.position(said[0]), before)
                    self.assertEqual(came, before + 1 + one.free)
                    if "gets UID" in said[0]:
                        self.assertIn(f"gets UID {one.order[0]}.", said[0])
                self.assertEqual("free" in " ".join(said), bool(one.free))
                seen[kind, bool(one.free)] = seen.get((kind, bool(one.free)), 0) + 1
        self.assertEqual(len(seen), 8, seen)
        self.assertGreater(min(seen.values()), 10, seen)


class DrawnTests(unittest.TestCase):
    def test_both_lines(self) -> None:
        then = {"pays": [0, 2, 1, 3, 9], "entered": [1] * 5}
        now = {"pays": [0, 0, 1, 3, 9], "entered": [99_990, 99_850, 1, 1, 1]}
        found = drawn(*pair(now, then), account(103))
        self.assertEqual(
            found,
            {
                "then": {
                    "block": 92_800,
                    "time": 0,
                    "length": 5,
                    "without_pay": 1,
                    "position": 4,
                    "protected": False,
                    "lost_since": [1, 3],
                },
                "now": {
                    "block": 100_000,
                    "time": 0,
                    "length": 4,
                    "without_pay": 1,
                    "position": 3,
                    "protected": False,
                    "first_to_go": 1,
                    "free_places": 0,
                },
            },
        )

    def test_nobody_is_the_first_where_nobody_has_to_go(self) -> None:
        now = {"pays": [0, 2, 1, 3, 9], "entered": [1] * 5}
        for more, first, free in (({}, 0, 0), ({"places": 7}, None, 2), ({"door": False}, None, 0)):
            found = drawn(*pair(now | more), account(103))["now"]
            self.assertEqual((found["first_to_go"], found["free_places"]), (first, free))

    def test_one_that_had_no_place_at_all(self) -> None:
        found = drawn(*pair({"pays": [0, 2, 1, 3, 9], "entered": [1] * 5}), account(50))
        self.assertEqual([found[when]["position"] for when in ("then", "now")], [None, None])


class MovedTests(unittest.TestCase):
    def test_only_a_place_that_has_another_hotkey_and_was_not_taken(self) -> None:
        then = {"pays": [0, 2, 1, 3, 9], "entered": [1] * 5}
        names = [account(100 + uid) for uid in range(5)]
        another = [*names[:3], account(50), names[4]]
        for now, number in (
            (then, None),  # it is still there
            (then | {"holders": another}, 3),
            (then | {"holders": another, "entered": [1, 1, 1, 99_000, 1]}, None),  # taken
            ({"pays": [0, 2, 1, 3], "entered": [1] * 4, "holders": another[:4]}, None),  # numbered anew
        ):
            self.assertEqual(moved(*pair(now, then), account(103)), number)
        self.assertIsNone(moved(*pair(then), account(50)))

    def test_numbers_that_were_given_anew_say_nothing_about_where_it_stood(self) -> None:
        then = {"pays": [0, 2, 1, 3, 9], "entered": [1] * 5}
        now = {
            "pays": [0, 2, 1, 3],
            "entered": [1] * 4,
            "holders": [*(account(100 + n) for n in range(3)), account(50)],
        }
        self.assertIsNone(drawn(*pair(now, then), account(50))["then"]["position"])


if __name__ == "__main__":
    unittest.main()
