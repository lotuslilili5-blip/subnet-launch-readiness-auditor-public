"""Who decides what the miners are paid. The numbers were worked out by hand from the chain's rule."""

import contextlib
import io
import json
import unittest
from dataclasses import replace
from unittest import mock

from auditor import __main__ as program
from auditor import scores
from auditor.chain import ChainError, storage_key
from tests.fake_votes import HEAD, PAID_AT, SCORED, Together, Votes, account, held, key, many, u16

OWNER, OTHER, THIRD, MINER, MINE = 1, 2, 3, 4, 5
#           neuron: 0      1      2      3      4     5      6
ACCOUNTS = [OWNER, OTHER, THIRD, MINER, MINE, OWNER, MINER]


def subnet(**more):
    given = dict(
        accounts=ACCOUNTS,
        powers={0: 0.6, 1: 0.3, 2: 0.1},
        scores={0: {3: 65535, 4: 65535}, 1: {4: 65535}, 2: {4: 65535}},
        # neuron 3: only 60 % of the power gives it anything, half of its scores; neuron 4: all give at least half
        booked={3: 0.375, 4: 0.625},
    )  # fmt: skip
    # 3 gets min(0.5, 0.5) x 0.6 = 0.30; the median of 4 is 0.5, as those above it hold less than half: 0.5 x 1 = 0.5
    return Votes(**given | more)


def read(chain):
    return scores.read(chain, 7)


class RuleTests(unittest.TestCase):
    def paid(self, *voters, kappa=32767 / 65535):
        return {uid: round(share, 4) for uid, share in scores.paid(voters, kappa).items()}

    def test_a_score_counts_as_far_as_half_of_the_power_gives_it(self):
        self.assertEqual(
            self.paid((0.6, {3: 0.5, 4: 0.5}), (0.3, {4: 1.0}), (0.1, {4: 1.0})), {3: 0.375, 4: 0.625}
        )

    def test_less_than_half_of_the_power_cannot_pay_a_miner_alone(self):
        self.assertEqual(self.paid((0.49, {9: 1.0}), (0.51, {1: 1.0})), {1: 1.0})

    def test_exactly_half_is_enough(self):
        self.assertEqual(self.paid((0.5, {9: 1.0}), (0.5, {1: 1.0})), {1: 0.5, 9: 0.5})

    def test_what_half_of_the_power_gives_counts_in_full(self):
        """Half to the point is enough; the real share is a trace smaller, so only this case tells the two apart."""
        self.assertEqual(scores.agreed([(1.0, {1: 0.2}), (1.0, {1: 0.6})], 0.5), {1: 0.6})

    def test_three_of_equal_power_need_two(self):
        self.assertEqual(self.paid((1, {1: 1.0}), (1, {1: 0.6, 2: 0.4}), (1, {2: 1.0})), {1: 0.6, 2: 0.4})

    def test_power_without_scores_counts_as_no_score(self):
        self.assertEqual(self.paid((0.6, {}), (0.4, {1: 1.0})), {})

    def test_nobody(self):
        self.assertEqual(self.paid(), {})


