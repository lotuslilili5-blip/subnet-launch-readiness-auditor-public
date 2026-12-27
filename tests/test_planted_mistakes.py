"""The tool that plants mistakes in the adapter. That it runs all the checks is shown by its own workflow."""

import ast
import importlib.util
import json
import subprocess
import sys
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
FOLDER = ROOT / "examples" / "planted-mistakes"
spec = importlib.util.spec_from_file_location("planted_mistakes", FOLDER / "run.py")
planted = sys.modules["planted_mistakes"] = importlib.util.module_from_spec(spec)
spec.loader.exec_module(planted)

SOURCE = """LIMIT = 5


def plain(a, b):
    if a < 3 and not b:
        return "é" + str(a + 1)
    return None


class Thing:
    size = 7

    async def get(self, x):
        return x is None or True
"""


class PlantingTests(unittest.TestCase):
    def test_every_place_and_what_goes_there(self):
        found = [(one.where, one.kind, one.old, one.new) for one in planted.places("a.py", SOURCE)]
        self.assertEqual(
            Counter(found),
            Counter(
                [
                    ("plain", "and / or", "a < 3 and not b", "(a < 3 or not b)"),
                    ("plain", "a comparison", "a < 3", "(a <= 3)"),
                    ("plain", "a number one too high", "3", "4"),
                    ("plain", "a lost not", "not b", "bool(b)"),
                    ("plain", "a lost result", '"é" + str(a + 1)', "None"),
                    ("plain", "arithmetic", "a + 1", "(a - 1)"),
                    ("plain", "a number one too high", "1", "2"),
                    ("Thing.get", "a lost result", "x is None or True", "None"),
                    ("Thing.get", "and / or", "x is None or True", "(x is None and True)"),
                    ("Thing.get", "a comparison", "x is None", "(x is not None)"),
                    ("Thing.get", "true / false", "True", "False"),
                ]
            ),
        )

    def test_one_mistake_changes_one_place_only(self):
        for one in planted.places("a.py", SOURCE):
            with self.subTest(one.new):
                changed = planted.plant(SOURCE, one)
                before, after = (text.splitlines() for text in (SOURCE, changed))
                other = [number for number, pair in enumerate(zip(before, after), 1) if pair[0] != pair[1]]
                self.assertEqual((len(before), other), (len(after), [one.line]))
                self.assertEqual(after[one.line - 1].replace(one.new, one.old, 1), before[one.line - 1])
                self.assertNotEqual(ast.dump(ast.parse(changed)), ast.dump(ast.parse(SOURCE)))

    def test_what_is_no_python_any_more_is_left_out(self):
        source = "def f():\n    print(f'{1 + 2}')\n"
        one = planted.Mistake("a.py", "f", 1, 0, 1, 3, "", "def", "dof")
        self.assertFalse(planted.valid(source, one))

    def test_chance_is_the_same_every_time(self):
        with mock.patch.object(planted, "valid", return_value=True):
            (first, places), (again, _), (other, _) = (
                planted.draw(20),
                planted.draw(20),
                planted.draw(20, seed=1),
            )
        self.assertEqual(first, again)
        self.assertNotEqual(first, other)
        self.assertEqual((len(set(first)), places > 2000), (20, True))


class CheckTests(unittest.TestCase):
    PYTHONS = {"v10": "ten", "v11": "eleven"}

    def notice(self, *result):
        with mock.patch.object(planted, "run", return_value=result):
            return planted.notice(planted.QUESTIONS, Path("copy"), self.PYTHONS)

    def test_what_counts_as_noticed(self):
        self.assertEqual(self.notice(0, "all different kinds are the same"), "")
        self.assertEqual(self.notice(1, "a\nResult: DIFFERENT 2 of 5\nb"), "Result: DIFFERENT 2 of 5")
        self.assertEqual(self.notice(2, "Traceback\nNameError: x\n"), "NameError: x")
        self.assertEqual(self.notice(3, ""), "exit code 3")
        self.assertEqual(self.notice(None, "waiting"), "comes to no end")

    @unittest.skipUnless(sys.platform == "linux", "only Linux keeps to the limit")
    def test_a_command_cannot_take_all_memory(self):
        # a lost result can make a loop that fills a list for ever, and the machine was gone
        greedy = "held = []\nwhile True: held.append(bytearray(2**26))"
        with mock.patch.object(planted, "MEMORY", 2**30):
            code, output = planted.run([sys.executable, "-c", greedy], Path("."), 60)
        self.assertEqual(code, 1)
        self.assertIn("MemoryError", output)

    def test_a_command_without_an_end_is_stopped(self):
        code, output = planted.run(
            [sys.executable, "-uc", "print('hi'); import time; time.sleep(60)"], ROOT, 1.5
        )
        self.assertEqual((code, output), (None, "hi\n"))

    def test_the_first_check_that_notices_ends_it(self):
        one = next(planted.places(planted.adapter.FILES[0], self.source()))
        asked = []

        def notice(check, copy, pythons, show):
            asked.append((check, self.source(copy) != self.source()))
            return "seen in " + str(copy) if check == planted.MESSAGES else ""

        with mock.patch.object(planted, "notice", notice):
            row = planted.examine(one, self.PYTHONS, planted.CHECKS)
            self.assertEqual(asked, [(planted.QUESTIONS, True), (planted.MESSAGES, True)])
            self.assertEqual((row["noticed_by"], row["how"], row["old"]), ("messages", "seen in ", one.old))
            asked.clear()
            self.assertNotIn("old", planted.examine(None, self.PYTHONS, planted.CHECKS[:1]))
            self.assertEqual(asked, [(planted.QUESTIONS, False)])

    def source(self, folder=ROOT):
        return (folder / planted.FOLDER / planted.adapter.FILES[0]).read_text(encoding="utf-8")

    def test_the_first_difference_of_the_chain_proof(self):
        def row(name, status):
            return {"name": name, "status": status}

        lost, known = row("slow", "not compared"), row("old", "known")
        report = {"groups": [{"part": "reads", "other": [known, lost]}, {"part": "writes", "other": []}]}
        self.assertEqual(planted.of_report(report), "reads, 1 not compared, first: slow")
        report["groups"][1]["other"] = [row("weights", "different"), row("more", "different")]
        self.assertEqual(planted.of_report(report), "writes, 2 different, first: weights")


