"""Tests for reading bittensor dependency pins (auditor.migrate.deps)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from auditor.files import load_repo
from auditor.migrate.deps import V10, V11, Services, admits, find_locks, find_pins, generation
from auditor.migrate.sdkindex import PINNED


def write(root: Path, files: dict[str, str]) -> None:
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


class AdmitsTests(unittest.TestCase):
    def test_pep440_and_poetry_specifiers(self) -> None:
        self.assertIs(admits("==10.5.0", "11.3.16"), False)
        self.assertIs(admits(">=9.7", "11.3.16"), True)
        self.assertIs(admits(">=10,<11", "10.5.0"), True)
        self.assertIs(admits(">=10,<11", "11.3.16"), False)
        self.assertIs(admits("~=10.5", "10.9.0"), True)
        self.assertIs(admits("~=10.5", "11.3.16"), False)
        self.assertIs(admits("^10.5", "11.3.16"), False)
        self.assertIs(admits("^10.5", "10.9.1"), True)
        self.assertIs(admits("~10.4", "10.5.0"), False)
        self.assertIs(admits("==10.*", "10.5.0"), True)
        self.assertIs(admits("!=10.*", "10.5.0"), False)
        self.assertIs(admits("", "11.3.16"), True)
        self.assertIs(admits("*", "11.3.16"), True)
        self.assertIs(admits("10.5.0", "10.5.0"), True)
        self.assertIs(admits("!=11.3.16", "11.3.16"), False)
        self.assertIs(admits("===11.3.16", "11.3.16"), True)
        self.assertIsNone(admits("?", "11.3.16"))
        self.assertIsNone(admits(">=banana", "11.3.16"))

    def test_the_side_of_11_that_a_specifier_is_on(self) -> None:
        for wanted, specs in {
            11: ("==11.3.7", "11.0.2", ">=11.0.1,<12", ">11.0", "~=11.3", "==11.*", "^11.2", ">=11.3.16,<11.4",
                 ">=11.0.0rc1", "===11.3.7", ">=9,!=9.*,!=10.*", "^11||^12"),
            10: ("==10.5.0", "==9.0.0", ">=10.5,<11", "^10", "<=10.5.0", "~=10.2", "<11.0.0", "10.4.1", "===10.5.0",
                 "~10.4||~10.5"),
            None: ("", "*", ">=9", ">=10,<12", "<12", "<=11", "!=11.0.1", "~=10||^11", "?", "==nonsense",
                   ">=11,<11"),
        }.items():
            for spec in specs:
                self.assertEqual(generation(spec), wanted, spec)

    def test_compared_versions_have_committed_indexes(self) -> None:
        self.assertIn(V10, PINNED)
        self.assertIn(V11, PINNED)


class ServicesTests(unittest.TestCase):
    def test_the_dependency_files_nearest_above_a_file_are_its_own(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(
                root,
                {
                    "requirements.txt": "bittensor==10.5.0\n",
                    "setup.py": "from setuptools import setup\nsetup()\n",
                    "miner/requirements/base.txt": "bittensor-wallet\n",
                    "miner/src/m.py": "",
                    "shared/pyproject.toml": "[project]\nname = 'shared'\ndependencies = []\n",
                    "shared/shared/x.py": "",
                    "tools/pyproject.toml": "[tool.black]\nline-length = 100\n",
                    "tools/t.py": "",
                },
            )
            services = Services(load_repo(root))
        self.assertEqual(services.of("neurons/validator.py"), ("requirements.txt", "setup.py"))
        self.assertEqual(services.of("miner/src/m.py"), ("miner/requirements/base.txt",))
        self.assertEqual(services.of("miner/requirements/base.txt"), ("miner/requirements/base.txt",))
        self.assertEqual(services.of("shared/shared/x.py"), ("shared/pyproject.toml",))
        self.assertEqual(services.of("tools/t.py"), ("requirements.txt", "setup.py"))  # black is no project

    def test_none(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            write(Path(tmp), {"a/b.py": "", "a/requirements.txt": "x\n"})
            services = Services(load_repo(Path(tmp)))
        self.assertEqual((services.of("c.py"), services.of("a/b.py")), ((), ("a/requirements.txt",)))


class FindPinsTests(unittest.TestCase):
    def scan(self, files: dict[str, str]):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root, files)
            return find_pins(load_repo(root))

    def test_finds_every_source_and_ignores_sibling_packages(self) -> None:
        pins = self.scan(
            {
                "requirements.txt": (
                    "bittensor==10.5.0\n"
                    "bittensor-wallet>=4\n"
                    'Bittensor[torch] >= 9.7 ; python_version>"3.9"\n'
                ),
                "pyproject.toml": (
                    "[project]\n"
                    'name = "subnet"\n'
                    'dependencies = ["bittensor~=10.3", "bittensor-cli"]\n'
                    "\n"
                    "[tool.poetry.dependencies]\n"
                    'python = "^3.11"\n'
                    'bittensor = "^10.4"\n'
                ),
                "setup.py": 'from setuptools import setup\nsetup(install_requires=["bittensor>=7.2", "torch"])\n',
                "sub/requirements-dev.in": "bittensor @ git+https://github.com/opentensor/bittensor\n",
                "MANIFEST.in": "include README.md\n",
            }
        )
        self.assertEqual(
            [(p.path, p.spec, p.admits_v10, p.admits_v11) for p in pins],
            [
                ("pyproject.toml", "~=10.3", True, False),
                ("pyproject.toml", "^10.4", True, False),
                ("requirements.txt", "==10.5.0", True, False),
                ("requirements.txt", ">=9.7", True, True),
                ("setup.py", ">=7.2", True, True),
                ("sub/requirements-dev.in", "?", None, None),
            ],
        )
        self.assertEqual([p.line for p in pins if p.path == "requirements.txt"], [1, 3])
        self.assertEqual([p.line for p in pins if p.path == "pyproject.toml"], [3, 7])
        self.assertEqual([p.line for p in pins if p.path == "setup.py"], [2])

    def test_unpinned_groups_setup_cfg_and_requirements_dir(self) -> None:
        pins = self.scan(
            {
                "requirements/base.txt": "# core\nbittensor\n",
                "setup.cfg": "[options]\ninstall_requires =\n    numpy\n    bittensor<11\n",
                "pyproject.toml": (
                    "[tool.poetry.group.dev.dependencies]\n"
                    'bittensor = {version = ">=10,<12", extras = ["torch"]}\n'
                ),
            }
        )
        self.assertEqual(
            [(p.path, p.line, p.spec, p.admits_v11) for p in pins],
            [
                ("pyproject.toml", 2, ">=10,<12", True),
                ("requirements/base.txt", 2, "", True),
                ("setup.cfg", 4, "<11", False),
            ],
        )

    def test_a_word_in_setup_py_is_not_a_requirement(self) -> None:
        # setup.py is code: a name without a version counts only in a list, as install_requires has it
        pins = self.scan(
            {
                "setup.py": (
                    'packages = {"bittensor": "bittensor", "numpy": "numpy"}\n'
                    'missing = [p for p in packages if p in ("bittensor", "pysam")]\n'
                    'sections = [("Bittensor", ["NETUID"])]\n'
                    'REQUIRED = ["numpy",\n    "bittensor"]\n'
                    'EXTRAS = {"chain": ["bittensor"]}\n'
                    'PIN = "bittensor==10.5.0"\n'
                )
            }
        )
        self.assertEqual([(p.line, p.spec) for p in pins], [(5, ""), (6, ""), (7, "==10.5.0")])

    def test_another_distribution_by_name(self) -> None:
        # bittensor 11 supersedes bittensor-wallet and bittensor-cli; the scanner looks
        # their requirements up by name. Versions are only compared for bittensor itself.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(
                root,
                {
                    "requirements.txt": "bittensor==10.5.0\nbittensor_wallet>=4.0.0\n",
                    "pyproject.toml": (
                        "[project]\n"
                        'dependencies = ["Bittensor-Wallet~=4.0.1", "bittensor-cli"]\n'
                        "\n"
                        "[tool.poetry.dependencies]\n"
                        'bittensor-wallet = "^4.1"\n'
                    ),
                },
            )
            repo = load_repo(root)
            wallet = find_pins(repo, name="bittensor-wallet")
            cli = find_pins(repo, name="bittensor_cli")
            default = find_pins(repo)
        self.assertEqual(
            [(p.path, p.line, p.spec, p.admits_v10, p.admits_v11) for p in wallet],
            [
                ("pyproject.toml", 2, "~=4.0.1", None, None),
                ("pyproject.toml", 5, "^4.1", None, None),
                ("requirements.txt", 2, ">=4.0.0", None, None),
            ],
        )
        self.assertEqual([(p.path, p.line, p.spec) for p in cli], [("pyproject.toml", 2, "")])
        self.assertEqual([(p.path, p.spec) for p in default], [("requirements.txt", "==10.5.0")])

    def test_url_credentials_are_masked_and_bad_toml_is_skipped(self) -> None:
        pins = self.scan(
            {
                "requirements.txt": "-e git+https://user:tok3n@example.com/bt.git#egg=bittensor\n",
                "pyproject.toml": "[project\ndependencies = ['bittensor==10.5.0']\n",
            }
        )
        self.assertEqual([(p.path, p.spec) for p in pins], [("requirements.txt", "?")])
        self.assertNotIn("tok3n", pins[0].raw)


class FindLocksTests(unittest.TestCase):
    def locks(self, files: dict[str, str]):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root, files)
            return [(lock.path, lock.line, lock.version, lock.regenerate) for lock in find_locks(load_repo(root))]

    def test_every_lock_format_that_locks_bittensor(self) -> None:
        uv = (
            'version = 1\n\n[[package]]\nname = "aiohttp"\nversion = "3.9.0"\n\n'
            '[[package]]\nname = "bittensor"\nversion = "9.9.0"\nsource = { registry = "https://pypi.org/simple" }\n'
        )
        pipfile = '{\n    "default": {\n        "bittensor": {\n            "version": "==10.3.0"\n        }\n    },\n    "develop": {}\n}\n'
        found = self.locks(
            {
                "uv.lock": uv,
                "svc/poetry.lock": '[[package]]\nname = "bittensor"\nversion = "10.4.0"\ndescription = "x"\n',
                "Pipfile.lock": pipfile,
                "pylock.toml": 'lock-version = "1.0"\n\n[[packages]]\nname = "bittensor"\nversion = "11.1.0"\n',
                "other/uv.lock": '[[package]]\nname = "numpy"\nversion = "1.0"\n',
                "bad/uv.lock": "not = [toml",
                "bad/Pipfile.lock": "{",
            }
        )
        self.assertEqual(
            found,
            [
                ("Pipfile.lock", 3, "10.3.0", "pipenv lock"),
                ("pylock.toml", 4, "11.1.0", "export it again with the tool that wrote it"),
                ("svc/poetry.lock", 2, "10.4.0", "poetry lock"),
                ("uv.lock", 8, "9.9.0", "uv lock"),
            ],
        )

    def test_a_lock_with_two_bittensor_entries(self) -> None:
        uv = '[[package]]\nname = "bittensor"\nversion = "9.9.0"\n\n[[package]]\nname = "bittensor"\nversion = "10.5.0"\n'
        self.assertEqual(
            self.locks({"uv.lock": uv}), [("uv.lock", 2, "9.9.0", "uv lock"), ("uv.lock", 6, "10.5.0", "uv lock")]
        )
