"""The chain proof asks for everything, and its committed report is about the shipped adapter files.

The proof itself needs both SDKs and a chain, so it runs in its own workflow (chain-proof.yml).
"""

from __future__ import annotations

import importlib
import json
import re
import sys
import unittest
from collections import Counter
from pathlib import Path
from types import ModuleType

from auditor.migrate import adapter
from auditor.migrate.adapter import probes
from auditor.migrate.deps import V10, V11

ROOT = Path(__file__).resolve().parents[1]
FOLDER = ROOT / "examples" / "chain-proof"
REPORT = json.loads((ROOT / "demo-reports" / "chain-proof.json").read_text(encoding="utf-8"))
AGREES = ("same", "same error, other words", "known difference")


def script(name: str) -> ModuleType:
    sys.path.insert(0, str(FOLDER))
    try:
        return importlib.import_module(name)
    finally:
        sys.path.remove(str(FOLDER))


class RawReadsTests(unittest.TestCase):
    def test_a_constant_and_a_storage_item_of_the_same_name_are_both_asked(self) -> None:
        chain = {
            "block": 9,
            "blocks": [8],
            "constants": ["Proxy.Limit", "Proxy.Deposit"],
            "items": {"Proxy.Limit": ["scale_info::0"]},
            "roots": ["scale_info::0"],
            "types": [{"id": 0, "type": {"def": {"primitive": "u8"}}}],
            "names": {"0": "u8"},
        }
        asked, groups = script("raw").questions(chain, None)
        self.assertEqual(
            Counter(groups.values()),
            {
                "every constant": 2,
                "every storage item": 1,
                "whole blocks": 1,
                "every type, 8 random values each": 1,
            },
        )
        self.assertEqual(asked["constants"], ["Proxy.Limit", "Proxy.Deposit"])


class ChainProofReportTests(unittest.TestCase):
    def test_it_is_about_the_files_that_are_shipped(self) -> None:
        self.assertEqual(REPORT["adapter"], {name: adapter.sha256(name) for name in adapter.FILES})
        self.assertEqual([REPORT["sdks"][side]["bittensor"] for side in ("v10", "v11")], [V10, V11])

    def test_everything_was_compared_and_nothing_was_different(self) -> None:
        self.assertEqual((REPORT["counts"]["different"], REPORT["counts"]["not compared"]), (0, 0))
        self.assertEqual(REPORT["total"], sum(REPORT["counts"][status] for status in AGREES))
        self.assertEqual(
            {group["part"] for group in REPORT["groups"]}, {"reads", "raw", "writes", "subnet", "messages"}
        )
        for group in REPORT["groups"]:
            with self.subTest(group=group["group"]):
                self.assertEqual(len(group["same"]) + len(group["other"]), sum(group["counts"].values()))
                for row in group["other"]:
                    self.assertIn(row["status"], AGREES)

    def test_it_answers_every_question_of_today(self) -> None:
        asked = {name for group in REPORT["groups"] for name in group["same"]}
        asked |= {row["name"] for group in REPORT["groups"] for row in group["other"]}
        for row in {*probes.READS, *probes.PLAIN, *probes.WITH_CLIENT, *probes.OBJECTS, *probes.PASSWORDS}:
            self.assertIn(row, asked)

    def test_the_readable_report_is_made_from_the_same_run(self) -> None:
        text = (ROOT / "demo-reports" / "chain-proof.md").read_text(encoding="utf-8")
        self.assertEqual(text, script("run").to_markdown(REPORT))
        self.assertIn("**Result: THE SAME.**", text)

    def test_the_image_is_the_one_in_the_script(self) -> None:
        source = (FOLDER / "run.py").read_text(encoding="utf-8")
        self.assertIn(REPORT["chain"]["image"].partition("@")[2], source)


class ChainProofGuideTests(unittest.TestCase):
    TEXT = (FOLDER / "README.md").read_text(encoding="utf-8")

    def test_every_script_is_named_and_there(self) -> None:
        for name in re.findall(r"\]\((\w+\.py)\)", self.TEXT):
            self.assertTrue((FOLDER / name).is_file(), name)
        for path in FOLDER.glob("*.py"):
            if path.name not in ("common.py", "run.py"):
                self.assertIn(f"({path.name})", self.TEXT)


if __name__ == "__main__":
    unittest.main()