class ReadTests(unittest.TestCase):
    def test_the_last_payout_is_worked_out_and_is_what_the_chain_wrote(self):
        found = read(subnet())
        self.assertEqual((found.block, found.latest, found.name), (PAID_AT, HEAD, "Seven"))
        (one,) = found.rounds
        self.assertEqual({uid: round(share, 4) for uid, share in one.paid.items()}, {3: 0.375, 4: 0.625})
        self.assertLess(one.apart, 0.0001)

    def test_a_difference_from_the_chain_is_told(self):
        found = read(subnet(booked={3: 1.0}))
        self.assertAlmostEqual(found.rounds[0].apart, 0.625, 3)
        self.assertIn("does not agree with what the chain wrote down", scores.to_markdown(found))

    def test_who_decides_and_what_the_others_would_pay(self):
        one = read(subnet()).rounds[0]
        self.assertEqual(
            [(a.mine, round(a.share, 2)) for a in one.accounts], [(True, 0.6), (False, 0.3), (False, 0.1)]
        )
        self.assertTrue(one.decider.mine)
        self.assertEqual(one.needed, 1)
        self.assertAlmostEqual(one.otherwise, 0.375, 3)  # the two others pay neuron 4 alone
        self.assertEqual(round(one.next.share, 2), 0.75)  # and of them the first decides

    def test_two_hotkeys_of_one_account_are_one(self):
        one = read(subnet(accounts=[OWNER, OTHER, OTHER, MINER, MINE, OWNER, MINER],
                          powers={0: 0.45, 1: 0.3, 2: 0.25})).rounds[0]  # fmt: skip
        self.assertEqual(round(one.decider.share, 2), 0.55)
        self.assertFalse(one.decider.mine)
        self.assertEqual(one.decider.uids, (1, 2))

    def test_nobody_decides_alone(self):
        one = read(subnet(powers={0: 0.4, 1: 0.35, 2: 0.25})).rounds[0]
        self.assertIsNone(one.decider)
        self.assertEqual(one.needed, 2)
        self.assertIsNone(one.otherwise)

    def test_what_does_not_count(self):
        chain = subnet(
            powers={0: 0.5, 1: 0.3, 2: 0.2},
            permits=[1, 2],  # the owner's neuron counts without one
            scored={2: PAID_AT - 5001},  # longer ago than the cutoff of 13.889 payouts
            registered={3: SCORED + 1},  # neuron 3 is newer than the scores
            scores={0: {0: 65535, 3: 65535}, 1: {1: 65535, 4: 65535}, 2: {4: 65535}},
            booked={0: 1.0},
        )
        one = read(chain).rounds[0]
        self.assertEqual([v.uid for v in one.voters], [0, 1])
        self.assertEqual(one.voters[0].scores, {0: 1.0})  # only the owner's neuron can score itself
        self.assertEqual(one.voters[1].scores, {4: 1.0})
        self.assertEqual(one.paid, {0: 1.0})

    def test_a_validator_without_a_permit_does_not_count(self):
        one = read(subnet(powers={0: 0.5, 1: 0.3, 2: 0.2}, permits=[1])).rounds[0]
        self.assertEqual([v.uid for v in one.voters], [0, 1])

    def test_a_neuron_as_new_as_the_scores_gets_none(self):
        """The chain takes them for the scores of whoever had the place before."""
        one = read(subnet(registered={3: SCORED, 4: SCORED - 1})).rounds[0]
        self.assertEqual(one.voters[0].scores, {4: 1.0})

    def test_an_owner_without_a_neuron(self):
        chain = subnet(accounts=[THIRD, OTHER, THIRD, MINER, MINE, THIRD, MINER])
        chain.stored[storage_key("SubnetOwnerHotkey", 7)] = account(99)
        found = read(chain)
        self.assertEqual(found.rounds[0].silent, 0.0)
        self.assertIn(
            "The subnet's owner gives no score that counts, and has no validator with scoring power.",
            scores.to_markdown(found),
        )

    def test_scores_for_neurons_of_the_same_account(self):
        one = read(subnet(accounts=[OWNER, OTHER, THIRD, OTHER, MINE, OWNER, MINER],
                          scores={0: {5: 65535}, 1: {3: 30000, 4: 10000}, 2: {4: 65535}})).rounds[0]  # fmt: skip
        self.assertEqual([round(v.own, 2) for v in one.voters], [1.0, 0.75, 0.0])

    def test_what_is_lent(self):
        chain = subnet(lent={0: {50: 1_000_000, 51: 2_000_000}})
        found = read(chain)
        first = found.rounds[0].accounts[0]
        self.assertAlmostEqual(first.lent, 0.9, 2)  # 540,000 of 600,000
        self.assertEqual(first.lenders, 2)
        self.assertAlmostEqual(found.power, 1_000_000, -2)

    def test_what_a_validator_lends_itself_is_not_lent_by_others(self):
        chain = subnet(lent={0: {50: 1_000_000, 51: 2_000_000}})
        chain.stored[key("Owner", held(account(50)))] = account(OWNER)
        first = read(chain).rounds[0].accounts[0]
        self.assertEqual((round(first.lent, 2), first.lenders), (0.6, 1))

    def test_what_a_validator_gives_away_is_not_its_power(self):
        chain = subnet()
        chain.stored[key("ChildKeys", held(account(101)), u16(7))] = many("Q32s", [(2**63, account(60))])
        self.assertAlmostEqual(read(chain).power, 850_000, -2)  # half of its 300,000 count elsewhere

    def test_what_a_newcomer_needs(self):
        found = read(subnet())
        self.assertAlmostEqual(found.newcomer, 999_970, -2)
        self.assertAlmostEqual(found.price, 15_007, -1)  # a third of the pool's alpha: half as much TAO again
        self.assertAlmostEqual(found.on_root, 5_555_386, -4)
        small = read(subnet(powers={0: 0.6}, scores={0: {3: 1}}))
        self.assertIsNotNone(small.price)

    def test_one_validator_by_the_owners_choice(self):
        one = read(subnet(single=True, booked={3: 0.5, 4: 0.5})).rounds[0]
        self.assertTrue(one.single)
        self.assertEqual({uid: round(share, 4) for uid, share in one.paid.items()}, {3: 0.5, 4: 0.5})
        self.assertTrue(one.decider.mine)
        self.assertLess(one.apart, 0.001)

    def test_two_mechanisms(self):
        chain = subnet(second={0: {6: 65535}, 1: {6: 65535}}, parts=[49151, 16384])
        found = read(chain)
        self.assertEqual([round(one.part, 2) for one in found.rounds], [0.75, 0.25])
        self.assertEqual(found.rounds[1].paid, {6: 1.0})
        self.assertIsNone(found.rounds[1].apart)  # nothing is written there

    def test_a_mechanism_that_is_not_paid(self):
        text = scores.to_markdown(read(subnet(second={}, parts=[65535, 0])))
        self.assertIn("Mechanism 1 gets none of the miners' pay.", text)
        self.assertNotIn("## Mechanism 1", text)

    def test_a_node_that_forgot_the_payout(self):
        found = read(subnet(keeps=100))
        self.assertEqual((found.block, found.latest), (HEAD, HEAD))
        self.assertIsNone(found.rounds[0].apart)
        self.assertIn("not compared", scores.to_markdown(found))

    def test_nobody_has_scored(self):
        found = read(subnet(scores={}, booked={}))
        self.assertEqual(found.rounds[0].paid, {})
        self.assertIn("No score counts", scores.to_markdown(found))

    def test_the_owner_does_not_score_yet(self):
        # its neuron has power, but its last scores are from before the cutoff
        late = {0: PAID_AT - 5001}
        found = read(subnet(powers={0: 0.6, 1: 0.3, 2: 0.1}, scored=late))
        self.assertAlmostEqual(found.rounds[0].silent, 0.6, 3)
        self.assertIn(
            "The subnet's owner gives no score that counts. With its validator scoring too, it would have 60 % of the "
            "power and decide alone.",
            scores.to_markdown(found),
        )
        weak = read(subnet(powers={0: 0.2, 1: 0.6, 2: 0.2}, scored=late))
        self.assertIn(
            "would have 20 % of the power, which is not enough to decide alone", scores.to_markdown(weak)
        )

    def test_the_owner_scores(self):
        found = read(subnet())
        self.assertIsNone(found.rounds[0].silent)
        self.assertNotIn("gives no score that counts.", scores.to_markdown(found))

    def test_a_validator_of_the_owner_without_any_row_is_silent_too(self):
        found = read(
            subnet(scores={1: {4: 65535}, 2: {4: 65535}}, booked={4: 1.0}, powers={0: 0.2, 1: 0.5, 2: 0.3})
        )
        self.assertAlmostEqual(
            found.rounds[0].silent, 0.2, 3
        )  # it counts, as somebody who gives nobody anything

    def test_the_days_before(self):
        now, then = subnet(), subnet(powers={0: 0.05, 1: 0.8, 2: 0.15})

        def ask(method, params):
            if method == "chain_getBlockHash":
                return now(method, params)
            block = int(params[-1], 16) if params else HEAD
            return (then if block < HEAD - 2.5 * scores.DAY else now)(method, params)

        found = scores.with_days(ask, scores.read(ask, 7), 4)
        self.assertEqual(
            [one.decider for one in found.days], [scores.address(account(who)) for who in (1, 1, 2, 2)]
        )
        self.assertEqual([round(one.otherwise, 3) for one in found.days], [0.375, 0.375, 0.0, 0.0])
        self.assertEqual(
            [one.block for one in found.days], [HEAD - n * scores.DAY - 210 for n in (1, 2, 3, 4)]
        )
        text = scores.to_markdown(found)
        self.assertIn("## The 4 days before", text)
        self.assertIn("The same account decided alone on 2 of 4 days.", text)
        self.assertIn("The others would have paid at least 10 % differently on 2 of them. A difference on "
                      "single days often only means that not all had renewed their scores yet.", text)  # fmt: skip
        self.assertNotIn("single days", scores.to_markdown(scores.with_days(now, scores.read(now, 7), 2)))

    def test_days_on_which_nobody_decided_alone(self):
        chain = subnet(powers={0: 0.4, 1: 0.35, 2: 0.25})
        text = scores.to_markdown(scores.with_days(chain, read(chain), 3))
        self.assertIn("No account decided alone on 3 of 3 days.", text)

    def test_the_days_of_another_subnet_with_the_same_number(self):
        chain = subnet(born=HEAD - 2 * scores.DAY - 500)
        self.assertEqual(len(scores.with_days(chain, read(chain), 4).days), 2)

    def test_days_that_the_node_has_forgotten(self):
        chain = subnet(keeps=300)
        found = scores.with_days(chain, read(chain), 4)
        self.assertEqual(found.days, ())
        self.assertIn("The days before were not read", scores.to_markdown(found))

    def test_there_is_no_such_subnet(self):
        with self.assertRaisesRegex(ChainError, "there is no subnet 9"):
            scores.read(subnet(), 9)

    def test_an_answer_in_another_shape_is_an_error(self):
        chain = subnet()
        chain.stored = {k: (v[:-1] if len(v) > 40 else v) for k, v in chain.stored.items()}
        with self.assertRaisesRegex(ChainError, "no answer that can be read"):
            read(chain)


