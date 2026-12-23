"""Tier-A rewrites of one file, proven by compiling and rescanning the result. Offline."""

import collections
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from auditor.migrate import rewrite
from auditor.migrate.rewrite import (
    IMPORT_IN_USE,
    IMPORT_SHARED,
    EARLY_USE,
    LOGGER_TAKEN,
    LOGGING_TAKEN,
    NAME_ONLY,
    NOT_UTF8,
    PIN_CONTINUED,
    PIN_FORMAT,
    PIN_HASHED,
    PIN_LOCK,
    STAR_IMPORT,
    plan_file,
    plan_pins,
)
from auditor.migrate.scan import load_sdk, scan_repo, scan_source

SDK = load_sdk()
LOGGER = "logger = logging.getLogger(__name__)"


def plan(src, rel="pkg/m.py"):
    data = src if isinstance(src, bytes) else src.encode("utf-8")
    return plan_file(SDK, rel, data)


def text(result):
    return None if result.updated is None else result.updated.decode("utf-8")


def reasons(result):
    return {(finding.rule, reason) for finding, reason in result.declined}


def keys(findings):
    return collections.Counter((finding.rule, finding.message) for finding in findings)


class RewriteTests(unittest.TestCase):
    def test_log_calls_use_a_module_logger(self):
        result = plan(
            '"""Doc."""\nimport bittensor as bt\n\n\ndef f(x):\n'
            '    bt.logging.info(f"got {x}")\n    bt.logging.trace("t")\n'
            '    bt.logging.success("s", exc_info=True)\n'
        )
        self.assertEqual(
            text(result),
            '"""Doc."""\nimport bittensor as bt\nimport logging\n\n' + LOGGER + "\n\n\ndef f(x):\n"
            '    logger.info(f"got {x}")\n    logger.debug("t")\n'
            '    logger.info("s", exc_info=True)\n',
        )
        self.assertEqual(result.added, ("import logging", LOGGER))
        self.assertEqual(result.declined, ())
        self.assertEqual(
            [(c.rule, c.line, c.old, c.new, c.note) for c in result.changes],
            [
                ("A-LOG-CALL", 6, 'bt.logging.info(f"got {x}")', 'logger.info(f"got {x}")', ""),
                ("A-LOG-LEVEL", 7, 'bt.logging.trace("t")', 'logger.debug("t")', "level changed: trace -> debug"),
                ("A-LOG-LEVEL", 8, 'bt.logging.success("s", exc_info=True)', 'logger.info("s", exc_info=True)',
                 "level changed: success -> info"),
            ],
        )

    def test_existing_import_and_logger_are_reused(self):
        result = plan('import logging\nimport bittensor as bt\n\nbt.logging.info("x")\n')
        self.assertEqual(text(result), 'import logging\nimport bittensor as bt\n\n' + LOGGER + '\n\nlogger.info("x")\n')
        self.assertEqual(result.added, (LOGGER,))
        result = plan(
            'import logging\nimport bittensor as bt\n\n' + LOGGER + '\n\n\ndef f():\n    bt.logging.info("x")\n'
        )
        self.assertEqual(
            text(result), 'import logging\nimport bittensor as bt\n\n' + LOGGER + '\n\n\ndef f():\n    logger.info("x")\n'
        )
        self.assertEqual(result.added, ())

    def test_taken_names_leave_the_file(self):
        cases = {
            LOGGER_TAKEN: 'import bittensor as bt\n\n\ndef f(logger):\n    bt.logging.info("x")\n',
            LOGGING_TAKEN: 'import bittensor as bt\n\nlogging = None\n\n\ndef f():\n    bt.logging.info("x")\n',
            STAR_IMPORT: 'import bittensor as bt\nfrom os import *\n\n\ndef f():\n    bt.logging.info("x")\n',
        }
        for reason, src in cases.items():
            with self.subTest(reason=reason):
                result = plan(src)
                self.assertIsNone(result.updated)
                self.assertEqual(reasons(result), {("A-LOG-CALL", reason)})

    def test_bittensor_logging_import_is_replaced(self):
        result = plan('import os\nfrom bittensor import logging\n\nlogging.info("a")\n')
        self.assertEqual(text(result), 'import os\nimport logging\n\n' + LOGGER + '\n\nlogger.info("a")\n')
        self.assertEqual({finding.rule for finding in result.applied}, {"A-LOG-IMPORT", "A-LOG-CALL"})

    def test_aliased_import_with_other_uses_keeps_the_import(self):
        src = (
            "from bittensor.utils.btlogging import logging as bt_logging\n"
            'bt_logging.info("a")\nbt_logging.set_debug(True)\n'
        )
        result = plan(src)
        self.assertEqual(
            text(result),
            "from bittensor.utils.btlogging import logging as bt_logging\nimport logging\n\n" + LOGGER + "\n"
            'logger.info("a")\nbt_logging.set_debug(True)\n',
        )
        self.assertEqual(reasons(result), {("A-LOG-IMPORT", IMPORT_IN_USE)})
        after = scan_source(SDK, "pkg/m.py", text(result)).findings
        self.assertEqual(sorted(finding.rule for finding in after), ["A-LOG-IMPORT", "B-LOG-CONFIG"])

    def test_unaliased_logging_import_with_other_uses_leaves_the_file(self):
        result = plan('from bittensor import logging\nlogging.info("a")\nlogging.set_debug(True)\n')
        self.assertIsNone(result.updated)
        self.assertEqual(reasons(result), {("A-LOG-IMPORT", IMPORT_IN_USE), ("A-LOG-CALL", IMPORT_IN_USE)})

    def test_dotted_import_is_kept(self):
        result = plan('import bittensor.logging\nbittensor.logging.info("a")\n')
        self.assertEqual(
            text(result), "import bittensor.logging\nimport logging\n\n" + LOGGER + '\nlogger.info("a")\n'
        )
        self.assertEqual(reasons(result), {("A-LOG-IMPORT", IMPORT_SHARED)})

    def test_get_current_block_needs_a_certain_client(self):
        result = plan(
            'import bittensor as bt\n\nsub = bt.Subtensor("finney")\nnow = sub.get_current_block()\n\n'
            "def g(subtensor):\n    return subtensor.get_current_block()\n"
        )
        self.assertEqual(
            text(result),
            'import bittensor as bt\n\nsub = bt.Subtensor("finney")\nnow = sub.block\n\n'
            "def g(subtensor):\n    return subtensor.get_current_block()\n",
        )
        self.assertEqual(reasons(result), {("A-BLOCK", NAME_ONLY)})
        self.assertEqual([(c.line, c.old, c.new) for c in result.changes], [(4, "sub.get_current_block()", "sub.block")])

    def test_crlf_and_non_ascii(self):
        result = plan('import bittensor as bt\r\n\r\nx = "ü"; bt.logging.info("é")\r\n')
        self.assertEqual(
            text(result),
            'import bittensor as bt\r\nimport logging\r\n\r\n' + LOGGER + '\r\n\r\nx = "ü"; logger.info("é")\r\n',
        )
        self.assertIsNone(re.search(rb"(?<!\r)\n", result.updated))

    def test_bom_is_kept(self):
        result = plan(b'\xef\xbb\xbfimport bittensor as bt\nbt.logging.info("x")\n')
        self.assertTrue(result.updated.startswith(b"\xef\xbb\xbfimport bittensor as bt\nimport logging\n"))

    def test_non_utf8_file_is_left_alone(self):
        result = plan(b'import bittensor as bt\nbt.logging.info("\xff")\n')
        self.assertIsNone(result.updated)
        self.assertEqual(reasons(result), {("A-LOG-CALL", NOT_UTF8)})

    def test_import_time_call_before_the_logger(self):
        result = plan('import bittensor as bt; bt.logging.info("x")\n')
        self.assertIsNone(result.updated)
        self.assertEqual(reasons(result), {("A-LOG-CALL", EARLY_USE)})

    def test_decorator_calls_run_at_import_time(self):
        result = plan('import bittensor as bt; deco = bt.logging.info("x")\n\n\n@deco\ndef f():\n    pass\n')
        self.assertEqual(reasons(result), {("A-LOG-CALL", EARLY_USE)})

    def test_logger_goes_above_a_decorated_first_statement(self):
        src = '# header\n@decorate\nclass A:\n    pass\n\n\nimport bittensor as bt\nbt.logging.info("x")\n'
        result = plan(src)
        self.assertEqual(
            text(result),
            "# header\nimport logging\n" + LOGGER + "\n\n" + src[len("# header\n"):].replace("bt.logging", "logger"),
        )

    def test_failed_check_leaves_the_file(self):
        with patch.object(rewrite, "compile", side_effect=SyntaxError("boom"), create=True):
            result = plan('import bittensor as bt\n\n\ndef f():\n    bt.logging.info("x")\n')
        self.assertIsNone(result.updated)
        self.assertTrue(result.declined)
        for _finding, reason in result.declined:
            self.assertTrue(reason.startswith("the rewritten file failed the safety check (does not compile"), reason)

    def test_other_findings_survive(self):
        src = (
            'import bittensor as bt\n\nsub = bt.Subtensor("finney")\n\n\ndef f():\n'
            '    bt.logging.info("x")\n    w = bt.MockWallet()\n    return sub.metagraph(1), w\n'
        )
        before = scan_source(SDK, "pkg/m.py", src).findings
        result = plan(src)
        after = scan_source(SDK, "pkg/m.py", text(result)).findings
        self.assertEqual(keys(after), keys(before) - keys(result.applied))
        self.assertEqual({finding.rule for finding in after}, {"B-UNKNOWN", "B-SUBTENSOR"})
        again = plan(result.updated)
        self.assertIsNone(again.updated)
        self.assertEqual(again.applied, ())

    def test_a_file_without_tier_a_findings_is_untouched(self):
        result = plan("import bittensor as bt\nw = bt.MockWallet()\n")
        self.assertIsNone(result.updated)
        self.assertEqual((result.applied, result.declined), ((), ()))


