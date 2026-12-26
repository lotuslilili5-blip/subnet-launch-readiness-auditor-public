"""Values that change without an error (auditor.migrate.notes): shown, never counted as findings."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from auditor.migrate.report import to_dict, to_markdown, verify_to_dict, verify_to_markdown
from auditor.migrate.rules import ZERO_ACCOUNT
from auditor.migrate.verify import verify_repo

from tests.test_migrate_scan import pairs, scan

PIN = {"requirements.txt": "bittensor>=11.3.16,<11.4\n"}


def notes(result):
    return [(note.kind, note.path, note.line) for note in result.notes]


class VersionKeyTests(unittest.TestCase):
    def test_weights_without_a_version_key(self) -> None:
        result = scan(
            {
                "a.py": (
                    "import bittensor as bt\n"
                    "from bittensor.intents import CommitWeights\n"
                    "bt.SetWeights(netuid=1, uids=[0], weights=[1.0])\n"
                    "bt.SetWeights(1, [0], [1.0], 0, key)\n"
                    "bt.SetWeights(netuid=1, uids=[0], weights=[1.0], version_key=key)\n"
                    "bt.SetWeights(**options)\n"
                    "CommitWeights(netuid=1, uids=[0], weights=[1.0])\n"
                    "bt.set_weights(1, {0: 1.0}, wallet='w')\n"
                ),
                **PIN,
            }
        )
        self.assertEqual(pairs(result), [])
        self.assertEqual(
            notes(result),
            [("set-weights-version-key", "a.py", line) for line in (3, 7, 8)],
        )
        self.assertIn("10005000", result.notes[0].message)
        self.assertIn("WeightsVersionKey", result.notes[0].message)
        self.assertIn("reports success", result.notes[0].message)  # commit-reveal: the loss is silent
        self.assertEqual(result.exit_code, 0)

    def test_code_that_reads_the_key_elsewhere_is_still_shown_once_per_call(self) -> None:
        result = scan({"a.py": "import bittensor\nfor n in nets:\n    c.execute(bittensor.SetWeights(n, u, w), k)\n", **PIN})
        self.assertEqual(notes(result), [("set-weights-version-key", "a.py", 3)])


class SellEverywhereTests(unittest.TestCase):
    def test_unstake_all_sells_on_every_subnet(self) -> None:
        code = (
            "import bittensor as bt\n"
            "c.execute(bt.UnstakeAll(hotkey_ss58=hk), wallet)\n"
            "c.execute(bt.RemoveStake(hotkey_ss58=hk, netuid=1, amount_alpha='all'), wallet)\n"
        )
        result = scan({"a.py": code, **PIN})
        self.assertEqual(notes(result), [("sells-everywhere", "a.py", 2)])
        self.assertIn("every subnet", result.notes[0].message)
        self.assertIn("RemoveStake", result.notes[0].message)
        self.assertEqual(result.exit_code, 0)


class ZeroOwnerTests(unittest.TestCase):
    def test_owner_lookup(self) -> None:
        code = "import bittensor as bt\nsub = bt.Subtensor()\nowner = sub.neurons.hotkey_owner(hk)\n"
        result = scan({"a.py": code, "b.py": code + f"if owner == '{ZERO_ACCOUNT}':\n    pass\n", **PIN})
        self.assertEqual(pairs(result), [])
        self.assertEqual(notes(result), [("zero-owner", "a.py", 3)])  # b.py already knows the address
        self.assertIn(ZERO_ACCOUNT, result.notes[0].message)
        self.assertIn("None", result.notes[0].message)


class UndeclaredPackageTests(unittest.TestCase):
    def test_packages_that_only_bittensor_10_installed(self) -> None:
        result = scan(
            {
                "neurons/miner.py": "import bittensor as bt\nimport numpy as np\nfrom fastapi import FastAPI\n",
                "neurons/validator.py": "import numpy\nimport aiohttp\nimport yaml\nfrom Crypto.Hash import keccak\nimport msgpack_numpy\n",
                "tests/test_a.py": "import netaddr\n",
                "requirements.txt": "bittensor>=11.3.16,<11.4\naiohttp>=3\n",
            }
        )
        self.assertEqual(
            notes(result),
            [
                ("undeclared-package", "neurons/miner.py", 2),
                ("undeclared-package", "neurons/miner.py", 3),
                ("undeclared-package", "neurons/validator.py", 5),
            ],
        )
        self.assertIn("msgpack-numpy-opentensor (imported as msgpack_numpy)", result.notes[2].message)
        self.assertEqual(result.exit_code, 0)

    def test_a_declared_package_that_brings_it_counts(self) -> None:
        code = "import bittensor\nimport starlette\nimport numpy\nimport uvicorn\n"
        result = scan({"a.py": code, "requirements.txt": "bittensor>=11.3.16,<11.4\nfastapi\npandas==2.3\n"})
        self.assertEqual(notes(result), [("undeclared-package", "a.py", 4)])

    def test_nothing_is_said_without_a_bittensor_requirement(self) -> None:
        # with no dependency file, or none that names bittensor, what is declared is unknown
        self.assertEqual(notes(scan({"a.py": "import bittensor as bt\nimport numpy\n"})), [])
        self.assertEqual(notes(scan({"a.py": "import numpy\n", "requirements.txt": "rich\n"})), [])

    def test_an_import_that_may_fail_or_never_runs_is_left_out(self) -> None:
        code = (
            "import bittensor\n"
            "from typing import TYPE_CHECKING\n"
            "try:\n    import numpy\nexcept ImportError:\n    numpy = None\n"
            "if TYPE_CHECKING:\n    from fastapi import FastAPI\n"
            "try:\n    import requests\nexcept ValueError:\n    pass\n"
            "def late():\n    import uvicorn\n"
            "from . import netaddr\n"
        )
        self.assertEqual(
            notes(scan({"pkg/a.py": code, **PIN})),
            [("undeclared-package", "pkg/a.py", 10), ("undeclared-package", "pkg/a.py", 14)],
        )

    def test_a_local_module_of_the_same_name_is_not_a_package(self) -> None:
        result = scan({"retry.py": "X = 1\n", "a.py": "import bittensor\nimport retry\n", **PIN})
        self.assertEqual(notes(result), [])


class ReportTests(unittest.TestCase):
    def test_notes_are_in_both_scan_reports_and_change_no_number(self) -> None:
        code = "import bittensor as bt\nbt.SetWeights(netuid=1, uids=[0], weights=[1.0])\n"
        result = scan({"a.py": code, **PIN})
        data = to_dict(result)
        self.assertEqual(data["summary"]["findings"], 0)
        self.assertEqual(data["exit_code"], 0)
        self.assertEqual(
            [(n["kind"], n["path"], n["line"]) for n in data["notes"]], [("set-weights-version-key", "a.py", 2)]
        )
        text = to_markdown(result)
        self.assertIn("## Also check", text)
        self.assertIn("`a.py:2`", text.split("## Also check", 1)[1])
        clean = scan({"a.py": "import bittensor as bt\nbt.Subtensor()\n", **PIN})
        self.assertNotIn("Also check", to_markdown(clean))
        self.assertEqual(to_dict(clean)["notes"], [])

    def test_verify_shows_them_too(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.py").write_text("import bittensor as bt\nbt.SetWeights(netuid=1, uids=[0], weights=[1.0])\n")
            (root / "requirements.txt").write_text(PIN["requirements.txt"])
            result = verify_repo(root)
        self.assertEqual(result.exit_code, 0)
        self.assertIn("## Also check", verify_to_markdown(result))
        self.assertEqual([n["kind"] for n in json.loads(json.dumps(verify_to_dict(result)))["notes"]],
                         ["set-weights-version-key"])


if __name__ == "__main__":
    unittest.main()
