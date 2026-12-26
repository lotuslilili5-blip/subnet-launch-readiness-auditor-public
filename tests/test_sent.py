"""Which version key a validator sends, read from its code (auditor/evaluate.py and auditor/sent.py)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from auditor.files import load_repo
from auditor.sent import CHAIN, LEFT_OUT, NUMBER, UNKNOWN, sent_keys


def sent(files: dict[str, str] | str) -> list[tuple]:
    files = {"validator.py": files} if isinstance(files, str) else files
    with tempfile.TemporaryDirectory() as folder:
        for name, text in files.items():
            path = Path(folder) / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        return [
            (one.kind, one.key, one.settings, one.mechanism) for one in sent_keys(load_repo(Path(folder)))
        ]


def number(key: int, *settings: str) -> list[tuple]:
    return [(NUMBER, key, settings, 0)]


CALL = "subtensor.set_weights(wallet=w, netuid=1, uids=u, weights=v, version_key={})\n"


class NumberTests(unittest.TestCase):
    def test_what_can_be_worked_out(self) -> None:
        for code, key in {
            "K = 7\n" + CALL.format("K"): 7,
            CALL.format("1000 * 2 + 1 * 38"): 2038,
            "K = 2**64 - 9\n" + CALL.format("K"): 2**64 - 9,
            "V = '1.2.3'\na = V.split('.')\nK = 1000*int(a[0]) + 10*int(a[1]) + int(a[2])\n"
            + CALL.format("K"): 1023,
            "V = '4.5.6'\nx, y, z = map(int, V.split('.'))\n" + CALL.format("100*x + 10*y + z"): 456,
        }.items():
            with self.subTest(code):
                self.assertEqual(sent(code), number(key))

    def test_the_template_s_own_way(self) -> None:
        """__version__ in the package, __spec_version__ beside it, spec_version in the base class."""
        package = "__version__ = '2.1.0'\nv = __version__.split('.')\n"
        package += "__spec_version__ = 1000*int(v[0]) + 10*int(v[1]) + int(v[2])\n"
        base = "import subnet\nfrom subnet import __spec_version__ as spec_version\n\n"
        base += "class Base:\n    spec_version: int = spec_version\n\n    def go(self):\n        "
        base += "self.subtensor.set_weights(netuid=1, version_key=self.spec_version)\n"
        self.assertEqual(sent({"subnet/__init__.py": package, "subnet/base.py": base}), number(2010))

    def test_a_default_that_a_setting_can_change(self) -> None:
        code = "import os\nK = int(os.environ.get('KEY', '12'))\n" + CALL.format("K")
        self.assertEqual(sent(code), number(12, "KEY"))
        self.assertEqual(sent("import os\nK = int(os.environ['KEY'])\n" + CALL.format("K"))[0][0], UNKNOWN)

    def test_an_argument_is_followed_to_its_callers(self) -> None:
        code = "def put(key):\n    subtensor.set_weights(netuid=1, version_key=key)\n\n\ndef go():\n    put({})\n"
        self.assertEqual(sent(code.format("30")), number(30))
        self.assertEqual(sent(code.format("key=31")), number(31))
        self.assertEqual(sent(code.format("read()"))[0][0], UNKNOWN)

    def test_a_default_counts_where_nothing_is_given(self) -> None:
        code = "K = 8\n\n\ndef put(w, key=K):\n    subtensor.set_weights(netuid=1, version_key=key)\n\n\nput({})\n"
        self.assertEqual(sent(code.format("w")), number(8))
        self.assertEqual(sent(code.format("w, 9")), number(9))
        for hidden in ("*all", "**all"):
            self.assertEqual(sent(code.format(hidden))[0][0], UNKNOWN)
        made = "class C:\n    def __init__(self, *, key: int = 6):\n        self.key = key\n\n    def go(self):\n"
        made += "        self.subtensor.set_weights(netuid=1, version_key=self.key)\n\n\nC().go()\n"
        self.assertEqual(sent(made), number(6))

    def test_an_option_of_the_command_line(self) -> None:
        code = "import argparse\np = argparse.ArgumentParser()\np.add_argument('--version-key', type=int{})\n"
        code += "args = p.parse_args()\n" + CALL.format("args.version_key")
        self.assertEqual(sent(code.format(", default=4")), number(4, "--version-key"))
        self.assertEqual(sent(code.format(""))[0][0], UNKNOWN)
        self.assertEqual(sent(code.format(", dest='other', default=4"))[0][0], UNKNOWN)
        named = code.format(", dest='key', default=5").replace("args.version_key", "args.key")
        self.assertEqual(sent(named), number(5, "--version-key"))

    def test_a_field_of_a_settings_class(self) -> None:
        """Whoever makes the object can give it another value."""
        code = "from dataclasses import dataclass\n\n\n@dataclass(frozen=True)\nclass Policy:\n    key: int = 0\n\n\n"
        self.assertEqual(sent(code + CALL.format("self.policy.key")), number(0, "Policy.key"))
        plain = code.replace("@dataclass(frozen=True)\n", "")
        self.assertEqual(sent(plain + CALL.format("self.policy.key")), number(0))

    def test_a_small_function_that_checks_its_parts(self) -> None:
        code = """def spec(version: str) -> int:
    \"\"\"One number.\"\"\"
    parts = [int(p) for p in version.split(".")[:3]]
    parts += [0] * (3 - len(parts))
    if any(not 0 <= p < 100 for p in parts):
        raise ValueError(version)
    major, minor, patch = parts
    return 10000 * major + 100 * minor + patch


