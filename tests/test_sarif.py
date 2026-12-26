"""What code scanning on GitHub reads (SARIF), and one finding to a line, as linters print them. Offline."""

import contextlib
import io
import json
import shutil
import tempfile
import unittest
from collections import namedtuple
from pathlib import Path

from auditor import __version__
from auditor.__main__ import main

FIXTURES = Path(__file__).resolve().parents[1] / "examples/fixtures"
MINER = """import bittensor as bt

sub = bt.Subtensor()
bt.logging.info("started")
print(
    sub.get_current_block(),
)
"""
Outcome = namedtuple("Outcome", "code out err")


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main([str(one) for one in argv])
    return Outcome(code, out.getvalue(), err.getvalue())


class SarifCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)

    def folder(self, files, name="subnet"):
        for path, text in files.items():
            (self.tmp / name / path).parent.mkdir(parents=True, exist_ok=True)
            (self.tmp / name / path).write_text(text, encoding="utf-8")
        return self.tmp / name

    def sarif(self, *argv):
        """The only run of the file that the command writes, checked for what GitHub asks of it."""
        file = self.tmp / "found.sarif"
        self.outcome = run(*argv, "--sarif", file)
        self.assertEqual(self.outcome.err, "")
        data = json.loads(file.read_text(encoding="utf-8"))
        self.assertEqual(data["version"], "2.1.0")
        self.assertIn("sarif-schema-2.1.0", data["$schema"])
        (only,) = data["runs"]
        driver = only["tool"]["driver"]
        self.assertEqual((driver["name"], driver["version"]), ("subnet-auditor", __version__))
        ids = [rule["id"] for rule in driver["rules"]]
        self.assertEqual(len(ids), len(set(ids)))
        for rule in driver["rules"]:
            self.assertTrue(rule["shortDescription"]["text"] and rule["fullDescription"]["text"])
            self.assertTrue(rule["help"]["text"])
        for result in only["results"]:
            self.assertEqual(ids[result["ruleIndex"]], result["ruleId"])
            self.assertIn(result["level"], ("error", "warning"))
            (location,) = result["locations"]
            place = location["physicalLocation"]
            self.assertFalse(place["artifactLocation"]["uri"].startswith(("/", ".")))
            self.assertGreaterEqual(place["region"]["startLine"], 1)
        self.assertEqual({result["ruleId"] for result in only["results"]}, set(ids))
        return only

    def places(self, only):
        found = []
        for result in only["results"]:
            place = result["locations"][0]["physicalLocation"]
            region = place["region"]
            found.append(
                (
                    result["ruleId"],
                    place["artifactLocation"]["uri"],
                    region["startLine"],
                    region.get("endLine"),
                )
            )
        return found


class MigrationTests(SarifCase):
    def test_every_finding_is_a_result_at_its_place(self):
        folder = self.folder({"neurons/miner.py": MINER})
        only = self.sarif("migrate", "scan", folder)
        self.assertEqual(
            self.places(only),
            [("A-LOG-CALL", "neurons/miner.py", 4, 4), ("A-BLOCK", "neurons/miner.py", 6, 6)],
        )
        block = only["results"][1]
        self.assertEqual(block["level"], "error")
        self.assertIn("Subtensor.get_current_block() is not in 11.3", block["message"]["text"])
        self.assertIn("sub.block", block["message"]["text"])

    def test_what_is_uncertain_is_a_warning(self):
        folder = self.folder({"a.py": "import bittensor as bt\nname = input()\ngetattr(bt, name)\n"})
        only = self.sarif("migrate", "scan", folder)
        self.assertEqual([result["level"] for result in only["results"]], ["warning"])

    def test_the_report_and_the_exit_code_stay_as_they_are(self):
        folder = self.folder({"neurons/miner.py": MINER})
        without = run("migrate", "scan", folder, "--json")
        self.sarif("migrate", "scan", folder, "--json")
        self.assertEqual(self.outcome, without)

    def test_nothing_to_migrate_is_an_empty_list(self):
        only = self.sarif("migrate", "scan", self.folder({"a.py": "print('hello')\n"}))
        self.assertEqual(only["results"], [])  # code scanning then closes what it showed before
        self.assertEqual(self.outcome.code, 0)

    def test_paths_start_where_the_repository_starts(self):
        folder = self.folder(
            {".git/HEAD": "ref: refs/heads/main\n", "apps/my net/a.py": "import bittensor.core\n"}
        )
        only = self.sarif("migrate", "scan", folder / "apps")
        self.assertEqual([place[1] for place in self.places(only)], ["apps/my%20net/a.py"])

    def test_each_folder_of_a_repository_is_an_analysis_of_its_own(self):
        files = {".git/HEAD": "", "one/a.py": MINER, "two/a.py": MINER}
        folder = self.folder(files)
        names = {
            self.sarif("migrate", "scan", folder / part)["automationDetails"]["id"]
            for part in ("one", "two", ".")
        }
        self.assertEqual(
            names,
            {
                "subnet-auditor/migrate-scan/",
                "subnet-auditor/migrate-scan/one/",
                "subnet-auditor/migrate-scan/two/",
            },
        )

    def test_no_key_of_the_code_gets_into_it(self):
        key = "0x" + "ab" * 32
        folder = self.folder(
            {"a.py": f'import bittensor as bt\nbt.logging.info("{key}", bt.Subtensor("{key}"))\n'}
        )
        only = self.sarif("migrate", "scan", folder)
        self.assertTrue(only["results"])
        self.assertNotIn(key[2:], json.dumps(only))

    def test_an_adapter_that_does_not_work_is_a_result(self):
        folder = self.folder({"a.py": "import bittensor_v10 as bt\n"})  # nobody put the adapter there
        only = self.sarif("migrate", "scan", folder)
        self.assertEqual(self.outcome.code, 1)
        self.assertEqual(self.places(only), [("ADAPTER", "a.py", 1, None)])
        self.assertEqual(only["results"][0]["level"], "error")

    def test_a_file_that_was_not_read_is_named(self):
        only = self.sarif("migrate", "scan", self.folder({"a.py": "import bittensor as bt\ndef broken(:\n"}))
        (told,) = only["invocations"][0]["toolExecutionNotifications"]
        self.assertEqual(told["locations"][0]["physicalLocation"]["artifactLocation"]["uri"], "a.py")

    def test_the_file_is_not_written_when_the_input_is_wrong(self):
        file = self.tmp / "found.sarif"
        self.assertEqual(run("migrate", "scan", self.tmp / "nowhere", "--sarif", file).code, 3)
        self.assertFalse(file.exists())


