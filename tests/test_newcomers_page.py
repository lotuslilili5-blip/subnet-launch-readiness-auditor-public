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

from auditor.chain import ChainError
from auditor.newcomers import EVERY
from tests.test_newcomers import DAY, HEAD, LAST, STEPS, Node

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

    def test_only_what_is_new_is_read(self) -> None:
        whole, kept, _ = self.run_it(Node({7: STEPS, 8: FEW}))
        node = Node({7: STEPS, 8: FEW})
        again, same, _ = self.run_it(node, before=kept)
        self.assertEqual((again, same), (whole, kept))
        self.assertEqual(node.seen, {HEAD})
        cut = json.loads(kept)
        early = Node({7: STEPS, 8: FEW}, head=LAST - 3 * DAY + 10)
        _, before, _ = self.run_it(early)
        node = Node({7: STEPS, 8: FEW})
        now, after, _ = self.run_it(node, before=before)
        self.assertEqual(now["subnets"], whole["subnets"])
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
            told, kept, _ = self.run_it(Node({7: STEPS}), before=kept, most=10)
        self.assertEqual((told["block"], told["subnets"][0]["came"]), (LAST, 3))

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


if __name__ == "__main__":
    unittest.main()
