"""tools/newest_sdk.py: which release of bittensor is the newest, and whether the adapter allows it."""

import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("newest_sdk", ROOT / "tools" / "newest_sdk.py")
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)


class NewestTests(unittest.TestCase):
    def newest(self, *versions, yanked=()):
        return tool.newest({one: [{"yanked": one in yanked}] for one in versions} | {"99.0.0": []})

    def test_numbers_are_compared_as_numbers(self):
        self.assertEqual(self.newest("11.3.16", "11.3.9", "11.3.17", "10.5.0"), ("11.3.17", "11.3.17"))

    def test_what_nobody_can_install_does_not_count(self):
        found = self.newest("11.3.16", "11.3.18", "11.4.0rc1", yanked=("11.3.18",))
        self.assertEqual(found, ("11.3.16", "11.3.16"))

    def test_a_release_that_the_adapter_does_not_allow_is_seen(self):
        self.assertEqual(self.newest("11.3.16", "11.4.0"), ("11.3.16", "11.4.0"))


if __name__ == "__main__":
    unittest.main()