class AuditTests(SarifCase):
    def test_every_check_that_did_not_pass_is_a_result(self):
        only = self.sarif(FIXTURES / "missing-validator", "--threshold", "80")
        self.assertEqual(self.outcome.code, 2)
        told = json.loads(run(FIXTURES / "missing-validator", "--threshold", "80", "--json").out)
        short = [check["id"] for check in told["checks"] if check["status"] != "pass" and check["scored"]]
        self.assertTrue(short)
        self.assertEqual([rule["id"] for rule in only["tool"]["driver"]["rules"]], short)
        levels = {result["ruleId"]: result["level"] for result in only["results"]}
        for check in told["checks"]:
            if check["id"] in levels:
                self.assertEqual(levels[check["id"]], "error" if check["status"] == "fail" else "warning")

    def test_what_is_about_the_whole_repository_stands_at_its_readme(self):
        only = self.sarif(self.folder({"README.md": "# A subnet\n"}))
        places = {rule: (path, line) for rule, path, line, _end in self.places(only)}
        self.assertEqual(places["license"], ("README.md", 1))

    def test_an_audit_and_a_scan_do_not_replace_each_other(self):
        self.assertEqual(
            self.sarif(FIXTURES / "complete")["automationDetails"]["id"].split("/")[:2],
            ["subnet-auditor", "audit"],
        )


class LineTests(SarifCase):
    def test_a_scan_prints_a_line_for_each_place(self):
        outcome = run("migrate", "scan", self.folder({"neurons/miner.py": MINER}), "--lines")
        self.assertEqual(outcome.code, 1)
        first, second, last = outcome.out.splitlines()
        self.assertTrue(first.startswith("neurons/miner.py:4:1: A-LOG-CALL "), first)
        self.assertTrue(second.startswith("neurons/miner.py:6:5: A-BLOCK "), second)
        self.assertTrue(last.startswith("2 places in 1 file break with bittensor 11.3. Next: "), last)
        self.assertIn(" --adapter", last)

    def test_a_scan_that_finds_nothing_says_so(self):
        outcome = run("migrate", "scan", self.folder({"a.py": "print('hello')\n"}), "--lines")
        self.assertEqual((outcome.code, outcome.out), (0, "Nothing here breaks with bittensor 11.3.\n"))

    def test_an_audit_prints_a_line_for_each_check_that_did_not_pass(self):
        outcome = run(FIXTURES / "missing-validator", "--threshold", "80", "--lines")
        self.assertEqual(outcome.code, 2)
        *lines, last = outcome.out.splitlines()
        self.assertTrue(any(" validator_entrypoint " in line for line in lines), lines)
        self.assertEqual(last, "Static gate: HARD FAIL (exit 2), 85.51/100")

    def test_lines_and_json_exclude_each_other(self):
        for argv in (["migrate", "scan", FIXTURES], [FIXTURES / "complete"]):
            self.assertEqual(run(*argv, "--lines", "--json").code, 3)


if __name__ == "__main__":
    unittest.main()