class EveryTests(unittest.TestCase):
    """All subnets at once: the node that keeps the past is slow with it, so it is asked as little as possible."""

    def chains(self, **more):
        return [
            Votes(ACCOUNTS, {0: 0.6, 1: 0.3}, {0: {3: 1}, 1: {4: 1}}, {3: 1.0}, netuid=one, **more)
            for one in (1, 2, 3)
        ]

    def states(self, chains):
        return [params for method, params in chains[0].asked if method == "state_queryStorageAt"]

    def test_the_newest_payouts_come_from_the_live_node(self):
        old, live = self.chains(), self.chains(keeps=255)
        found = scores.every(Together(*old), live=Together(*live))
        self.assertEqual([one.rounds[0].paid for one in found], [{3: 1.0}] * 3)
        with mock.patch.object(scores, "_FRESH", HEAD - PAID_AT):
            past = self.chains()
            self.assertEqual(scores.every(Together(*past), live=Together(*self.chains())), found)
        self.assertLess(len(self.states(old)), 4)  # which subnets there are, and when each paid last
        self.assertGreater(len(self.states(past)), 15)

    def test_what_the_live_node_cannot_tell_is_asked_from_the_other(self):
        for live in (Together(*self.chains(keeps=10)), mock.Mock(side_effect=ChainError("busy"))):
            found = scores.every(Together(*self.chains()), live=live)
            self.assertEqual([one.rounds[0].paid for one in found], [{3: 1.0}] * 3)
            self.assertEqual([one.block for one in found], [PAID_AT] * 3)

    def test_who_could_take_over_comes_from_the_live_node(self):
        found = [read(subnet(locked={101: 200_000}))]
        never, busy = mock.Mock(side_effect=AssertionError), mock.Mock(side_effect=ChainError("busy"))
        told = scores.with_seats(never, found, subnet(locked={101: 200_000}))
        self.assertEqual(told[0].seat.next[0].account, scores.address(account(OTHER)))
        self.assertEqual(scores.with_seats(subnet(locked={101: 200_000}), found, busy), told)
        with self.assertRaisesRegex(ChainError, "busy"):
            scores.with_seats(busy, found)

    def test_the_day_before_is_never_asked_from_the_live_node(self):
        live = mock.Mock(side_effect=AssertionError)
        scores.every(Together(*self.chains()), newest=HEAD - scores.DAY, live=live)
        live.assert_not_called()


