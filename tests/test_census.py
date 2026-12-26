"""The census: what it counts, and that its report names nobody."""

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from auditor.chain import read_subnet
from tests.fake_chain import Chain

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("census", ROOT / "examples" / "census" / "census.py")
census = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(census)

OLD = "import bittensor as bt\n\nbt.logging.info(bt.Subtensor().get_current_block())\n"


def subnet(netuid, **more):
    return read_subnet(Chain(netuid, **more), netuid)


class CensusTests(unittest.TestCase):
    def folder(self, files):
        kept = tempfile.TemporaryDirectory()
        self.addCleanup(kept.cleanup)
        source = Path(kept.name) / "source"
        source.mkdir()
        for name, text in files.items():
            (source / name).parent.mkdir(exist_ok=True)
            (source / name).write_text(text, encoding="utf-8")
        return source

    def row(self, files, *netuids):
        source = self.folder(files)
        with mock.patch.object(census, "cloned_repo") as cloned:
            cloned.return_value.__enter__.return_value = source
            return census.one_repository("https://github.com/someone/secret-name", list(netuids))

    def test_one_repository(self):
        row = self.row({"main.py": OLD, "requirements.txt": "bittensor==10.5.0\n"}, subnet(7))
        self.assertIsNone(row["error"])
        self.assertEqual((row["findings"], row["logging"], row["left"]), (3, 1, 0))
        self.assertTrue(row["uses"] and row["declares"])
        self.assertEqual(row["takes"], "10")
        moved = self.row({"requirements.txt": "bittensor>=11.3\n"}, subnet(7))
        self.assertEqual(moved["takes"], "11")
        self.assertFalse(self.row({"main.go": "package main\n"}, subnet(7))["uses"])

    def test_which_version_the_requirements_take(self):
        for lines, takes in {
            ("bittensor==9.0.0",): "10",  # neither 10.5.0 nor 11.3.16, and still older than 11
            ("bittensor==11.2.0",): "11",  # neither, and still 11
            ("bittensor>=10,<11", "bittensor==10.5.0"): "10",
            ("bittensor>=10",): "both",
            ("bittensor",): "both",
            ("bittensor==10.5.0", "bittensor>=11.3"): "both",  # one program moved, one did not
            (): "",
        }.items():
            files = {f"part{number}/requirements.txt": line + "\n" for number, line in enumerate(lines)}
            with self.subTest(lines):
                self.assertEqual(self.row(files | {"main.py": OLD}, subnet(7))["takes"], takes)
        rows = [{"declares": True, "takes": one} for one in ("10", "10", "11", "both")]
        self.assertEqual(census.by_version(rows), {"only_10": 2, "only_11": 1, "either_or_mixed": 1})

    def test_a_fault_of_the_tool_is_told_from_a_repository_that_is_not_there(self):
        with mock.patch.object(census, "cloned_repo", side_effect=census.AuditError("git clone failed")):
            self.assertEqual(census.one_repository("u", [subnet(7)])["error"], census.UNREADABLE)
        with mock.patch.object(census, "read", side_effect=ValueError("oh")):
            row = self.row({"a.py": ""}, subnet(7))
        self.assertEqual(row["error"], "tool: ValueError: oh")
        totals = census.totals([subnet(7)], [row])
        self.assertEqual(
            (totals["tool_failed"], totals["cannot_be_read"], totals["with_bittensor"]), (1, 0, 0)
        )

    def test_the_report_names_nobody(self):
        found = [subnet(7777, version_key=5), subnet(8)]
        rows = [self.row({"main.py": OLD, "requirements.txt": "bittensor==10.5.0\n"}, found[0])]
        report = {"date": "2026-01-01", "block": 5, "runtime": 602, "totals": census.totals(found, rows)}
        for text in (census.to_markdown(report), json.dumps(report)):
            self.assertNotIn("secret-name", text)
            self.assertNotIn("7777", text)
        self.assertIn(
            "| Of these: bittensor 11 breaks something | 1 of 1 (100%) |", census.to_markdown(report)
        )

    def test_the_published_report(self):
        report = json.loads(census.REPORT.read_text(encoding="utf-8"))
        self.assertEqual(
            census.REPORT.with_suffix(".md").read_text(encoding="utf-8"), census.to_markdown(report)
        )
        self.assertEqual(set(report), {"schema", "date", "block", "runtime", "totals"})
        groups = [report["totals"][name] for name in ("only_10", "only_11", "either_or_mixed")]
        self.assertEqual(sum(groups), report["totals"]["declare_a_version"])
        self.assertEqual((report["totals"]["tool_failed"], report["totals"]["broken_files"]), (0, 0))


if __name__ == "__main__":
    unittest.main()
