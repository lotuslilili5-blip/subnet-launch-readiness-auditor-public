"""The totals of all subnets that the documents quote, from the data of the public pages.

    python3 tools/totals.py PAGE.json > demo-reports/newcomers.json

PAGE.json is `newcomers.json` or `join.json`, as web/newcomers.py writes them and as the public pages show them. The pages
move on with the chain, so a later copy gives later numbers. It reads that one file and nothing else.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from statistics import median

DAY, HOUR = 7200, 300  # blocks
TEN = 10  # of fewer newcomers no part is worked out
MACHINES = (0.01, 0.03, 0.1, 0.3)  # TAO a day


def newcomers(data: dict) -> dict:
    """What became of those who took a place: docs/newcomers.md."""
    some = data["subnets"]
    many = [one for one in some if one["came"] >= TEN]
    parts = [one["paid"] / one["came"] for one in many]
    first = [one["first_pay"] for one in many if one["paid"]]
    told = {
        "schema": "slra-newcomers-together/1",
        "network": "finney",
        "from_block": data["first"],
        "to_block": data["block"],
        "days": round((data["block"] - data["first"]) / DAY),
        "subnets": len(some),
        "with_newcomers": sum(one["came"] > 0 for one in some),
        "came": _sum(some, "came"),
        "paid": _sum(some, "paid"),
        "paid_at_the_last_reading": _sum(some, "now"),
        "pushed_out_without_pay": _sum(some, "lost"),
        "waiting": _sum(some, "waiting"),
        "paid_after_protection": _sum(some, "late"),
        "paid_after_protection_on": sum(one["late"] > 0 for one in some),
        "ten_or_more_came": len(many),
        "of_these_were_paid": {
            "nine of ten or more": sum(part >= 0.9 for part in parts),
            "half or more": sum(0.5 <= part < 0.9 for part in parts),
            "fewer than half": sum(0 < part < 0.5 for part in parts),
            "nobody": parts.count(0),
        },
        "nobody_paid_and_not_started": sum(not one["paid"] and not one["started"] for one in many),
        "first_pay_on_the_middle_subnet_within_hours": round(median(first) / HOUR) if first else None,
    }
    return _whole(told, "came", ("paid", "pushed_out_without_pay", "waiting"))


def join(data: dict) -> dict:
    """Did the price of a place come back, and is the place still there: docs/join.md."""
    some = data["subnets"]
    many = [one for one in some if one["had"] >= TEN]
    parts = [one["back"] / one["had"] for one in many]
    within = [one["within"] for one in many if one["back"]]
    short = [one for one in some if one["short"]]
    prices = [one["price"] for one in some if one["open"]]
    told = {
        "schema": "slra-join-together/1",
        "network": "finney",
        "from_block": data["last"] - data["days"] * DAY,
        "to_block": data["last"],
        "prices_at_block": data["block"],
        "days": data["days"],
        "subnets": len(some),
        "had_ten_days": _sum(some, "had"),
        "earned_back": _sum(some, "back"),
        "paid_less_than_the_price": _sum(some, "less"),
        "no_pay_observed": _sum(some, "none"),
        "price_not_known": _sum(some, "unknown"),
        "lost_the_place_since": _sum(some, "lost"),
        "earned_back_and_lost_the_place_since": _sum(some, "back_lost"),
        "still_there_and_paid": _sum(some, "stay"),
        "at_the_price_of_today": _sum(some, "today"),
        "pay_is_often_short": {
            "subnets": len(short),
            "had_ten_days": _sum(short, "had"),
            "no_pay_observed": _sum(short, "none"),
        },
        "ten_or_more_had_ten_days": len(many),
        "of_these_earned_back": {
            "nine of ten or more": sum(part >= 0.9 for part in parts),
            "half or more": sum(0.5 <= part < 0.9 for part in parts),
            "from a tenth up to half": sum(0.1 <= part < 0.5 for part in parts),
            "fewer than a tenth": sum(0 < part < 0.1 for part in parts),
            "nobody": parts.count(0),
        },
        "nobody_and_not_started": sum(not one["back"] and not one["started"] for one in many),
        "earned_back_on_the_middle_subnet_within_hours": round(median(within) / HOUR) if within else None,
        "middle_price_of_a_place_today_tao": median(prices) if prices else None,
        "places_paid_today": sum(len(one["pays"]) for one in some),
        "places_taken_today": _sum(some, "taken"),
        "above_a_machine_of_tao_a_day": {
            str(cost): sum(rate > cost for one in some for rate in one["rates"]) for cost in MACHINES
        },
    }
    return _whole(
        told,
        "had_ten_days",
        ("earned_back", "paid_less_than_the_price", "no_pay_observed", "price_not_known"),
    )


def _sum(some: list[dict], name: str) -> int:
    return sum(one[name] for one in some)


def _whole(told: dict, all_of_them: str, groups: tuple[str, ...]) -> dict:
    if told[all_of_them] != sum(told[name] for name in groups):
        raise SystemExit(f"{', '.join(groups)} do not add up to {all_of_them}")
    return told


PAGES = {"slra-newcomers-page": newcomers, "slra-join-page": join}


def main(arguments: list[str]) -> int:
    if len(arguments) != 1:
        raise SystemExit(__doc__)
    data = json.loads(Path(arguments[0]).read_text(encoding="utf-8"))
    add_up = PAGES.get(data["schema"].split("/")[0])
    if add_up is None:
        raise SystemExit(f"no totals for {data['schema']}")
    print(json.dumps(add_up(data), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