class WordsTests(unittest.TestCase):
    def test_the_first_lines(self):
        text = scores.to_markdown(read(subnet(names={OTHER: "Two | <b>"})))
        self.assertIn("One account decides alone: the subnet's owner, with 60 % of the scoring power.", text)
        self.assertIn(
            "Without it, the other 2 accounts would pay 38 % of the miners' pay to other neurons.", text
        )
        self.assertIn("Two / (b)", text)
        self.assertIn("within the 1% tolerance for the recorded payout distribution", text)

    def test_how_the_pay_is_spread(self):
        text = scores.to_markdown(read(subnet()))
        self.assertIn(
            "The pay goes to 2 accounts that are not the owner's; the largest gets 62 %, with 1 neuron.", text
        )
        text = scores.to_markdown(read(subnet(scores={0: {3: 1}, 1: {3: 1}, 2: {3: 1}}, booked={3: 1.0})))
        self.assertIn("All of the pay goes to one account that is not the owner's, with 1 neuron.", text)
        text = scores.to_markdown(read(subnet(scores={0: {5: 1}, 1: {5: 1}, 2: {5: 1}}, booked={5: 1.0})))
        self.assertIn(
            "All of the miners' pay goes to neurons of the subnet's owner: the chain holds it back.", text
        )

    def test_somebody_else_decides(self):
        text = scores.to_markdown(read(subnet(powers={0: 0.1, 1: 0.8, 2: 0.1}, names={OTHER: "Two"})))
        self.assertIn("One account decides alone: Two, which is not the subnet's owner, with 80 %", text)

    def test_nobody_decides_alone(self):
        text = scores.to_markdown(read(subnet(powers={0: 0.4, 1: 0.35, 2: 0.25})))
        self.assertIn("No account decides alone: it takes 2 together", text)

    def test_what_follows_when_the_one_who_decides_falls_silent(self):
        def told(**more):
            return scores.to_markdown(read(subnet(**more)))

        self.assertIn("If the subnet's owner gives no new scores, its scores stop counting 16 hours from now. "
                      "Then 121212", told(names={OTHER: "121212"}))  # fmt: skip
        text = told(powers={0: 0.15, 1: 0.55, 2: 0.15, 3: 0.15}, names={OTHER: "Two"})
        self.assertIn("If Two gives no new scores, its scores stop counting 16 hours from now. "
                      "Then no account decides alone.", text)  # fmt: skip
        text = told(powers={0: 0.3, 1: 0.6, 2: 0.1}, names={OTHER: "Two"})
        self.assertIn("Then the subnet's owner decides alone, with 75 % of the power that is left.", text)
        text = told(powers={0: 1.0}, scores={0: {3: 1}}, booked={3: 1.0})
        self.assertIn("16 hours from now, and then nobody's do: the chain pays no miner.", text)
        self.assertNotIn("gives no new scores", told(powers={0: 0.4, 1: 0.35, 2: 0.25}))

    def test_they_may_have_run_out_since_the_payout(self):
        """The newest block is a while after the last payout: in between scores can have become too old."""
        found = read(subnet(powers={0: 0.15, 1: 0.55, 2: 0.15, 3: 0.15}, names={OTHER: "Two"}))
        later = replace(found, latest=found.main.decider.until + 1)
        self.assertIn(
            "If Two has given no new scores since this payout, its scores have stopped counting. "
            "Then no account decides alone.",
            scores.to_markdown(later),
        )
        self.assertIn(
            "stop counting 1 minute from now", scores.to_markdown(replace(later, latest=later.latest - 1))
        )

    def test_one_validator_that_is_not_the_owner_s(self):
        text = scores.to_markdown(
            read(subnet(powers={0: 0.1, 1: 0.8, 2: 0.1}, names={OTHER: "Two"}, single=True))
        )
        self.assertIn("the one with the most power: that of Two, which is not the subnet's owner.", text)

    def test_the_table(self):
        found = read(subnet(powers={0: 0.5, 1: 0.3, 2: 0.2}, names={OTHER: "Two", THIRD: "Three"},
                            scores={0: {5: 65535}, 1: {4: 65535}}))  # fmt: skip
        text = scores.to_markdown(found)
        self.assertRegex(text, r"\(the owner\) \| 50 % \| nothing \| .* before \| 100 %, held back \| ")
        self.assertRegex(text, r"\| Two \| 30 % \| nothing \| .* before \| 0 % \| ")
        self.assertRegex(
            text, r"\| Three \| 20 % \| nothing \| .* before \| - \| gives no score that counts \|"
        )
        with mock.patch.object(scores, "_SHOWN", 1):
            self.assertIn("| 2 more | 50 % together | | | | |", scores.to_markdown(found))
        self.assertIn("one person can have several, and one account can stand for many people", text)

    def test_the_time_of_the_locks_is_the_one_of_their_block(self):
        """They are read at the newest block, the payout is from before."""
        (found,) = scores.with_seats(subnet(), [read(subnet())])
        with mock.patch.object(scores.owner, "told", return_value="") as told:
            scores.the_seat(found)
        told.assert_called_once_with(found.seat, found.moment + (HEAD - PAID_AT) * 12)

    def test_the_words_around_a_payout(self):
        two = scores.to_markdown(read(subnet(second={0: {6: 65535}, 1: {6: 65535}}, parts=[49151, 16384])))
        self.assertIn("## Mechanism 0, 75 % of the miners' pay", two)
        self.assertIn("## Mechanism 1, 25 % of the miners' pay", two)
        self.assertIn("not compared with the chain, as the chain wrote down no pay.", two)
        self.assertNotIn("## Mechanism", scores.to_markdown(read(subnet())))  # the only one needs no number
        forgotten = scores.to_markdown(read(subnet(keeps=100)))
        self.assertIn("not compared with the chain, as the node has forgotten the last payout.", forgotten)
        nothing = scores.to_markdown(read(subnet(scores={}, booked={})))
        self.assertIn("**No score counts yet, so the chain pays no miner.**", nothing)
        self.assertNotIn("not started yet", nothing)

    def test_a_subnet_that_is_not_started(self) -> None:
        found = read(Votes([1, 2, 3], {0: 0.2, 1: 0.8}, {1: {2: 1}}, started=False))
        for said in (scores.to_markdown(found), scores.told(found)["decides"]):
            self.assertIn("The subnet is not started yet: until its owner does that, nobody is paid.", said)
            self.assertIn("with 80 % of the scoring power", said)

    def test_the_words_about_a_newcomer(self):
        text = scores.to_markdown(read(subnet()))
        self.assertIn("## What somebody new would need", text)
        self.assertRegex(text, r"that would cost about 15,\d{3} TAO, as it is now\.")
        self.assertRegex(text, r"On root, 5,555,\d{3} TAO weigh as much\.")

    def test_the_words_about_the_pay(self):
        text = scores.to_markdown(read(subnet(accounts=[OWNER, OTHER, THIRD, OWNER, MINER, MINER, MINER],
                                              powers={0: 1.0}, scores={0: {3: 1, 4: 1}},
                                              booked={3: 0.5, 4: 0.5})))  # fmt: skip
        self.assertIn("50 % of the miners' pay goes to neurons of the subnet's owner: the chain holds it back. "
                      "The rest, 50 % of the pay, goes to one account that is not the owner's, with 1 neuron.",
                      text)  # fmt: skip

    def test_no_word_about_why(self):
        for more in ({}, {"single": True}, {"powers": {0: 0.1, 1: 0.8, 2: 0.1}}):
            text = scores.to_markdown(read(subnet(**more))).lower()
            for word in ("malicious", "suspicious", "cheat", "fraud", "attack", "collu"):
                self.assertNotIn(word, text)

    def test_who_could_take_the_subnet_over(self):
        chain = subnet(locked={101: 200_000}, names={OTHER: "Two"})  # the hotkey of neuron 1, which is Two's
        before = read(chain)
        self.assertNotIn("take over", scores.to_markdown(before))  # nobody asked
        self.assertEqual(scores.told(before)["seat"], "")
        (found,) = scores.with_seats(chain, [before])
        text = scores.to_markdown(found)
        self.assertIn("## Who could take over the subnet\n\nTwo becomes the owner around ", text)
        self.assertEqual(scores.told(found)["seat"], scores.the_seat(found))
        told = json.loads(scores.to_json(found))["takeover"]
        self.assertEqual((told["block"], told["needed"]), (found.latest, 180_000))
        self.assertEqual(told["next_owner"]["account"], told["claims"][0]["account"])

    def test_the_address_of_an_account(self):
        # the well-known key of the development account Alice
        alice = bytes.fromhex("d43593c715fdd31c61141abd04a99fd6822c8558854ccde39a5684e7a56da27d")
        self.assertEqual(scores.address(alice), "5GrwvaEF5zXb26Fz9rcQpDWS57CtERHpNehXCPcNoHGKutQY")

    def test_json(self):
        told = json.loads(scores.to_json(read(subnet())))
        self.assertEqual(told["schema"], "slra-validators/1")
        self.assertEqual(told["rounds"][0]["needed"], 1)
        self.assertEqual(told["rounds"][0]["decider"], scores.address(account(OWNER)))
        self.assertAlmostEqual(told["rounds"][0]["otherwise"], 0.375, 3)

    def test_the_names_in_json_stay(self):
        """Other programs read them."""
        chain = subnet()
        told = scores.as_data(scores.with_days(chain, read(chain), 1))
        self.assertEqual(sorted(told), sorted(
            "schema network netuid name block latest_block time owner sealed power to_decide_alone takeover rounds days"
            .split()))  # fmt: skip
        self.assertEqual({name: round(much, -1) for name, much in told["to_decide_alone"].items()},
                         {"alpha": 999_970, "tao_from_the_pool": 15_010, "tao_on_root": 5_555_390})  # fmt: skip
        self.assertEqual(sorted(told["rounds"][0]), sorted(
            "mechanism part one_validator_by_choice decides needed decider owner_silent_with next otherwise "
            "differs_from_chain accounts paid to_the_owner".split()))  # fmt: skip
        self.assertAlmostEqual(told["rounds"][0]["otherwise"], 0.375, 3)
        self.assertEqual(sorted(told["rounds"][0]["paid"][0]), ["account", "neurons", "part"])
        self.assertEqual(sorted(told["days"][0]), ["block", "decider", "otherwise"])
        self.assertAlmostEqual(told["days"][0]["otherwise"], 0.375, 3)
        self.assertEqual(sorted(told["rounds"][0]["accounts"][0]), sorted(
            "account count_until counted last_scores lenders lent name neurons owner power to_own_neurons".split()))  # fmt: skip
        self.assertIsNone(scores.as_data(read(subnet(single=True)))["to_decide_alone"])


class CommandTests(unittest.TestCase):
    def run_it(self, *arguments, chain=None):
        out, err = io.StringIO(), io.StringIO()
        asked = []

        def node(network):
            asked.append(network)
            return chain or subnet()

        with (
            mock.patch("auditor.scores.node", node),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
        ):
            code = program.main(["validators", *arguments])
        return code, out.getvalue(), err.getvalue(), asked

    def test_it_asks_the_node_that_keeps_the_past(self):
        code, out, _, asked = self.run_it("7")
        self.assertEqual((code, asked), (0, [scores.HISTORY]))
        self.assertIn("## The 7 days before", out)
        self.assertIn("## Who could take over the subnet", out)
        self.assertNotIn("days before", self.run_it("7", "--days", "0")[1])
        self.assertTrue(out.startswith("# Subnet 7, Seven"))
        self.assertEqual(self.run_it("7", "--network", "test")[3], ["test"])

    def test_no_such_subnet(self):
        code, _, err, _ = self.run_it("9")
        self.assertEqual(code, 3)
        self.assertIn("there is no subnet 9", err)


if __name__ == "__main__":
    unittest.main()
