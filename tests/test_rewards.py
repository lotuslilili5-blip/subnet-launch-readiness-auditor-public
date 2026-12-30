"""Who gets a subnet's rewards: what its owner set for all of them, and what of the miners' part no miner gets."""

import struct
import unittest

from auditor.chain import STANDARD, ChainError, Split, split, withheld
from auditor.update import rewards
from auditor.update.rewards import Shares, held_back, shared
from tests.fake_chain import five as stored


class RewardsTests(unittest.TestCase):
    def test_what_the_chain_keeps(self):
        # subnet 22 at block 9,815,611 of the main network, as the node sent it
        data = "1457a835cd3b4ed1f100000000000000000000000000000000a757ca32c4b12e0e0100000000000000"
        self.assertEqual(split(bytes.fromhex(self.real(data))), Split(0.9446, 0.0, 0.0, 0.0554, 0.0))
        self.assertEqual(split(stored(0, 0, 0.18, 0.41, 0.41)), STANDARD)
        self.assertEqual(split(stored(0, 0.21, 0.33, 0.28, 0.1)).others, 0.08)  # credits with other subnets
        self.assertIsNone(split(None))

    def real(self, data):
        """The five numbers have to make one, or the sample above is a typing mistake."""
        parts = struct.unpack("<5Q", bytes.fromhex(data)[1:])
        self.assertAlmostEqual(sum(parts) / (2**64 - 1), 1, places=9)
        return data

    def test_another_shape_is_an_error_and_not_a_zero(self):
        for data in (b"", b"\0", stored(0, 0, 0.18, 0.41, 0.41) + b"\0", b"\x18" + bytes(48), bytes([20]) + bytes(39),
                     stored(1, 1, 0, 0, 0)):  # fmt: skip
            with self.assertRaisesRegex(ChainError, "SubnetEmissionWeights has another shape"):
                split(data)
        with self.assertRaisesRegex(ChainError, "MinerBurned has another shape"):
            withheld(bytes(8))

    def test_held_back_is_what_it_was_where_nothing_is_burned_by_the_split(self):
        """The note of the chain is a part of the miners' part, and so it stays, whatever that part is."""
        for noted in (0.0, 0.2176, 1.0, None):
            for one in (None, STANDARD, Split(0.0, 0.0, 0.3, 0.5, 0.2), Split(0.0, 0.0, 0.0, 0.07, 0.93)):
                self.assertEqual(held_back(noted, one), noted)

    def test_what_the_split_burns_is_held_back_too(self):
        self.assertEqual(held_back(0.0, Split(0.9446, 0.0, 0.0, 0.0554, 0.0)), 1.0)  # subnet 22
        self.assertEqual(held_back(0.3002, Split(0.9446, 0.0, 0.0, 0.0554, 0.0)), 1.0)
        self.assertEqual(held_back(0.0, Split(0.6961, 0.0, 0.0, 0.0539, 0.25)), 0.7358)  # subnet 3
        self.assertEqual(held_back(0.0, Split(0.0, 0.21, 0.33, 0.28, 0.1)), 0.6774)  # subnet 76
        self.assertEqual(held_back(1.0, Split(0.07, 0.0, 0.18, 0.41, 0.33)), 1.0)  # subnet 136
        self.assertEqual(held_back(0.0304, Split(0.45, 0.0, 0.18, 0.12, 0.25)), 0.6537)  # subnet 118
        self.assertEqual(held_back(None, Split(0.5, 0.0, 0.0, 0.0, 0.5)), 0.5)  # nothing was paid out yet
        self.assertEqual(held_back(0.0, Split(0.0, 0.0, 0.5, 0.5, 0.0)), 0.0)  # nothing to hold back

    def test_who_gets_what_of_all(self):
        twenty_two = Shares(miners=0.0, validators=0.0554, owner=0.0, burned=0.9446, recycled=0.0, others=0.0)
        self.assertEqual(shared(Split(0.9446, 0.0, 0.0, 0.0554, 0.0), 0.0), twenty_two)
        self.assertEqual(shared(STANDARD, 0.5), Shares(0.205, 0.41, 0.18, 0.205, 0.0, 0.0))
        self.assertEqual(shared(STANDARD, 0.5, recycles=True), Shares(0.205, 0.41, 0.18, 0.0, 0.205, 0.0))
        self.assertEqual(
            shared(Split(0.0, 0.21, 0.33, 0.28, 0.1), 0.0), Shares(0.1, 0.28, 0.33, 0.0, 0.21, 0.08)
        )

    def test_where_no_miner_earns_the_validators_get_the_miners_part(self):
        """The chain then notes that nothing was held back, and still no miner gets anything."""
        self.assertEqual(shared(STANDARD, 0.0, earning=False), Shares(0.0, 0.82, 0.18, 0.0, 0.0, 0.0))

    def test_one_of_two_mechanisms_pays_no_miner(self):
        """Its part of the miners' part goes to the validators, and the chain's note is of what the other one paid."""
        self.assertEqual(shared(STANDARD, 0.4, earning=0.5), Shares(0.123, 0.615, 0.18, 0.082, 0.0, 0.0))

    def test_of_which_rewards_a_part_is_held_back(self):
        """An owner who burns what was the validators' part takes nothing from the miners."""
        self.assertEqual(rewards.whose(STANDARD), "of the miners' rewards")
        self.assertEqual(rewards.whose(Split(0.0, 0.0, 0.0, 0.5, 0.5)), "of the miners' rewards")
        self.assertEqual(rewards.whose(shared(Split(0.45, 0.0, 0.18, 0.12, 0.25))),
                         "of the rewards that neither validators nor owner get")  # fmt: skip

    def test_endpoint_precision_does_not_move_alert_boundaries(self):
        for value, shown in [(0, "0 %"), (0.0002, "0.02 %"), (0.001, "0.1 %"), (0.005, "0.5 %"),
                             (0.995, "99.5 %"), (0.9998, "99.98 %"), (1, "100 %")]:
            self.assertEqual(rewards.part(value), shown)
        self.assertTrue(rewards.alike(shared(STANDARD), shared(STANDARD, noted=0.001)))

    def test_in_words(self):
        some = shared(Split(0.0, 0.21, 0.33, 0.28, 0.1), 0.0)
        self.assertEqual(
            rewards.words(some),
            "miners 10 %, validators 28 %, owner 33 %, recycled 21 %, credits with other subnets 8 %",
        )
        self.assertEqual(rewards.words(shared(Split(0.9446, 0.0, 0.0, 0.0554, 0.0), 0.0)),
                         "miners 0 %, validators 6 %, burned 94 %")  # fmt: skip
        self.assertEqual(rewards.words(None), "none are paid now")
        self.assertEqual(rewards.difference(shared(STANDARD), shared(Split(0.9446, 0.0, 0.0, 0.0554, 0.0))),
                         "miners from 41 % to 0 %, validators from 41 % to 6 %, owner from 18 % to 0 %, burned from 0 % to "
                         "94 %")  # fmt: skip
        self.assertEqual(rewards.difference(shared(STANDARD), shared(Split(0.0, 0.0, 0.18, 0.4107, 0.4093))), "by less "
                         "than one percent")  # fmt: skip


if __name__ == "__main__":
    unittest.main()
