"""Requirements that bittensor 10 met on its own: what the code needs, and adding it. Offline."""

from __future__ import annotations

import tempfile
import tomllib
import unittest
from pathlib import Path

from auditor.files import load_repo
from auditor.migrate import adapter
from auditor.migrate.notes import V10_ONLY_PACKAGES
from auditor.migrate.requires import Need, add_requirements, needs, requirement
from auditor.migrate.rewrite import NOT_UTF8, PIN_CONTINUED, PIN_FORMAT, PIN_HASHED, PIN_LOCK
from auditor.migrate.scan import SourceScan, load_sdk, scan_loaded

SDK = load_sdk()
NUMPY = Need("numpy", "a.py", 1)
RETRY = Need("retry", "b.py", 7)
RANGE = "numpy>=2.0.1,<3.0.0"


def wanted(files: dict[str, str], path: str) -> list[str]:
    """What the dependency file ``path`` has to declare for the code beside and below it."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for rel, text in files.items():
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text(text, encoding="utf-8")
        repo, known = load_repo(root), dict[str, SourceScan]()
        scan_loaded(SDK, repo, str(root), known)
        return [f"{need.module} {need.path}:{need.line}" for need in needs(repo, known, path)]


class RequirementTests(unittest.TestCase):
    def test_the_ranges_are_those_of_bittensor_10(self) -> None:
        # what could be installed beside bittensor 10.5.0 still can be
        self.assertEqual(requirement("numpy"), RANGE)
        self.assertEqual(requirement("msgpack_numpy"), "msgpack-numpy-opentensor~=0.5")
        self.assertEqual(requirement("scalecodec"), "cyscale==0.5.0")
        for module in V10_ONLY_PACKAGES.keys() - {"bittensor_v10"}:  # the audit calls a requirement without a version a flaw
            self.assertRegex(requirement(module), r"^[a-z0-9-]+(?:[~=]=|>=)[\d.]+(?:,<[\d.]+)?$")
        for packages in (*adapter.REQUIRES.values(), *adapter.REQUIRES_LATER.values()):
            self.assertEqual(packages, {module: requirement(module) for module in packages})


class NeedsTests(unittest.TestCase):
    def test_what_the_code_imports_and_nothing_declares(self) -> None:
        files = {
            "requirements.txt": "bittensor==10.5.0\ntorch\n",
            "pkg/a.py": "import os\n\nimport numpy as np\nimport retry\nimport torch\n",
            "pkg/b.py": "import numpy\n",
        }
        self.assertEqual(wanted(files, "requirements.txt"), ["numpy pkg/a.py:3", "retry pkg/a.py:4"])
        files["requirements.txt"] += "pandas\n"  # which brings numpy
        self.assertEqual(wanted(files, "requirements.txt"), ["retry pkg/a.py:4"])
        files["pkg/retry.py"] = ""  # a module of their own
        self.assertEqual(wanted(files, "requirements.txt"), [])

    def test_an_import_that_may_fail_and_one_in_a_test_need_nothing(self) -> None:
        files = {
            "requirements.txt": "bittensor\n",
            "a.py": "try:\n    import numpy\nexcept ImportError:\n    numpy = None\n",
            "tests/test_a.py": "import retry\n",
        }
        self.assertEqual(wanted(files, "requirements.txt"), [])

    def test_the_adapter_needs_packages_too(self) -> None:
        files = {
            "requirements.txt": "bittensor\nuvicorn\n",
            "bittensor_v10.py": adapter.text(adapter.CORE),
            "bittensor_v10_net.py": adapter.text(adapter.NET),
            "a.py": "import bittensor_v10 as bt\n\nbt.Subtensor()\n",
        }
        self.assertEqual(wanted(files, "requirements.txt"), ["numpy a.py:1"])
        files["a.py"] += "bt.Axon()\n"
        self.assertEqual(
            wanted(files, "requirements.txt"), ["aiohttp a.py:4", "fastapi a.py:4", "numpy a.py:1"]
        )

    def test_what_is_declared_in_another_file(self) -> None:
        code = {"a.py": "import numpy\n"}
        for name, found in {
            "requirements-ml.txt": [],
            "setup.cfg": [],
            "requirements-miner.txt": ["numpy a.py:1"],  # has bittensor too: one is installed or the other
            "requirements-dev.txt": ["numpy a.py:1"],  # not where the program runs
            "test-requirements.txt": ["numpy a.py:1"],
        }.items():
            with self.subTest(name=name):
                text = (
                    f"[options]\ninstall_requires =\n    {RANGE}\n" if name == "setup.cfg" else f"{RANGE}\n"
                )
                text += "bittensor\n" if "miner" in name else ""
                files = {**code, "requirements.txt": "bittensor\n", name: text}
                self.assertEqual(wanted(files, "requirements.txt"), found)
        files = {
            **code,
            "requirements.txt": "-r ./common/base.in\nbittensor\n",
            "common/base.in": "--requirement more.in\n",
            "common/more.in": "numpy\n",
        }
        self.assertEqual(wanted(files, "requirements.txt"), [])

    def test_each_program_has_its_own(self) -> None:
        files = {
            "miner/requirements.txt": "bittensor\n",
            "miner/a.py": "import numpy\n",
            "validator/pyproject.toml": '[project]\nname = "v"\ndependencies = ["bittensor", "numpy"]\n',
            "validator/b.py": "import numpy, retry\n",
        }
        self.assertEqual(wanted(files, "miner/requirements.txt"), ["numpy miner/a.py:1"])
        self.assertEqual(wanted(files, "validator/pyproject.toml"), ["retry validator/b.py:1"])

    def test_an_environment_without_code_of_its_own_is_for_all_of_it(self) -> None:
        files = {
            "requirements.txt": "bittensor\nnumpy\n",
            "a.py": "import numpy\n",
            "docker/validator/pyproject.toml": '[project]\nname = "v"\ndependencies = ["bittensor"]\n',
        }
        self.assertEqual(wanted(files, "docker/validator/pyproject.toml"), ["numpy a.py:1"])


class AddTests(unittest.TestCase):
    maxDiff = None

    def assertAdded(self, name: str, before: str, after: str, *more: Need) -> None:
        added = add_requirements(name, before.encode(), [NUMPY, *more])
        self.assertNotIsInstance(added, str, added)
        self.assertEqual(added[0].decode(), after)
        self.assertEqual(
            {change.new for change in added[1]}, {RANGE, *map(requirement, (n.module for n in more))}
        )

    def test_requirements_files(self) -> None:
        self.assertAdded("requirements.txt", "bittensor\ntorch\n", f"bittensor\n{RANGE}\ntorch\n")
        self.assertAdded(
            "requirements/base.txt",
            "torch\r\nbittensor[torch] >= 11.3  # the SDK\r\n",
            f"torch\r\nbittensor[torch] >= 11.3  # the SDK\r\n{RANGE}\r\nretry==0.9.2\r\n",
            RETRY,
        )
        self.assertAdded("requirements.txt", "bittensor>=11", f"bittensor>=11\n{RANGE}")
        self.assertAdded("requirements.txt", "\ufeffbittensor\n", f"\ufeffbittensor\n{RANGE}\n")

    def test_arrays_in_pyproject(self) -> None:
        head = '[project]\nname = "x"\n'
        for before, after in (
            (
                'dependencies = [\n    "bittensor>=11.3",  # the SDK\n    "torch",\n]\n',
                f'dependencies = [\n    "bittensor>=11.3",  # the SDK\n    "{RANGE}",\n    "torch",\n]\n',
            ),
            (
                "dependencies = [\n  'torch',\n  'bittensor>=11.3'\n]\n",
                f"dependencies = [\n  'torch',\n  'bittensor>=11.3',\n  '{RANGE}'\n]\n",
            ),
            (
                'dependencies = [\n  "torch",\n  "bittensor"  # last\n]\n',
                f'dependencies = [\n  "torch",\n  "bittensor",  # last\n  "{RANGE}"\n]\n',
            ),
            (
                'dependencies = ["bittensor>=11.3", "torch"]\n',
                f'dependencies = ["bittensor>=11.3", "{RANGE}", "torch"]\n',
            ),
            (
                'dependencies = [\n  "torch", "bittensor",\n]\n',
                f'dependencies = [\n  "torch", "bittensor", "{RANGE}",\n]\n',
            ),
        ):
            with self.subTest(before=before):
                self.assertAdded("pyproject.toml", head + before, head + after)

    def test_groups_in_pyproject(self) -> None:
        both = '[project]\nname = "x"\ndependencies = ["bittensor"]\n[project.optional-dependencies]\nv = ["bittensor"]\n'
        self.assertAdded(
            "pyproject.toml", both, both.replace('["bittensor"]', f'["bittensor", "{RANGE}"]', 1)
        )  # a group comes on top of the dependencies
        groups = '[project]\nname = "x"\n[dependency-groups]\na = ["bittensor"]\nb = ["bittensor"]\n'
        self.assertAdded("pyproject.toml", groups, groups.replace('"]', f'", "{RANGE}"]'))

    def test_what_is_left_to_be_done_by_hand(self) -> None:
        for name, text, reason in (
            ("setup.py", 'from setuptools import setup\nsetup(install_requires=["bittensor"])\n', PIN_FORMAT),
            ("setup.cfg", "[options]\ninstall_requires =\n    bittensor\n", PIN_FORMAT),
            ("pyproject.toml", '[tool.poetry.dependencies]\nbittensor = "^11.3"\n', PIN_FORMAT),
            ("requirements.txt", "bittensor==11.3.16 \\\n    --hash=sha256:00\n", PIN_HASHED),
            (
                "requirements.txt",
                "# This file is autogenerated by pip-compile\nbittensor==11.3.16\n",
                PIN_LOCK,
            ),
            ("requirements.txt", b"bittensor\n# caf\xe9\n", NOT_UTF8),
            ("requirements.txt", "bittensor \\\n    >=11.3\n", PIN_CONTINUED),
        ):
            with self.subTest(name=name):
                data = text if isinstance(text, bytes) else text.encode()
                self.assertEqual(add_requirements(name, data, [NUMPY]), reason)

    def test_the_change_says_who_needs_it(self) -> None:
        added = add_requirements("requirements.txt", b"torch\nbittensor\n", [NUMPY, RETRY])
        self.assertEqual([(change.line, change.old, change.new) for change in added[1]], [
            (2, "", RANGE), (2, "", "retry==0.9.2"),
        ])  # fmt: skip
        self.assertIn("a.py:1 needs numpy", added[1][0].note)
        self.assertIn("b.py:7 needs retry", added[1][1].note)

    def test_the_toml_that_comes_out_has_nothing_else_changed(self) -> None:
        text = '[project]\nname = "x"\ndependencies = [\n  "a", # "bittensor"\n  "bittensor", "b",\n]\n[tool.x]\ny = "bittensor"\n'
        added = add_requirements("pyproject.toml", text.encode(), [NUMPY])
        before, after = tomllib.loads(text), tomllib.loads(added[0].decode())
        self.assertEqual(after["project"].pop("dependencies"), ["a", "bittensor", RANGE, "b"])
        before["project"].pop("dependencies")
        self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main()
