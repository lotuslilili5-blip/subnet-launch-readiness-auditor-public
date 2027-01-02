"""tools/check_line.py: who had to go, as the tool says one block before, against who went."""

import contextlib
import importlib.util
import io
import json
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

from auditor.chain import storage_key
from tests.fake_votes import HEAD, Votes, account, key, many, u16

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("check_line", ROOT / "tools" / "check_line.py")
tool = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = tool
spec.loader.exec_module(tool)

CAME = HEAD - 100


class Node:
    """Subnet 7 with six places. In block ``CAME`` somebody takes those in ``went``; without pay are 3, and then 5."""

    def __init__(self, went=(3,), places=6, paid_in_it=False, before=6) -> None:
        self.then = self.votes(before, {})
        self.now = self.votes(max([6, *(uid + 1 for uid in went)]), {uid: CAME for uid in went})
        for one in (self.then, self.now):
            one.stored[storage_key("MaxAllowedUids", 7)] = places.to_bytes(2, "little")
            one.stored[storage_key("MinNonImmuneUids", 7)] = b"\0\0"
            one.stored[storage_key("LastMechansimStepBlock", 7)] = (HEAD - 400).to_bytes(8, "little")
        if paid_in_it:
            self.now.stored[storage_key("LastMechansimStepBlock", 7)] = CAME.to_bytes(8, "little")
        for uid in went:
            self.now.stored[key("Keys", u16(7), u16(uid))] = account(200 + uid)

    @staticmethod
    def votes(count: int, registered: dict) -> Votes:
        one = Votes(range(1, count + 1), {0: 1.0}, {}, registered=registered)
        one.stored[storage_key("Emission", 7)] = many("Q", [9, 9, 9, 0, 9, 0, *[9] * count][:count])
        return one

    def __call__(self, method: str, params: list) -> object:
        if method == "state_queryStorageAt" and int(params[-1], 16) < CAME:
            return self.then(method, params)
        return self.now(method, params)