class ReportTests(unittest.TestCase):
    def part(self, *numbers, **more):
        rows = [
            {
                "number": n, "file": "a.py", "where": f"f{n}", "kind": "a comparison", "old": "a < b", "new": "a <= b",
                "noticed_by": "" if n == 2 else "messages", "how": "",
            }
            for n in numbers
        ]  # fmt: skip
        fields = {
            "seed": 1,
            "count": 3,
            "places": 50,
            "sdks": {"v10": "10", "v11": "11"},
            "adapter": {"a.py": "ff"},
        }
        return {
            **fields,
            "checks": list(planted.CHECKS),
            "unchanged": {"noticed_by": ""},
            "mistakes": rows,
            **more,
        }

    def test_the_shares_become_one_report(self):
        notes = {"a.py:f2: a < b -> a <= b": "equal never happens"}
        report = planted.merge([self.part(2), self.part(3, 1)], notes)
        self.assertEqual([row["number"] for row in report["mistakes"]], [1, 2, 3])
        self.assertEqual(
            (report["missed"], report["noticed"]["messages"], report["unchanged_runs"]), (1, 2, 2)
        )
        text = planted.to_markdown(report)
        self.assertIn("**2 of 3 noticed (67%).**", text)
        self.assertIn("| `f2` | `a < b` | `a <= b` | equal never happens |", text)

    def test_a_run_without_reasons_does_not_claim_any(self):
        text = planted.to_markdown(planted.merge([self.part(1, 2, 3)], {}))
        self.assertIn("| `f2` | `a < b` | `a <= b` |\n", text)
        self.assertNotIn("by hand", text)

    def test_the_report_names_the_run_before_it(self):
        report = planted.merge([self.part(1, 2, 3)], {}, {"seed": 7, "count": 200, "missed": 80})
        self.assertEqual(report["earlier"], {"seed": 7, "count": 200, "missed": 80})
        self.assertIn("120 of 200 (60%)", planted.to_markdown(report))
        self.assertNotIn("earlier", planted.merge([self.part(1, 2, 3)], {}))

    def test_a_report_with_a_hole_or_a_false_alarm_is_none(self):
        alarm = self.part(3, 1, unchanged={"noticed_by": "messages", "how": "odd"})
        for parts in ([self.part(2)], [self.part(2), alarm], [self.part(2), self.part(3, 1, seed=2)]):
            with self.assertRaises(SystemExit):
                planted.merge(parts, {})

    def test_the_published_report_is_about_this_adapter_and_explains_every_miss(self):
        folder = ROOT / "demo-reports"
        report = json.loads((folder / "planted-mistakes.json").read_text(encoding="utf-8"))
        first = json.loads((folder / "planted-mistakes-first.json").read_text(encoding="utf-8"))
        shipped = {name: planted.adapter.sha256(name) for name in planted.adapter.FILES}
        self.assertEqual(report["adapter"], shipped)
        self.assertEqual((report["seed"], report["count"]), (planted.SEED, 200))
        self.assertEqual(report["checks"], list(planted.CHECKS))
        self.assertEqual([row["where"] for row in report["mistakes"] if row.get("why") == ""], [])
        text = (folder / "planted-mistakes.md").read_text(encoding="utf-8")
        self.assertEqual(text, planted.to_markdown(report))
        self.assertEqual(report["earlier"], {name: first[name] for name in ("seed", "count", "missed")})
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        for run in (report, first):
            self.assertIn(f"{200 - run['missed']} of 200", readme)

    def test_the_command_explains_itself(self):
        command = [sys.executable, str(FOLDER / "run.py"), "--help"]
        done = subprocess.run(command, capture_output=True, text=True, timeout=60)
        self.assertIn("--part", done.stdout)
        self.assertIsInstance(json.loads((FOLDER / "notes.json").read_text(encoding="utf-8")), dict)


if __name__ == "__main__":
    unittest.main()