def pin_plan(rel, src):
    """plan_pins on one file, with the A-DEP-PIN findings a real scan reports for it."""
    data = src.encode("utf-8")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp, rel)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        findings = [f for f in scan_repo(Path(tmp)).findings if f.rule == "A-DEP-PIN" and f.path == rel]
    return plan_pins(rel, data, findings), findings


class PinRewriteTests(unittest.TestCase):
    def test_requirements_pin_keeps_name_extras_marker_and_comment(self):
        cases = {
            "numpy==1.26\nbittensor==10.3.0  # sdk\n": "numpy==1.26\nbittensor>=11.3.16,<11.4  # sdk\n",
            "bittensor[torch]==10.5.0 ; python_version >= '3.10'\n":
                "bittensor[torch]>=11.3.16,<11.4 ; python_version >= '3.10'\n",
            "numpy==1.26\r\nBittensor == 10.3.0\r\n": "numpy==1.26\r\nBittensor >=11.3.16,<11.4\r\n",
            "bittensor (==10.3.0)\n": "bittensor (>=11.3.16,<11.4)\n",
        }
        for src, expected in cases.items():
            with self.subTest(src=src):
                result, findings = pin_plan("requirements.txt", src)
                self.assertEqual(len(findings), 1)
                self.assertEqual(text(result), expected)
                self.assertEqual(result.applied, tuple(findings))
                self.assertEqual(result.declined, ())

    def test_pyproject_requirement_string_is_rewritten(self):
        src = '[project]\nname = "x"\ndependencies = [\n    "bittensor==10.4.0",\n    "numpy",\n]\n'
        result, _findings = pin_plan("pyproject.toml", src)
        self.assertEqual(text(result), src.replace('"bittensor==10.4.0"', '"bittensor>=11.3.16,<11.4"'))
        self.assertEqual(
            [(c.rule, c.line, c.old, c.new) for c in result.changes],
            [("A-DEP-PIN", 4, "bittensor==10.4.0", "bittensor>=11.3.16,<11.4")],
        )

    def test_pins_that_are_left_for_hand_work(self):
        digest = "0" * 64
        cases = [
            ("pyproject.toml", '[tool.poetry.dependencies]\npython = "^3.10"\nbittensor = "^9.9"\n', PIN_FORMAT),
            ("setup.py", 'from setuptools import setup\nsetup(install_requires=["bittensor==10.3.0"])\n', PIN_FORMAT),
            ("requirements.txt", f"bittensor==10.3.0 \\\n    --hash=sha256:{digest}\n", PIN_HASHED),
            ("requirements.txt", "#\n# This file is autogenerated by pip-compile with Python 3.11\n#\n"
                                 "bittensor==10.3.0\n", PIN_LOCK),
            ("requirements.txt", "bittensor==10.3.0 \\\n    --config-settings x=y\n", PIN_CONTINUED),
        ]
        for rel, src, reason in cases:
            with self.subTest(rel=rel, reason=reason):
                result, findings = pin_plan(rel, src)
                self.assertEqual(len(findings), 1)
                self.assertIsNone(result.updated)
                self.assertEqual(reasons(result), {("A-DEP-PIN", reason)})

    def test_no_pin_findings_leave_the_file(self):
        result = plan_pins("requirements.txt", b"bittensor>=11.1\n", [])
        self.assertIsNone(result.updated)
        self.assertEqual((result.applied, result.declined), ((), ()))


if __name__ == "__main__":
    unittest.main()
