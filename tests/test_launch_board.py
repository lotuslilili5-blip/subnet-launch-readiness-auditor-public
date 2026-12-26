"""The proof of the launch board: what its small validators send, what counts as right, what its reports say.

The proof itself needs the official local chain, so it has a workflow of its own (launch-board.yml).
"""

from __future__ import annotations

import importlib.util
import json
import sys
import unittest
from pathlib import Path

from auditor.chain import read_subnet
from auditor.launch import LOOK, OK, STOP, join
from tests.fake_chain import Chain

ROOT = Path(__file__).resolve().parents[1]
FOLDER = ROOT / "examples" / "launch-board"
WORKFLOW = (ROOT / ".github" / "workflows" / "launch-board.yml").read_text(encoding="utf-8")
REPORT = json.loads((ROOT / "demo-reports" / "launch-board.json").read_text(encoding="utf-8"))
CHECK = json.loads((ROOT / "demo-reports" / "board-check.json").read_text(encoding="utf-8"))


def script():
    spec = importlib.util.spec_from_file_location("launch_board_run", FOLDER / "run.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["launch_board_run"] = module
    spec.loader.exec_module(module)
    return module


proof = script()


class ProofTests(unittest.TestCase):
    def test_the_board_foretells_what_the_chain_did(self) -> None:
        """The same words as in the stored proof, from the code as it is now."""
        for asked, counted in proof.COUNTED.items():
            subnet = read_subnet(Chain(version_key=asked), 7)
            for name in proof.PROGRAMS:
                points = [one for one in join(FOLDER / name, subnet).points if one.id == "version-key"]
                self.assertEqual(
                    [one.state for one in points], [OK if counted[name] else STOP], (asked, name)
                )

    def test_the_stored_report_covers_every_case(self) -> None:
        rows = {(one["asked"], one["way"], one["validator"]) for one in REPORT["rows"]}
        every = {(a, w, p) for a in proof.COUNTED for w in proof.WAYS.values() for p in proof.PROGRAMS}
        self.assertEqual(rows, every)
        self.assertEqual((REPORT["schema"], REPORT["right"], REPORT["cases"]), (proof.SCHEMA, 16, 16))
        self.assertTrue(
            all(one["counted"] is proof.COUNTED[one["asked"]][one["validator"]] for one in REPORT["rows"])
        )
        self.assertEqual(REPORT["lost_in_silence"], len(proof.silent(REPORT["rows"])))
        self.assertEqual({one["way"] for one in proof.silent(REPORT["rows"])}, {"commit and reveal"})

    def test_what_counts_as_right(self) -> None:
        for row in REPORT["rows"]:
            sealed, foretold = row["way"] == "commit and reveal", row["board"] == OK
            case = (foretold, row["told"], row["counted"], row["counted"], sealed)
            self.assertTrue(proof.right(*case), row)
        self.assertTrue(proof.right(False, True, False, False, True))
        self.assertFalse(proof.right(False, False, False, False, True), "the commit itself was refused")
        self.assertFalse(proof.right(True, True, False, True, True), "lost against the board's word")
        self.assertFalse(proof.right(None, True, True, True, False), "the board did not know")

    def test_the_page_is_made_from_the_report(self) -> None:
        page = (ROOT / "demo-reports" / "launch-board.md").read_text(encoding="utf-8")
        self.assertEqual(page, proof.to_markdown(REPORT))

    def test_a_wrong_case_is_shown(self) -> None:
        row = {**REPORT["rows"][0], "right": False, "board": LOOK}
        self.assertIn("NOT AS EXPECTED", proof.to_markdown({**REPORT, "rows": [row]}))

    def test_the_reading_of_the_main_network(self) -> None:
        self.assertEqual((CHECK["schema"], CHECK["different"]), ("slra-board-check/1", []))
        self.assertGreater(CHECK["subnets"], 100)
        self.assertEqual(CHECK["bittensor"], "11.3.16")

    def test_the_workflow(self) -> None:
        self.assertIn("examples/launch-board/run.py --docker", WORKFLOW)
        self.assertIn("bittensor==11.3.16", WORKFLOW)
        self.assertNotIn("secrets.", WORKFLOW)
        self.assertRegex(WORKFLOW, r"(?m)^permissions:\n  contents: read$")


if __name__ == "__main__":
    unittest.main()
