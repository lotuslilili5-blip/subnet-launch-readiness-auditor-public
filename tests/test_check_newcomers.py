"""tools/check_newcomers.py: who took which place when, and who is paid, against the node's own list."""

import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from auditor.chain import storage_key
from auditor.newcomers import Reading
from auditor.why import EVENTS, record  # noqa: E402
from tests.fake_chain import five
from tests.fake_votes import account, payout, u16
from tests.test_check_rules import compact
from tests.test_newcomers import DAY, HEAD, LAST, OWNER, RAO, STEPS, Node

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("check_newcomers", ROOT / "tools" / "check_newcomers.py")
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)


class Listed(Node):
    """It also puts the list together itself; ``wrong`` changes a value there: (place in the list, neuron) -> value.

    ``got``: what each place was paid by the record of the last payout, ``ago`` blocks before the head. ``before``: the
    split of the subnet until ten blocks before that payout."""

    def __init__(self, wrong=None, tail=b"", got=None, ago=30, before=None, **more) -> None:
        super().__init__({7: STEPS}, **more)
        self.wrong, self.tail, self.ago = wrong or {}, tail, ago
        self.before, self.asked = before, []
        self.got = got or [pay for _, _, pay, _ in STEPS[-1][1]]

    def stored(self, block):
        told = super().stored(block)
        told[storage_key("BlocksSinceLastStep", 7)] = self.ago.to_bytes(8, "little")
        self.asked.append(block)
        if block < HEAD - self.ago:
            told[storage_key("LastMechansimStepBlock", 7)] = (HEAD - self.ago - 360).to_bytes(8, "little")
        if self.before and block < HEAD - self.ago - 10:
            told[storage_key("SubnetEmissionWeights", 7)] = self.before
        if block == HEAD - self.ago:
            told[EVENTS] = b"\x07\0\x18 is no such list" + payout(7, self.got) + b"more"
        return told

    def __call__(self, method, params):
        if method != "state_call":
            return super().__call__(method, params)
        name, given, at = params
        assert (name, at) == (tool.API, hex(HEAD)), params
        data = bytes.fromhex(given[2:])
        assert data == u16(7) + b"\0" + compact(len(tool.ASKED)) + b"".join(map(u16, tool.ASKED)), data
        here = STEPS[-1][1]
        whose = [account(OWNER if hot >= 90 else hot // 10) for _, hot, _, _ in here]
        lists = {
            tool.ACCOUNTS: whose,
            tool.PERMITS: [permit for *_, permit in here],
            tool.PAY: [pay for _, _, pay, _ in here],
            tool.SHARES: [pay and 65535 for _, _, pay, _ in here],
            tool.EARNED: [0 for _ in here],
            tool.ENTERED: [entered for entered, *_ in here],
        }
        for (place, uid), value in self.wrong.items():
            lists[place][uid] = value
        told = b"\1" + compact(7)
        for place in range(1, tool.LAST + 1):
            if place not in lists:
                told += b"\0"
                continue
            told += b"\1" + compact(len(lists[place]))
            for one in lists[place]:
                told += (
                    one
                    if isinstance(one, bytes)
                    else bytes([one]) if one in (True, False) and place == tool.PERMITS else compact(one)
                )
        return "0x" + (told + self.tail).hex()


class CheckTests(unittest.TestCase):
    def run_it(self, node, *arguments):
        told = io.StringIO()
        with mock.patch.object(tool, "node", lambda network: node), contextlib.redirect_stdout(told):
            code = tool.main(list(arguments))
        return code, told.getvalue()

    def test_every_place_is_the_same(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "report.json")
            code, told = self.run_it(Listed(), path)
            report = json.loads(Path(path).read_text(encoding="utf-8"))
        self.assertEqual((code, report["places"], report["same"], report["paid"]), (0, 6, 6, 2))
        self.assertEqual((report["payouts"], report["paid_by_the_record"], report["same_pay"]), (1, 2, 2))
        self.assertIn("In 1 payouts of the last minutes 2 of 2 miners got what the tool says, to 1 %", told)
        self.assertIn(f"Block {HEAD:,}: 6 of 6 places on 1 subnets are as the node itself lists them", told)

    def test_each_difference_is_found(self) -> None:
        for wrong in (
            {(tool.ENTERED, 1): 5},
            {(tool.ACCOUNTS, 3): account(77)},
            {(tool.PERMITS, 4): True},
            {(tool.PAY, 3): 3 * RAO},
            {(tool.SHARES, 3): 0},
        ):
            code, told = self.run_it(Listed(wrong), "--names")
            self.assertEqual(code, 1, wrong)
            self.assertIn("5 of 6 places", told)
            self.assertIn(f"subnet 7, place {next(iter(wrong))[1]}: ", told)

    def test_the_record_of_the_payout(self) -> None:
        half = dict(split=(0.41, 0, 0, 0.41, 0.18))
        pays = [pay for _, _, pay, _ in STEPS[-1][1]]
        stored = 2 * 0.18 / (0.18 + 0.41)
        self.assertEqual(self.run_it(Listed(got=[round(pay * stored) for pay in pays], **half))[0], 0)
        for wrong in (pays, [round(pay * stored * 1.02) for pay in pays]):
            code, told = self.run_it(Listed(got=wrong, **half), "--names")
            self.assertEqual(code, 1)
            self.assertIn("0 of 2 miners got", told)
            self.assertRegex(told, r"subnet 7, place 2: [\d,]+ here, [\d,]+ by the record of the payout")

    def test_the_owner_changed_the_split_in_the_middle_of_the_round(self) -> None:
        """Subnet 111, block 9,846,823: a third of the round was paid by the old split, and the tool tells the new one."""
        half = dict(split=(0.41, 0, 0, 0.41, 0.18))
        got = [round(pay * 0.7) for _, _, pay, _ in STEPS[-1][1]]
        node = Listed(got=got, before=five(0, 0, 0.18, 0.41, 0.41), **half)
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "report.json")
            code, told = self.run_it(node, "--names", path)
            report = json.loads(Path(path).read_text(encoding="utf-8"))
        self.assertEqual(
            (report["paid_by_the_record"], report["same_pay"], report["split_changed"]), (0, 0, [7])
        )
        self.assertIn("Left out, as its owner changed the split while that pay was gathered: subnet 7.", told)
        self.assertNotIn("by the record of the payout", told)
        self.assertEqual(code, 1, "nothing else was there to compare")
        self.assertEqual(self.run_it(Listed(got=got, before=five(0.41, 0, 0, 0.41, 0.18), **half))[0], 1)
        fine = Listed()
        self.assertEqual(self.run_it(fine)[0], 0)
        self.assertEqual(min(fine.asked), HEAD - 30, "nobody asks for older blocks where all is the same")

    def test_a_place_that_was_taken_right_after_the_payout(self) -> None:
        """The record tells what the one before got there, the list says nothing of it any more."""
        here = Reading(block=500, born=1, entered=(5, 500, 7), pay={0: 10}, permits=frozenset())
        with (
            mock.patch.object(tool, "readings", return_value={7: here}),
            mock.patch.object(tool, "booked", return_value=[10, 99, 0]),
        ):
            self.assertEqual(tool.payout(None, 7, 500, "0x"), [(7, 0, 10, 10)])

    def test_a_share_is_known_in_steps(self) -> None:
        """65,535 of everything: who got less than one of these steps is written down with no share at all."""
        rest = (7, 1, 65_000_000, 65_000_000)
        whole = 65_535 * 1000
        self.assertEqual(tool.apart([rest, (7, 2, 0, 990), (7, 3, 536_000, 534_010)]), [])
        self.assertEqual(tool.apart([(7, 1, whole, whole), (7, 2, 0, 2_100)]), [(7, 2, 0, 2_100)])
        self.assertEqual(tool.apart([(7, 1, whole, whole - 800_000)]), [(7, 1, whole, whole - 800_000)])

    def test_a_payout_that_the_node_does_not_know_any_more(self) -> None:
        code, told = self.run_it(Listed(ago=tool.KEEPS + 1))
        self.assertEqual(code, 1, "nothing to compare is no success")
        self.assertIn("6 of 6 places", told)

    def test_a_subnet_that_has_nothing_to_give_yet(self) -> None:
        self.assertEqual(record(payout(7, [0, 0]), 7, [65535, 0]), [0, 0])
        self.assertIsNone(record(payout(7, [0, 5]), 7, [65535, 0]))

    def test_a_share_that_just_misses_the_smallest_step(self) -> None:
        """Subnet 3, block 9,839,624: 1.00000002 parts of 65,535, and the chain wrote a share of 0."""
        got = [89_998_626_688, 1_373_312]
        self.assertGreater(got[1] * 65535, sum(got))
        self.assertEqual(record(payout(3, got), 3, [65534, 0]), got)
        self.assertIsNone(record(payout(3, [89_990_000_000, 10_000_000]), 3, [65534, 0]))

    def test_no_record_where_one_must_be(self) -> None:
        with self.assertRaisesRegex(tool.ChainError, "no clear record of the payout of subnet 7"):
            self.run_it(Listed(got=[1, 2, 3]))

    def test_an_answer_of_another_shape(self) -> None:
        with self.assertRaisesRegex(tool.ChainError, "longer than this check knows"):
            self.run_it(Listed(tail=b"\0"))
        self.assertLess(LAST - DAY, HEAD)


if __name__ == "__main__":
    unittest.main()
