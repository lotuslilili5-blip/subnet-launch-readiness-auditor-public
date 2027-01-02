"""The totals that the documents quote, from the data that the public pages show."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("totals", ROOT / "tools" / "totals.py")
totals = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(totals)


def joined(netuid: int, back: int, less: int, none: int, **more) -> dict:
    had = back + less + none
    return {
        "netuid": netuid,
        "started": True,
        "open": True,
        "price": 0.5,
        "had": had,
        "back": back,
        "less": less,
        "none": none,
        "unknown": 0,
        "lost": back,
        "back_lost": back,
        "stay": none,
        "today": back,
        "short": False,
        "within": 600 * netuid if back else None,
        "rates": [0.2] * back,
        "pays": [1.0, 0.5],
        "taken": 256,
    } | more


def came(netuid: int, paid: int, lost: int, waiting: int, **more) -> dict:
    return {
        "netuid": netuid,
        "started": True,
        "came": paid + lost + waiting,
        "paid": paid,
        "now": min(paid, 1),
        "lost": lost,
        "waiting": waiting,
        "late": 0,
        "first_pay": 300 * netuid if paid else None,
    } | more


class TotalsTests(unittest.TestCase):
    def told(self, data: dict) -> dict:
        with tempfile.TemporaryDirectory() as folder:
            page = Path(folder) / "page.json"
            page.write_text(json.dumps(data))
            said = io.StringIO()
            with contextlib.redirect_stdout(said):
                self.assertEqual(totals.main([str(page)]), 0)
        return json.loads(said.getvalue())

    def test_did_the_price_of_a_place_come_back(self) -> None:
        subnets = [
            joined(1, 9, 1, 0),
            joined(2, 5, 5, 0, back_lost=1, rates=[0.2, 0.1, 0.05, 0.02, 0.004]),
            joined(3, 1, 0, 9, short=True),
            joined(4, 1, 0, 19, open=False, price=7, short=True),
            joined(5, 0, 0, 10, started=False, pays=[]),
            joined(6, 3, 0, 0),
        ]
        data = {
            "schema": "slra-join-page/1",
            "block": 1_000_100,
            "last": 1_000_000,
            "days": 30,
            "subnets": subnets,
        }
        told = self.told(data)
        self.assertEqual(
            (told["from_block"], told["to_block"], told["prices_at_block"]), (784_000, 1_000_000, 1_000_100)
        )
        self.assertEqual((told["had_ten_days"], told["earned_back"], told["no_pay_observed"]), (63, 19, 38))
        self.assertEqual(told["earned_back_and_lost_the_place_since"], 15)
        self.assertEqual((told["lost_the_place_since"], told["still_there_and_paid"]), (19, 38))
        self.assertEqual(told["at_the_price_of_today"], 19)
        self.assertEqual(
            told["pay_is_often_short"], {"subnets": 2, "had_ten_days": 30, "no_pay_observed": 28}
        )
        self.assertEqual(told["ten_or_more_had_ten_days"], 5)
        self.assertEqual(
            told["of_these_earned_back"],
            {"nine of ten or more": 1, "half or more": 1, "from a tenth up to half": 1, "fewer than a tenth": 1, "nobody": 1},
        )  # fmt: skip
        self.assertEqual(told["nobody_and_not_started"], 1)
        self.assertEqual(told["earned_back_on_the_middle_subnet_within_hours"], 5)
        self.assertEqual(told["middle_price_of_a_place_today_tao"], 0.5)
        self.assertEqual((told["places_paid_today"], told["places_taken_today"]), (10, 1536))
        self.assertEqual(told["above_a_machine_of_tao_a_day"], {"0.01": 18, "0.03": 17, "0.1": 15, "0.3": 0})

    def test_what_became_of_those_who_came(self) -> None:
        subnets = [
            came(1, 9, 1, 0),
            came(2, 5, 5, 0, late=2),
            came(3, 1, 0, 19),
            came(4, 0, 9, 1, started=False),
            came(5, 2, 1, 0),
            came(6, 0, 0, 0),
        ]
        data = {"schema": "slra-newcomers-page/1", "block": 1_000_000, "first": 784_000, "subnets": subnets}
        told = self.told(data)
        self.assertEqual((told["came"], told["with_newcomers"], told["subnets"]), (53, 5, 6))
        self.assertEqual((told["paid"], told["pushed_out_without_pay"], told["waiting"]), (17, 16, 20))
        self.assertEqual((told["paid_after_protection"], told["paid_after_protection_on"]), (2, 1))
        self.assertEqual(
            told["of_these_were_paid"],
            {"nine of ten or more": 1, "half or more": 1, "fewer than half": 1, "nobody": 1},
        )
        self.assertEqual(told["nobody_paid_and_not_started"], 1)
        self.assertEqual(told["first_pay_on_the_middle_subnet_within_hours"], 2)

    def test_numbers_that_do_not_add_up_are_no_totals(self) -> None:
        wrong = joined(1, 9, 1, 0, had=11)
        data = {"schema": "slra-join-page/1", "block": 9, "last": 8, "days": 30, "subnets": [wrong]}
        with self.assertRaisesRegex(SystemExit, "do not add up"):
            self.told(data)
        with self.assertRaisesRegex(SystemExit, "no totals for another-page/1"):
            self.told({"schema": "another-page/1"})


if __name__ == "__main__":
    unittest.main()