K = spec("0.6{}")
"""
        self.assertEqual(sent(code.format(".67") + CALL.format("K")), number(667))
        self.assertEqual(sent(code.format("") + CALL.format("K")), number(600))
        other = code.format("").replace("raise ValueError(version)", "return 1")
        self.assertEqual(sent(other + CALL.format("K"))[0][0], UNKNOWN)

    def test_one_of_several_values_that_are_set_together(self) -> None:
        self.assertEqual(sent("n, k, m = read(), 12, other()\n" + CALL.format("k")), number(12))

    def test_a_function_in_a_function(self) -> None:
        code = "def make(key):\n    def put():\n        subtensor.set_weights(netuid=1, version_key=key)\n    return put\n"
        self.assertEqual(sent(code + "\n\nmake(9)()\n"), number(9))

    def test_what_is_not_known_is_not_guessed(self) -> None:
        for code in (
            "K = 1\nK = 2\n",
            "import random\nK = random.randint(1, 9)\n",
            "K = open('version').read()\n",
            "K = 'x'\n",
            "K = -1\n",
            "K = 1 << 10**9\n",
            "K = 9**9**9**9\n",
            "K = K + 1\n",
        ):
            with self.subTest(code):
                self.assertEqual(sent(code + CALL.format("K")), [(UNKNOWN, None, (), 0)])


class LeftOutTests(unittest.TestCase):
    CODE = "subtensor.set_weights(wallet=w, netuid=1, uids=u, weights=v)\n"

    def test_bittensor_10_fills_in_its_own_version(self) -> None:
        self.assertEqual(sent(self.CODE), [(LEFT_OUT, 10005000, (), 0)])
        pinned = {"validator.py": self.CODE, "requirements.txt": "bittensor==10.2.1\n"}
        self.assertEqual(sent(pinned), [(LEFT_OUT, 10002001, (), 0)])

    def test_bittensor_11_sends_nothing(self) -> None:
        code = "import bittensor as bt\nclient.execute(bt.SetWeights(netuid=1, uids=u, weights=v), w)\n"
        self.assertEqual(sent(code), [(LEFT_OUT, 0, (), 0)])

    def test_arguments_that_are_not_written_out(self) -> None:
        self.assertEqual(sent("subtensor.set_weights(**what)\n"), [(UNKNOWN, None, (), 0)])

    def test_a_function_of_the_subnet_s_own_is_not_the_package(self) -> None:
        self.assertEqual(sent("self.set_weights()\nstore.set_weights(1)\n"), [])

    def test_a_class_of_the_subnet_s_own_is_not_the_package(self) -> None:
        task = "class SetWeights:\n    def run(self):\n        self.subtensor.set_weights(netuid=1, version_key=30)\n"
        for start in (
            "from subnet.tasks import SetWeights\nSetWeights(netuid=1, wallet=w)\n",
            "from subnet import tasks\ntasks.SetWeights(netuid=1, wallet=w)\n",
        ):
            files = {"subnet/__init__.py": "", "subnet/tasks.py": task, "main.py": start}
            self.assertEqual(sent(files), number(30))
        for start in (
            "from bittensor import SetWeights\nSetWeights(netuid=1)\n",
            "from bittensor.intents import SetWeights as Put\nPut(netuid=1)\n",
            "import bittensor\nbittensor.SetWeights(netuid=1)\n",
            "def f():\n    from bittensor.intents import weights\n    weights.SetWeights(netuid=1)\n",
        ):
            self.assertEqual(sent(start), [(LEFT_OUT, 0, (), 0)], start)


class OtherTests(unittest.TestCase):
    def test_a_key_that_the_chain_is_asked_for(self) -> None:
        for code in (
            CALL.format("subtensor.query('WeightsVersionKey', [1])"),
            "k = client.query(bt.storage.SubtensorModule.WeightsVersionKey, [1])\n" + CALL.format("k"),
            "def f():\n    k = subtensor.get_subnet_hyperparameters(1).weights_version\n    "
            + CALL.format("k"),
            "def ask(st, *, floor=1):\n    raw = st.get_hyperparameter('WeightsVersionKey')\n    return max(floor, int(raw))"
            "\n\n\ndef f(key=3):\n    key = ask(subtensor, floor=key)\n    " + CALL.format("key"),
        ):
            with self.subTest(code):
                self.assertEqual(sent(code)[0][0], CHAIN)

    def test_the_arguments_of_an_extrinsic(self) -> None:
        code = "K = 5\np = {'netuid': 1, 'dests': u, 'weights': v, 'version_key': K}\n"
        self.assertEqual(sent(code), number(5))
        settings = "DEFAULTS = {'netuid': None, 'weights': {'a': 1}, 'version_key': 0}\n"
        self.assertEqual(sent(settings), [])

    def test_the_mechanism(self) -> None:
        self.assertEqual(sent(CALL.format("5, mechid=1")), [(NUMBER, 5, (), 1)])
        self.assertEqual(sent(CALL.format("5, mechid=m()")), [(NUMBER, 5, (), None)])

    def test_tests_and_examples_are_not_the_program(self) -> None:
        self.assertEqual(sent({"tests/test_a.py": CALL.format("1"), "validator.py": "x = 1\n"}), [])

    def test_a_file_that_does_not_parse(self) -> None:
        self.assertEqual(
            sent({"broken.py": "def (:\n" + CALL.format("1"), "validator.py": CALL.format("2")}), number(2)
        )


if __name__ == "__main__":
    unittest.main()
