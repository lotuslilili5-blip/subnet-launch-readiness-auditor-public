"""Values of configuration files, by their path."""

import unittest

from auditor.update.config import config_facts, is_config
from auditor.update.facts import CODE


def read(text: str, name: str) -> dict[str, tuple[str, int]]:
    return {one.what: (one.value, one.line) for one in config_facts(text, name) if one.topic != CODE}


class ConfigTests(unittest.TestCase):
    def test_yaml(self):
        text = (
            "# rules\nmolecules:\n  filters:\n    min_atoms: 20  # few\n    label: 'a: b'\n  text: |\n    not: this\n"
            "lanes:\n  - name: a\n    share: 0.5\n  - name: b\n    share: 0.25\nhosts:\n- one\n- two\nend: true\n"
        )
        self.assertEqual(
            read(text, "c.yaml"),
            {
                "molecules.filters.min_atoms": ("20", 4),
                "molecules.filters.label": ("a: b", 5),
                "lanes[a].name": ("a", 9),
                "lanes[a].share": ("0.5", 10),
                "lanes[b].name": ("b", 11),
                "lanes[b].share": ("0.25", 12),
                "hosts[]": ("two", 15),
                "end": ("true", 16),
            },
        )

    def test_entries_that_are_settings_go_by_their_name(self):
        text = "environment:\n  - CAP=3\n  - 'URL=http://x/?a=b'\n  - PLAIN\n"
        self.assertEqual(
            read(text, "compose.yml"),
            {
                "environment.CAP": ("3", 2),
                "environment.URL": ("http://x/?a=b", 3),
                "environment[]": ("PLAIN", 4),
            },
        )

    def test_toml_json_and_env(self):
        self.assertEqual(
            read('top = 1\n[lane.c]\nfrom_block = 95 # era\n[[miners]]\nshare = "0.1"\n', "chain.toml"),
            {"top": ("1", 1), "lane.c.from_block": ("95", 3), "miners[].share": ("0.1", 5)},
        )
        self.assertEqual(
            read('{"pool": {"cap": 3},\n "seats": [{"id": "x", "on": false}]}', "a.json"),
            {"pool.cap": ("3", 1), "seats[x].id": ("x", 2), "seats[x].on": ("false", 2)},
        )
        self.assertEqual(
            read("A=1\n# B=2\nexport C='x y'\nD=\n", ".env.example"), {"A": ("1", 1), "C": ("x y", 3)}
        )

    def test_what_is_a_configuration(self):
        for name in ("a/config.yaml", "chain.toml", "x.json", ".env.validator.example"):
            self.assertTrue(is_config(name), name)
        for name in ("package.json", "pyproject.toml", "a.py", "deno.lock.json"):
            self.assertFalse(is_config(name), name)

    def test_a_file_that_cannot_be_read_says_so(self):
        with self.assertRaises(ValueError):
            config_facts("{", "a.json")


if __name__ == "__main__":
    unittest.main()
