"""Offline checks of the two independent measurements."""

import unittest

from tools import recheck_join as audit


class JoinReview(unittest.TestCase):
    def test_same_block_and_deposit(self):
        self.assertEqual(audit.charge(100, 140, 2, 21845), 30)
        self.assertIsNone(audit.charge(50, 50, 2, 0))
        self.assertIsNone(audit.charge(50, 55, 1, 65535))
        self.assertIsNone(audit.charge(60, 55, 1, 0))
        self.assertIsNone(audit.charge(20, 25, 0, 0))

    def test_average_simultaneous_sales_then_scale_all(self):
        # 100 halves to 50, two pay 50 and 100, the next pays 100.
        prices = audit.prices(0, [10, 10, 20], 100, 10, 2, 1, 200, 500)
        self.assertEqual(prices, {10: 150, 20: 200})
        self.assertEqual(audit.prices(0, [2], 1, 1, 2, 1, 10, None), {2: None})

    def test_previous_holder_gets_the_payout_at_replacement(self):
        payouts = {1: (10, 1), 2: (20, 2), 3: (30, 3), 4: (40, 4)}
        self.assertEqual(audit.actual(payouts, 1, 3), 130)
        self.assertEqual(audit.actual(payouts, 3, 4), 160)
        self.assertEqual(audit.interval(10, 60, 2, 3, lost=True), 60)
        self.assertEqual(audit.interval(10, 60, 2, 3, lost=False), 210)

    def test_unknown_is_not_zero_or_a_verdict(self):
        self.assertIsNone(audit.price(20, 0))
        self.assertIsNone(audit.actual({3: (0, None)}, 2, 3))
        self.assertIsNone(audit.actual({3: (None, 1)}, 2, 3))
        self.assertIsNone(audit.paid(None, 10))
        self.assertIsNone(audit.paid(0, None))
        self.assertTrue(audit.paid(10, 10))
        self.assertFalse(audit.paid(10, 9))

    def test_fixed_sample_without_replacement(self):
        places = [(n, n + 1) for n in range(80)]
        picked = audit.draw(3, places)
        self.assertEqual(picked, audit.draw(3, reversed(places)))
        self.assertEqual(len(set(picked)), 40)
        self.assertCountEqual(audit.draw(3, places[:6]), places[:6])

    def test_missed_short_payout_is_a_disagreement(self):
        e = 100
        points = list(audit.points_for(e))
        last = {b: b - 1 for b in points}
        blocks = [200, *list(last.values())[1:]]
        before = {p: {audit.slot(3, 0): e.to_bytes(8, "little")} for p in blocks}
        payouts = {p: ([20 if p == 200 else 0], 1) for p in blocks}
        result, issues = audit.earnings(
            (0, e), {b: [e] for b in points}, last, dict.fromkeys(points, 1), before, payouts, 3
        )
        self.assertFalse(issues)
        result.update(sample_cost=10, block_cost=10)
        audit.compare(result)
        self.assertFalse(result["sample_paid"])
        self.assertTrue(result["direct_paid"])
        self.assertIn("between samples", result["disagreement"])
        self.assertEqual(result["income_delta"], -20)

    def test_replacement_includes_final_interval_without_inheriting_next_pay(self):
        e = 100
        points = list(audit.points_for(e))
        last = {b: b - 1 for b in points}
        history = {b: [e if b <= audit.STEP else 5000] for b in points}
        before = {
            p: {audit.slot(3, 0): history[3600 if p <= 5000 else 7200][0].to_bytes(8, "little")}
            for p in (3599, 5000, 7199)
        }
        events = {3599: ([30], 2), 5000: ([40], 2), 7199: ([900], 3)}
        result, issues = audit.earnings((0, e), history, last, dict.fromkeys(points, 2), before, events, 3)
        self.assertFalse(issues)
        self.assertEqual(result["event_income"], 140)
        self.assertEqual(result["sample_income"], 90)
        self.assertEqual(result["payouts_while_held"], 2)
        self.assertEqual(result["payouts_in_window"], 3)

    def test_missing_events_are_unjudged_and_excluded_from_denominator(self):
        rows = [
            dict(sample_cost=1, block_cost=1, sample_income=1, event_income=None),
            dict(sample_cost=1, block_cost=2, sample_income=1, event_income=1),
        ]
        for row in rows:
            row.update(uid=7, registered=500, positive_events=1, positive_samples=1)
            audit.compare(row)
        report = {"subnets": {"12": {"results": rows}}}
        audit.summarize(report)
        self.assertEqual(report["verdict_pairs"], 1)
        self.assertEqual(report["disagreement_fraction"], 1)
        self.assertIn("per-block cost", report["disagreements"][0]["reason"])

    def test_payout_chain_uses_prior_block_even_when_tempo_changes(self):
        class Source:
            def read(self, queries):
                result = {}
                for block, keys in queries.items():
                    # A second payout between the two predicted ones.
                    newest = max(b for b in [0, 3, 200, 3750, 7100, 13000, 17000, 23000] if b <= block)
                    row = {key: (100).to_bytes(8, "little") for key in keys}
                    row[audit.storage_key(audit.LAST, 12)] = newest.to_bytes(8, "little")
                    row[audit.storage_key("Tempo", 12)] = (3600).to_bytes(2, "little")
                    result[block] = row
                return result

        _, _, before = audit.steps(Source(), 12, [(0, 100)])
        self.assertEqual(list(before), [200, 3750, 7100, 13000, 17000, 23000])

    def test_block_hashes_are_batched_and_reused(self):
        calls = []

        def ask(method, params):
            if method == "chain_getBlockHash":
                calls.append(params)
                return ["hash" + str(b) for b in params[0]]
            self.assertEqual(method, "state_queryStorageAt")
            return [{"changes": [[key, "0x0100"] for key in params[0]]}]

        chain = audit.Archive(ask)
        self.assertEqual(chain.read({5: ["x"], 3: ["y"]}), {5: {"x": b"\x01\x00"}, 3: {"y": b"\x01\x00"}})
        chain.read({3: ["z"]})
        self.assertEqual(calls, [[[3, 5]]])

    def test_rule_change_and_return_is_separate_from_normal_price_motion(self):
        def rules(floor):
            return {"MinBurn": floor, "BurnHalfLife": 360}

        found = audit.rule_changes(
            {0: rules(500), 200: rules(0), 300: rules(500), 3600: rules(500), 7200: rules(500)},
            [(5, 201), (6, 3500), (5, 3601)],
        )
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["positions"], [[5, 201], [6, 3500]])
        self.assertEqual([item["field"] for item in found[0]["changes"]], ["MinBurn", "MinBurn"])
        self.assertEqual(found[0]["changes"][0]["after"], 0)

    def test_changing_rules_do_not_remove_disagreements(self):
        row = dict(
            uid=4,
            registered=500,
            sample_cost=1,
            block_cost=3,
            sample_income=2,
            event_income=2,
            positive_events=1,
            positive_samples=1,
            rule_interval=0,
        )
        audit.compare(row)
        report = {"subnets": {"3": {"results": [row]}}}
        audit.summarize(report)
        self.assertEqual(report["cost_pairs"], 1)
        self.assertEqual(report["fee_comparison"]["rule_changed"]["pairs"], 1)
        self.assertEqual(report["fee_comparison"]["other"]["pairs"], 0)
        self.assertEqual(report["disagreement_fraction"], 1)
        self.assertIn("rule", row["disagreement"])

    def test_counter_alone_does_not_prove_a_free_registration(self):
        self.assertEqual(audit.charge(25, 25, 2, 0, confirmed_free=True), 0)
        self.assertIsNone(audit.charge(25, 25, 2, 0))
        self.assertIsNone(audit.charge(25, 25, 0, 0, confirmed_free=True))
        self.assertIsNone(audit.charge(25, 25, 1, 65535, confirmed_free=True))
        self.assertEqual(audit.prices(0, [5], 0, 360, 1, 0, 200, 0), {5: 0})

    def test_entry_count_from_block_state_when_counter_is_absent(self):
        class Source:
            def read(self, queries):
                rows = {}
                for block, keys in queries.items():
                    fields = {
                        audit.storage_key("SubnetworkN", 12): audit.u16(3),
                        audit.storage_key(audit.COUNTER, 12): (400 if block >= 500 else 200).to_bytes(
                            8, "little"
                        ),
                        audit.storage_key("CollateralLockShare", 12): audit.u16(21845),
                    }
                    for uid, e in enumerate([500, 500, 0]):
                        fields[audit.slot(12, uid)] = e.to_bytes(8, "little")
                    rows[block] = {key: fields.get(key) for key in keys}
                return rows

        history = {0: [], 3600: [500, 500, 0], 3600 + audit.DAY * 10: []}
        rows = audit.cost_rows(Source(), 12, [(0, 500)], history)
        self.assertEqual(rows["results"][0]["block_cost"], 150 / audit.RAO)
        self.assertEqual(rows["results"][0]["sample_cost"], 150 / audit.RAO)
        self.assertEqual(rows["results"][0]["registrations"], 2)
        self.assertEqual(rows["results"][0]["count_source"], "BlockAtRegistration")
        self.assertNotIn("sample_paid", rows["results"][0])

    def test_review_threshold_is_strict_and_uses_only_pairs(self):
        report = {"subnets": {"3": {"results": []}}}
        audit.summarize(report)
        self.assertIsNone(report["over_two_percent"])
        rows = report["subnets"]["3"]["results"]
        for i in range(50):
            rows.append(
                {
                    "uid": i,
                    "registered": 120,
                    "sample_paid": True,
                    "direct_paid": True,
                    "sample_cost": 1,
                    "block_cost": 1,
                    "cost_delta": 0,
                }
            )
        rows[0].update(direct_paid=False, disagreement="sampled income above event income")
        audit.summarize(report)
        self.assertFalse(report["over_two_percent"])
        rows[-1]["direct_paid"] = None
        audit.summarize(report)
        self.assertTrue(report["over_two_percent"])
        self.assertEqual(report["unjudged"], 1)

    def test_reconstruct_a_changed_multiplier_from_both_endpoints(self):
        rule = dict(MinBurn=0, MaxBurn=5000, BurnHalfLife=1, BurnIncreaseMult=2**64, CollateralLockShare=0)
        changed = dict(rule, BurnIncreaseMult=2**65)
        sales = [2, 3, 4]
        values, fit = audit.fit_change(0, 5, sales, 1024, 128, 512, rule, changed)
        self.assertEqual(fit["first_new_block"], 3)
        self.assertEqual(fit["candidates"], 1)
        self.assertEqual(values, {2: 256, 3: 128, 4: 128})
        # The archive rounds each block. Under the revised definition small
        # residuals are accepted, but either endpoint can invalidate a fit.
        for final, total in [(129, 512), (128, 510)]:
            values, fit = audit.fit_change(0, 5, sales, 1024, final, total, rule, changed)
            self.assertEqual(fit["first_new_block"], 3)
            self.assertAlmostEqual(sum(values.values()), total)
        for final, total in [(144, 512), (128, 490)]:
            values, fit = audit.fit_change(0, 5, sales, 1024, final, total, rule, changed)
            self.assertIsNone(values)
            self.assertEqual(fit["candidates"], 0)

    def test_exception_and_price_threshold_are_independent_of_verdicts(self):
        rows = [
            {"registered": e, "uid": uid, "sample_cost": a, "block_cost": b, "cost_delta": a - b}
            for uid, (e, a, b) in enumerate(
                [(9763200, 1.01, 1), (9763201, 3, 1), (9766800, 2, 1), (9766801, 1.011, 1), (9766802, 1, 0)]
            )
        ]
        report = {"subnets": {"3": {"results": rows}}}
        audit.summarize(report)
        self.assertEqual([r["uid"] for r in report["sn3_exception"]["positions"]], [1, 2])
        self.assertEqual([r["uid"] for r in report["fee_mismatches"]], [3, 4])
        self.assertEqual(report["cost_pairs"], 5)
        self.assertEqual(report["fee_comparison"]["other"]["pairs"], 3)
        self.assertEqual(report["fee_comparison"]["sn3_exception"]["pairs"], 2)
        self.assertIsNone(audit.fee_mismatch(None, 1))
        self.assertFalse(audit.fee_mismatch(0, 0))

    def test_fit_tolerates_rounding_each_block_and_rescales(self):
        rule = dict(
            MinBurn=0, MaxBurn=100_000_000, BurnHalfLife=720, BurnIncreaseMult=2**64, CollateralLockShare=0
        )
        changed = dict(rule, BurnIncreaseMult=2**65)
        burn = 1_000_000
        sales = [150, 300, 700, 900]
        recycled = 0
        for b in range(1, 1101):
            burn = int(burn * 2 ** (-1 / 720))
            if b in sales:
                recycled += burn
                if b >= 500:
                    burn *= 2
        values, fit = audit.fit_change(0, 1100, sales, 1_000_000, burn, recycled, rule, changed)
        self.assertIsNotNone(values)
        self.assertAlmostEqual(sum(values.values()), recycled)
        self.assertGreater(fit["error"], 0)
        self.assertLessEqual(fit["error"], 0.01)
        self.assertTrue(300 < fit["first_new_block"] <= 700)

    def test_switch_error_uses_both_readings_and_small_rao_floor(self):
        self.assertAlmostEqual(audit.fit_error(500, 495, 0, 5), 0.01)
        self.assertGreater(audit.fit_error(500, 494, 0, 5), 0.01)
        self.assertAlmostEqual(audit.fit_error(10100, 10000, 10000, 10000), 0.01)

    def test_income_sizes_and_extra_positions_do_not_change_the_draw(self):
        self.assertEqual([audit.income_count(n) for n in audit.NETS], [5, 5, 10, 10, 5])
        history = {9702000: [9698400, 9698401, 9702000], 9734400: [9730800, 9730801]}
        self.assertEqual(audit.targeted(history), [[1, 9698401], [2, 9702000], [1, 9730801]])

    def test_resume_rejects_another_block_or_draw(self):
        from copy import deepcopy

        plan = dict(
            last=9849600,
            last_hash="h",
            subnets={"3": dict(sample=[[3, 4]])},
            version=2,
            blocks_after_entry=21600,
            step=3600,
            first=9633600,
        )
        saved = deepcopy(plan)
        saved["subnets"]["3"]["results"] = [dict(uid=3, registered=4, direct_paid=False)]
        self.assertTrue(audit.same_plan(plan, saved))
        for field, change in (("last", 9846000), ("version", 1), ("last_hash", "bad")):
            self.assertFalse(audit.same_plan(plan, dict(saved, **{field: change})))
        saved["subnets"]["3"]["sample"] = [[3, 5]]
        self.assertFalse(audit.same_plan(plan, saved))


