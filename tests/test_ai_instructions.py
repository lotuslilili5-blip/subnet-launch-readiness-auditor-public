"""docs/bittensor-11-for-ai-tools.md: a model will believe it, so every name in it is looked up."""

import re
import unittest
from pathlib import Path

from auditor.migrate.lookup import look_up
from auditor.migrate.scan import load_sdk, scan_source

TEXT = (Path(__file__).parents[1] / "docs" / "bittensor-11-for-ai-tools.md").read_text(encoding="utf-8")
SDK = load_sdk()


def there(name: str) -> tuple[bool, bool]:
    """Whether bittensor 10 and bittensor 11 have it."""
    answer = look_up(SDK, name)
    return answer.in_10 is not None, answer.in_11 is not None


class InstructionsTests(unittest.TestCase):
    def test_the_code_is_right_for_bittensor_11(self) -> None:
        code = "\n".join(re.findall(r"```python\n(.*?)```", TEXT, re.S))
        inline = [one for one in re.findall(r"`(bittensor\.\w+\([^`]*\))`", TEXT)]
        self.assertTrue(code and inline)
        for one in (code, *(f"import bittensor\nhotkey = ''\n{one}\n" for one in inline)):
            with self.subTest(one):
                found = scan_source(SDK, "a.py", one)
                self.assertEqual((found.findings, found.unchecked), ((), ()))
        for right, wrong in (("subnets.metagraph", "metagraph"), ("version_key", "key")):
            self.assertTrue(scan_source(SDK, "a.py", code.replace(right, wrong)).findings, wrong)
        for name in ("MetagraphNeuron.hotkey", "MetagraphNeuron.total_stake", "ExtrinsicResult.raise_for_failure"):
            self.assertTrue(there(f"bittensor.{name}")[1], name)

    def test_the_table(self) -> None:
        rows = re.findall(r"^\| (`bittensor.*?) \| (.*) \|$", TEXT, re.M)
        self.assertGreater(len(rows), 10)
        for old, new in rows:
            for name in re.findall(r"`(bittensor[\w.]+)`", old):
                self.assertEqual((name, there(name)), (name, (True, False)))
            for name in re.findall(r"`(bittensor[\w.]+)`", new):
                self.assertEqual((name, there(name)[1]), (name, True))


if __name__ == "__main__":
    unittest.main()