class CheckTests(unittest.TestCase):
    def run_it(self, node: Node, *arguments: str) -> tuple[int, str]:
        said = io.StringIO()
        with (
            mock.patch.object(tool, "node", return_value=node),
            contextlib.redirect_stdout(said),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            code = tool.main(list(arguments))
        return code, said.getvalue()

    def test_the_one_that_was_named(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            place = Path(tmp, "report.json")
            code, said = self.run_it(Node(), str(place))
            report = json.loads(place.read_text(encoding="utf-8"))
        self.assertEqual(code, 0)
        self.assertIn("1 of 1 places went as the tool says one block before", said)
        self.assertEqual(
            {name: report[name] for name in ("places", "right", "free_places", "with_a_payout", "subnets")},
            {"places": 1, "right": 1, "free_places": 0, "with_a_payout": 0, "subnets": 1},
        )
        self.assertEqual((report["first_block"], report["last_block"]), (CAME, CAME))

    def test_what_each_part_of_the_rule_was_good_for(self) -> None:
        """Without it somebody else would have been named. So it is seen which parts the places that went say anything about."""
        line = tool.lines(Node().then, [(7, CAME - 1, f"0x{CAME - 1:064x}")])[0]
        line = replace(line, kept=frozenset(), spare=0, protection=100, block=1000)
        six = {"entered": (1, 2, 3, 4, 5, 6), "pays": (9, 9, 9, 9, 9, 9)}
        for change, went, parts in (
            ({"pays": (9, 8, 7, 0, 6, 5)}, 3, []),  # the lowest pay says it all
            ({"pays": (9, 9, 9, 0, 9, 0)}, 3, ["first_came"]),
            ({"pays": (9, 9, 9, 0, 9, 1), "entered": (1, 2, 3, 950, 5, 6)}, 5, ["protection"]),
            ({"pays": (0, 9, 9, 9, 9, 1), "kept": frozenset({0})}, 5, ["owner"]),
            (
                {"pays": (0, 1, 9, 9, 9, 9), "entered": (1, 950, 951, 2, 3, 4), "spare": 4},
                1,
                ["protection", "last_ones"],
            ),
        ):
            one = replace(line, **(six | change))
            self.assertEqual(one.order[0], went)
            self.assertEqual(
                [name for name, without in tool.parts(one).items() if without.order[:1] != (went,)], parts
            )

    def test_the_parts_are_counted(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            place = Path(tmp, "report.json")
            node = Node()
            node.then.stored[key("BlockAtRegistration", u16(7), u16(5))] = (HEAD - 9000).to_bytes(8, "little")
            code, said = self.run_it(node, str(place))
            report = json.loads(place.read_text(encoding="utf-8"))
        self.assertEqual(
            report["somebody_else_without"], {"protection": 0, "last_ones": 0, "owner": 0, "first_came": 1}
        )
        self.assertEqual(report["protected_ones_went"], 0)
        self.assertIn(
            "who came first 1, the protection 0, the owner's place 0, the last ones that are never taken 0. Of",
            said,
        )

    def test_one_that_was_protected_went(self) -> None:
        node = Node()
        for uid in range(6):
            node.then.stored[key("BlockAtRegistration", u16(7), u16(uid))] = (HEAD - 300).to_bytes(
                8, "little"
            )
        with tempfile.TemporaryDirectory() as tmp:
            place = Path(tmp, "report.json")
            code, said = self.run_it(node, str(place))
            report = json.loads(place.read_text(encoding="utf-8"))
        self.assertEqual((code, report["right"], report["protected_ones_went"]), (0, 1, 1))
        self.assertIn("Of those who went 1 were protected.", said)

    def test_two_in_one_block(self) -> None:
        code, said = self.run_it(Node(went=(3, 5)))
        self.assertEqual(code, 0)
        self.assertIn("2 of 2 places", said)

    def test_another_one_went(self) -> None:
        code, said = self.run_it(Node(went=(5,)), "--names")
        self.assertEqual(code, 1)
        self.assertIn(f"subnet 7, block {CAME:,}: 5 went, and the line began with 3", said)

    def test_a_payout_in_the_same_block_changes_the_line_first(self) -> None:
        """What was paid in it to who went is wiped, so that line cannot be known afterwards."""
        code, said = self.run_it(Node(went=(5,), paid_in_it=True))
        self.assertEqual(code, 1)  # nothing was compared
        self.assertIn("That is too little to say anything.", said)

    def test_a_free_place_is_taken_from_nobody(self) -> None:
        code, said = self.run_it(Node(went=(6,), places=8), "--names")
        self.assertEqual(code, 1)
        self.assertIn("1 was free", said)

    def test_places_that_the_owner_took_away_since(self) -> None:
        """Then there are fewer numbers today than there were, and who came stands under another one."""
        node = Node(went=(7,), places=8, before=8)
        later = Node.votes(6, {5: CAME})
        with mock.patch.object(Node, "__call__", self.trimmed(later)):
            code, said = self.run_it(node, "--names")
        self.assertEqual(code, 1)
        self.assertIn(f"subnet 7, block {CAME:,}: 7 went, and the line began with 3", said)

    def test_a_newcomer_that_is_not_found_is_told(self) -> None:
        node = Node(went=(), places=6)
        with mock.patch.object(Node, "__call__", self.trimmed(Node.votes(6, {5: CAME}))):
            code, said = self.run_it(node, "--names")
        self.assertEqual(code, 1)
        self.assertIn(f"subnet 7, block {CAME:,}: nobody is found who came", said)
        self.assertIn("1 block in which nobody is found who came", said)

    @staticmethod
    def trimmed(later: Votes):
        usual = Node.__call__

        def ask(node: Node, method: str, params: list) -> object:
            if method == "state_queryStorageAt" and int(params[-1], 16) > CAME + 50:
                return later(method, params)
            return usual(node, method, params)

        return ask

    def test_what_the_line_of_the_day_before_was_worth(self) -> None:
        node = Node(went=(3, 4, 6), places=8)
        node.then.stored[key("BlockAtRegistration", u16(7), u16(4))] = (HEAD - 7300).to_bytes(8, "little")
        with tempfile.TemporaryDirectory() as tmp:
            place = Path(tmp, "report.json")
            code, said = self.run_it(node, "--day", str(place))
            report = json.loads(place.read_text(encoding="utf-8"))
        self.assertEqual(
            report["day"],
            {
                "first_block": HEAD - 7200,
                "last_block": HEAD,
                "taken": 3,
                "free": 1,
                "lost": 2,
                "subnets": 1,
                "stood_in_the_line": 1,
                "under_protection": 1,
                "of_so_many_under_protection": 1,
                "subnets_where_the_first_went": 0,
                "subnets_compared": 1,
                "subnets_left_out": 0,
            },
        )
        self.assertIn(
            "3 places got somebody new, and 1 of them had been free. Of the 2 others 1 had stood in the line",
            said,
        )

    def test_another_subnet_under_the_same_number_is_not_compared_with_the_one_before(self) -> None:
        for node in (Node(went=(3, 4)), Node(went=(3,), before=8)):  # the second one has fewer places since
            if (
                node.then.stored[storage_key("SubnetworkN", 7)]
                == node.now.stored[storage_key("SubnetworkN", 7)]
            ):
                node.now.stored[storage_key("NetworkRegisteredAt", 7)] = (CAME - 1).to_bytes(8, "little")
            with tempfile.TemporaryDirectory() as tmp:
                place = Path(tmp, "report.json")
                self.run_it(node, "--day", str(place))
                day = json.loads(place.read_text(encoding="utf-8"))["day"]
            self.assertEqual((day["taken"], day["lost"], day["subnets_left_out"]), (0, 0, 1))


if __name__ == "__main__":
    unittest.main()