class ProductComparison(unittest.TestCase):
    def test_zero_is_no_observed_pay(self):
        self.assertEqual(audit.outcome(0, 0), "no_pay_observed")
        self.assertTrue(audit.paid(0, 0))

    def test_income_and_no_cost(self):
        self.assertEqual(audit.outcome(0, 1), "paid_back")

    def test_income_below_cost(self):
        self.assertEqual(audit.outcome(2, 1), "some_pay_below_cost")

    def test_exactly_even(self):
        self.assertEqual(audit.outcome(1, 1), "paid_back")

    def test_no_classification_with_missing_data(self):
        self.assertIsNone(audit.outcome(0, None))
        self.assertIsNone(audit.outcome(None, 0))

    def fees(self, saved, direct=1):
        return audit.saved_fees([(3, {"uid": 7, "registered": 89, "block_cost": direct})], saved)

    def test_all_three_keys_required(self):
        result = self.fees({(3, 7, 88): 0, (1, 7, 89): 0, (3, 8, 89): 0})
        self.assertEqual(result["found"], 0)
        self.assertEqual(result["unknown"][0]["reason"], "not found")

    def test_missing_price(self):
        result = self.fees({(3, 7, 89): None})
        self.assertEqual(result["found"], 1)
        self.assertEqual(result["unknown"][0]["reason"], "unknown price")
        self.assertEqual(result["within_one_percent"], 0)

    def test_zero_fee_without_division(self):
        self.assertEqual(self.fees({(3, 7, 89): 0}, 0)["within_one_percent"], 1)
        result = self.fees({(3, 7, 89): 1}, 0)
        self.assertIsNone(result["mismatches"][0]["relative_error"])
        self.assertIsNone(result["max_relative_error"])

    def test_rao_threshold(self):
        result = self.fees({(3, 7, 89): 1_010_000_000})
        self.assertAlmostEqual(result["max_relative_error"], 0.01)
        self.assertEqual(result["within_one_percent"], 1)
        self.assertEqual(self.fees({(3, 7, 89): 1_010_000_001})["within_one_percent"], 0)

    def test_offline_supplement_is_additive_and_repeatable(self):
        from copy import deepcopy
        from types import SimpleNamespace

        row = dict(
            uid=7,
            registered=89,
            sample_cost=1,
            block_cost=0,
            sample_income=0,
            event_income=0,
            sample_paid=False,
            direct_paid=True,
        )
        report = dict(
            stage="complete",
            subnets={"3": {"results": [row]}},
            over_two_percent=True,
            targeted={"results": []},
        )
        kept = SimpleNamespace(first=1, block=100, some={3: [SimpleNamespace(uid=7, entered=89, cost=0)]})
        original = deepcopy(report)
        audit.supplement(report, kept)
        once = deepcopy(report)
        audit.supplement(report, kept)
        self.assertEqual(once, report)
        self.assertEqual(report.pop("product_verdicts")["disagreements"], [])
        self.assertEqual(report.pop("saved_prices")["random"]["within_one_percent"], 1)
        self.assertEqual(report, original)
