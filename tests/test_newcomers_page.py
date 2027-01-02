"""web/newcomers.py: the data of the page about newcomers."""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from auditor import scores
from auditor.chain import RAO, ChainError
from auditor.newcomers import EVERY
from tests.test_join import CAME
from tests.test_join import STEPS as JOINED
from tests.test_newcomers import DAY, HEAD, LAST, OLD, STEPS, Node

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "web"))
import newcomers as page  # noqa: E402

FEW = [(at, places[:3]) for at, places in STEPS[:1]]


class PageTests(unittest.TestCase):
    def run_it(self, node, before: str = "", brought: str = "", most: int = 100):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            if before:
                (out / "newcomers-kept.json").write_text(before, encoding="utf-8")
            with (
                mock.patch.object(page, "node", return_value=node),
                mock.patch.object(page, "MOST", most),
                mock.patch.object(page, "brought", return_value=page.Kept(brought)),
                contextlib.redirect_stdout(io.StringIO()) as said,
            ):
                self.assertEqual(page.main([tmp]), 0)
            files = {one.name: one.read_text(encoding="utf-8") for one in out.iterdir()}
        self.join = json.loads(files["join.json"]) if "join.json" in files else None
        return json.loads(files["newcomers.json"]), files["newcomers-kept.json"], said.getvalue()

    def test_every_subnet_and_all_together(self) -> None:
        told, _, said = self.run_it(Node({7: STEPS, 8: FEW}))
        self.assertEqual((told["block"], told["first"], told["left_out"]), (LAST, LAST - 30 * DAY, 0))
        self.assertEqual(told["moment"], 1_700_000_000 + LAST * 12)
        self.assertEqual(told["terms_moment"], 1_700_000_000 + HEAD * 12)
        seven, eight = told["subnets"]
        self.assertEqual(told["schema"], "slra-newcomers-page/1")
        self.assertEqual((seven["protection"], seven["late"], seven["now"], seven["alpha"], seven["tao"], seven["started"], seven["miners"]),
                         ("17 hours", 1, 1, 40.0, 0.4, True, 0.41))  # fmt: skip
        self.assertEqual(
            {key: seven[key] for key in ("netuid", "name", "came", "accounts", "paid", "lost", "waiting", "taken", "places")},
            {"netuid": 7, "name": "Name 7", "came": 3, "accounts": 2, "paid": 1, "lost": 1, "waiting": 1, "taken": 6, "places": 6},
        )  # fmt: skip
        self.assertEqual((seven["price"], seven["price_tao"]), ("0.03 TAO", 0.03))
        self.assertEqual((seven["first_pay"], seven["within"]), (DAY - 90 + EVERY, "36 hours"))
        self.assertIn(
            "**1 (33 %) has been paid at least once.** First pay was observed within 36 hours. **At the last sample, it was paid.**",
            seven["said"],
        )
        self.assertIn("0.03 TAO now", " ".join(seven["said"]))
        self.assertEqual(eight["came"], 0)
        self.assertIn("3 newcomers on 2 subnets", said)

    def test_what_the_page_before_joining_shows(self) -> None:
        """tests/test_join.py has the same subnet: two came for 0.03 TAO each, and one of them is paid 0.4 TAO a day."""
        node = Node({7: JOINED, 8: FEW}, fees=lambda block: (block > CAME) * 6 * RAO // 100, price=RAO // 20)
        self.run_it(node)
        self.assertEqual(self.join["schema"], "slra-join-page/1")
        self.assertEqual((self.join["block"], self.join["last"], self.join["days"]), (HEAD, LAST, 30))
        self.assertEqual(self.join["moment"], 1_700_000_000 + HEAD * 12)
        seven, eight = self.join["subnets"]
        self.assertEqual(
            {key: seven[key] for key in ("netuid", "name", "came", "had", "back", "less", "none", "unknown", "today", "cost", "price")},
            {"netuid": 7, "name": "Name 7", "came": 2, "had": 2, "back": 1, "less": 0, "none": 1, "unknown": 0, "today": 1,
             "cost": 0.03, "price": 0.05},
        )  # fmt: skip
        self.assertEqual(
            (seven["pays"], seven["accounts"], seven["top"], seven["held"]), ([0.4], 1, 1, 0.8182)
        )
        (rate,) = seven["rates"]
        self.assertAlmostEqual(rate, (17.5 * 0.2 + 1.5 * 0.2 - 0.03) / 11, 1)
        self.assertEqual(rate, float(f"{rate:.4g}"))
        self.assertNotEqual(
            rate, float(f"{rate:.2g}"), "what is rounded too soon is on the wrong side of the reader's cost"
        )
        self.assertEqual(
            {key: seven[key] for key in ("whose", "lost", "back_lost", "stay", "miners", "code", "short")},
            {"whose": 1, "lost": 1, "back_lost": 0, "stay": 1, "miners": 0.41, "code": "", "short": False},
        )
        self.assertIn("has lost the place since", seven["said"]["kept"])
        self.assertIn("has earned back", seven["said"]["came"])
        self.assertIn("one is paid as a miner now", seven["said"]["now"])
        self.assertIn("costs 0.05 TAO now", seven["said"]["price"])
        self.assertEqual((eight["came"], eight["rates"], eight["pays"]), (0, [], [1.0]))
        self.assertIn("no miner took a place", eight["said"]["came"])

    def test_what_was_kept_before_the_prices_were_read_is_not_taken(self) -> None:
        _, kept, _ = self.run_it(Node({7: STEPS}))
        old = json.loads(kept)
        old["schema"] = "slra-newcomers-kept/1"
        old["some"]["7"] = [row[:10] for row in old["some"]["7"]]
        self.assertEqual(page.Kept(json.dumps(old)).block, 0)

    def test_only_what_is_new_is_read(self) -> None:
        fees = {"fees": lambda block: block * 1000}
        whole, kept, _ = self.run_it(Node({7: STEPS, 8: FEW}, **fees))
        join = self.join
        node = Node({7: STEPS, 8: FEW}, **fees)
        again, same, _ = self.run_it(node, before=kept)
        self.assertEqual((again, same, self.join), (whole, kept, join))
        self.assertEqual(node.seen, {HEAD})
        cut = json.loads(kept)
        early = Node({7: STEPS, 8: FEW}, head=LAST - 3 * DAY + 10, **fees)
        _, before, _ = self.run_it(early)
        node = Node({7: STEPS, 8: FEW}, **fees)
        now, after, _ = self.run_it(node, before=before)
        self.assertEqual((now["subnets"], self.join["subnets"]), (whole["subnets"], join["subnets"]))
        self.assertEqual(json.loads(after), cut)
        self.assertEqual(min(node.seen), LAST - 3 * DAY)

    def test_what_the_repository_brings_along_is_used_when_the_page_has_nothing(self) -> None:
        _, kept, _ = self.run_it(Node({7: STEPS}))
        node = Node({7: STEPS})
        self.run_it(node, before="<html>not there", brought=kept)
        self.assertEqual(node.seen, {HEAD})

    def test_a_long_way_is_gone_in_parts(self) -> None:
        told, kept, _ = self.run_it(Node({7: STEPS}), most=10)
        self.assertEqual(told["block"], LAST - 25 * DAY)
        for _ in range(5):
            self.assertIsNone(self.join, "what came to those of the last 30 days is not known yet")
            told, kept, _ = self.run_it(Node({7: STEPS}), before=kept, most=10)
        self.assertEqual((told["block"], told["subnets"][0]["came"]), (LAST, 3))
        self.assertEqual((self.join["last"], self.join["days"]), (LAST, 30))

    def test_a_part_of_the_30_days_is_not_enough(self) -> None:
        """Up to date, but begun a week ago: who came before that is not in it."""
        _, kept, _ = self.run_it(Node({7: STEPS}))
        young = json.loads(kept) | {"first": LAST - 7 * DAY}
        self.run_it(Node({7: STEPS}), before=json.dumps(young))
        self.assertIsNone(self.join)

    def test_each_number_of_the_page_before_joining(self) -> None:
        """Three took a place at once for 0.5 TAO each. One has it back and kept it, one got less and lost it, one got nothing."""
        came = LAST - 20 * DAY
        places = lambda *pays: [
            *OLD,
            *((came + 10 + n, 21 + 10 * n, pay, False) for n, pay in enumerate(pays)),
        ]  # noqa: E731
        steps = [
            (0, [*OLD, (200, 13, 0, False), (201, 14, 0, False), (202, 15, 0, False)]),
            (came + 20, places(0, 0, 0)),
            (came + 4000, places(6 * RAO, 2 * RAO, 0)),
            (
                came + DAY + 20,
                [*places(6 * RAO, 0, 0)[:3], (came + DAY + 9, 61, 0, False), places(0, 0, 0)[4]],
            ),
        ]
        node = Node({7: steps}, fees=lambda block: (block > came) * 3 * RAO // 2, price=3 * RAO, tempo=720)
        self.run_it(node)
        (seven,) = self.join["subnets"]
        first = (
            came + EVERY
        )  # the sample after they came; the second pay was seen at the one after it, and never again
        self.assertEqual(
            {key: seven[key] for key in ("came", "had", "whose", "back", "less", "none", "unknown", "lost", "back_lost", "stay", "cost", "short")},
            {"came": 4, "had": 4, "whose": 4, "back": 1, "less": 1, "none": 2, "unknown": 0, "lost": 1, "back_lost": 0, "stay": 1, "cost": 0.5, "short": False},
        )  # fmt: skip
        self.assertEqual(seven["lasted"], DAY + 9 - 11, "up to the block in which somebody else took the place")
        self.assertEqual(seven["pays"], [0.6], "6 alpha with each of 10 payouts a day, for 0.01 TAO each")
        days = (LAST - came - 10) / DAY
        self.assertAlmostEqual(seven["rates"][0], ((LAST - first - EVERY / 2) / DAY * 0.6 - 0.5) / days, 3)
        self.assertEqual(seven["today"], 1)
        self.assertEqual(
            seven["within"],
            4 * EVERY - 10,
            "0.15 TAO at the second sample, 0.45 at the third, 0.75 at the fourth",
        )
        node.price = 30 * RAO
        self.run_it(node)
        self.assertEqual(self.join["subnets"][0]["today"], 0)

    def test_where_pay_is_short_the_page_knows_it(self) -> None:
        """Ten take a place for next to nothing. All are paid at one sample, the first three at no other one."""
        came = LAST - 20 * DAY
        places = lambda paid: [
            *OLD,
            *((came + 10 + n, 20 + n, RAO * (n in paid), False) for n in range(10)),
        ]  # noqa: E731
        for long, short in ((range(3, 10), True), (range(2, 10), False)):
            steps = [
                (0, [*OLD, *((200 + n, 40 + n, 0, False) for n in range(10))]),
                (came + 20, places(range(0))),
                (came + 4000, places(range(10))),
                (came + DAY + 20, places(long)),
            ]
            self.run_it(Node({7: steps}, fees=lambda block: (block > came) * 10, places=12))
            (seven,) = self.join["subnets"]
            self.assertEqual(
                (seven["back"], seven["short"]), (10, False), "all have it back: no more can be missing"
            )
            steps[0][1].append((290, 60, 0, False))
            for at, some in steps[1:]:
                some.append((came + 30, 31, 0, False))
            self.run_it(Node({7: steps}, fees=lambda block: (block > came) * 11, places=13))
            (seven,) = self.join["subnets"]
            self.assertEqual((seven["had"], seven["back"], seven["short"]), (11, 10, short))

    def test_the_page_knows_the_sentence_that_it_leaves_out(self) -> None:
        self.assertIn(
            f'const ASLEEP = "{scores._NOT_YET} "', (ROOT / "web" / "join.js").read_text(encoding="utf-8")
        )

    def test_a_newcomer_of_the_day_before_the_window_is_dropped(self) -> None:
        _, kept, _ = self.run_it(Node({7: STEPS}))
        later = HEAD + 21 * DAY  # those who came ten days before the end
        told, _, _ = self.run_it(Node({7: STEPS}, head=later), before=kept)
        self.assertEqual(told["subnets"][0]["came"], 1)

    def test_other_subnets_are_left_out(self) -> None:
        with mock.patch.object(page, "LEFT_OUT", (8,)):
            told, _, _ = self.run_it(Node({7: STEPS, 8: STEPS}))
        self.assertEqual(([one["netuid"] for one in told["subnets"]], told["left_out"]), ([7], 1))

    def test_a_node_that_fails_writes_nothing(self) -> None:
        with self.assertRaises(ChainError):
            self.run_it(Node({7: STEPS}, keeps=300))

    def test_what_the_repository_brings_along_can_be_read(self) -> None:
        kept = page.brought()
        self.assertEqual(kept.block % EVERY, 0)
        self.assertGreaterEqual(kept.block - kept.first, 30 * DAY)
        self.assertGreater(len(kept.some), 100)
        self.assertEqual(page.Kept(kept.text()).some, kept.some)
        every = [one for some in kept.some.values() for one in some]
        self.assertGreater(sum(one.cost is not None for one in every), 0.95 * len(every))


if __name__ == "__main__":
    unittest.main()
