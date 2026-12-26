"""What the repository installs and copies outside its dependency files."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from auditor.migrate import adapter
from auditor.migrate.apply import apply_repo
from auditor.migrate.deps import find_installs, overlap
from auditor.migrate.report import apply_to_markdown, to_markdown
from auditor.migrate.scan import scan_repo
from auditor.migrate.verify import verify_repo
from auditor.files import load_repo

MINER = "import bittensor as bt\n\nbt.logging.info(1)\n"
MIGRATED = "import bittensor_v10 as bt\n\nbt.logging.info(1)\n"


class Folder(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def write(self, files: dict[str, str]) -> None:
        for name, text in files.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(text.encode("utf-8"))

    def migrated(self, files: dict[str, str], *, net: bool = False) -> None:
        names = adapter.FILES if net else (adapter.CORE,)
        self.write({name: adapter.text(name) for name in names})
        self.write({"miner.py": MIGRATED, "requirements.txt": "bittensor>=11.3.16,<11.4\n", **files})

    def found(self, rule: str) -> list[tuple[str, int]]:
        findings = scan_repo(self.root).findings
        return [(one.path, one.line) for one in findings if one.rule == rule]

    def copies(self, dockerfile: str, **files: str) -> list[tuple[str, int]]:
        self.write({"Dockerfile": dockerfile, **files})
        return self.found("B-DEP-IMAGE")


class InstallTests(Folder):
    def test_where_an_old_version_is_installed(self) -> None:
        self.write(
            {
                "Dockerfile": 'FROM python:3.12\nRUN pip install \\\n    "bittensor==10.5.0" \\\n    numpy\n',
                "docker/miner.dockerfile": "RUN uv pip install bittensor[torch]>=10.3,<11\n",
                "scripts/install.sh": "# bittensor==9.0.0\npip install bittensor==10.5.0 && echo done\n",
                "environment.yml": "dependencies:\n  - pip:\n    - bittensor==10.5.0\n",
                ".github/workflows/ci.yml": "      - run: pip install 'bittensor~=10.5'\n",
                "constraints.txt": "bittensor==10.5.0\n",
            }
        )
        found = {(pin.path, pin.line, pin.spec) for pin in find_installs(load_repo(self.root))}
        self.assertEqual(
            found,
            {
                ("Dockerfile", 3, "==10.5.0"),
                ("docker/miner.dockerfile", 1, ">=10.3,<11"),
                ("scripts/install.sh", 2, "==10.5.0"),
                ("environment.yml", 3, "==10.5.0"),
                (".github/workflows/ci.yml", 1, "~=10.5"),
                ("constraints.txt", 1, "==10.5.0"),
            },
        )

    def test_what_is_no_old_install(self) -> None:
        self.write(
            {
                "Dockerfile": 'RUN pip install "bittensor>=11.3.16,<11.4" bittensor-cli==9.1 my-bittensor==1.0\n'
                "RUN pip install bittensor\n",
                "min_compute.yml": 'notes:\n  - "bittensor==10.3.1"\n',
                "README.md": "pip install bittensor==10.5.0\n",
                "miner.py": MIGRATED,
            }
        )
        self.assertEqual(self.found("B-DEP-INSTALL"), [])

    def test_verify_does_not_pass(self) -> None:
        self.migrated({"Dockerfile": "COPY . .\nRUN pip install bittensor==10.5.0\n"})
        result = verify_repo(self.root)
        self.assertEqual((result.exit_code, [f.rule for f in result.scan.findings]), (1, ["B-DEP-INSTALL"]))

    def test_it_does_not_hold_the_version_back(self) -> None:
        self.write({"miner.py": MINER, "requirements.txt": "bittensor==10.5.0\n"})
        self.write({"Dockerfile": "COPY miner.py ./\nRUN pip install bittensor==10.5.0\n"})
        result = apply_repo(self.root, adapter=True)
        self.assertEqual({f.rule for f in result.remaining}, {"B-DEP-INSTALL", "B-DEP-IMAGE"})
        self.assertIn("requirements.txt", [plan.path for plan in result.changed])


class ImageTests(Folder):
    def test_an_image_without_the_adapter(self) -> None:
        self.migrated({})
        cases = {
            "COPY miner.py ./\n": 1,
            "FROM python\nCOPY --chown=app:app miner.py requirements.txt ./\n": 2,
            'COPY ["miner.py", "./"]\n': 1,
            "ADD miner.py \\\n    /app/\n": 1,
            "COPY m*.py ./\n": 1,
            "COPY miner.py bittensor_v10.py ./\n": 0,
            "COPY *.py ./\n": 0,
            "COPY . .\n": 0,
            "COPY ./ /app\n": 0,
            "COPY miner.py ./\nCOPY bittensor_v10.py ./\n": 0,
            "COPY requirements.txt ./\n": 0,
            "COPY --from=build /app/miner.py ./\n": 0,
            "COPY https://example.com/miner.py ./\n": 0,
            "COPY $FILES ./\n": 0,
        }
        for text, line in cases.items():
            with self.subTest(text):
                self.assertEqual(self.copies(text), [("Dockerfile", line)] if line else [])

    def test_a_second_folder_under_a_name(self) -> None:
        """docker build --build-context shared=../shared: what is in it is not in the folder that is built."""
        self.write({"shared/kit/bittensor_v10.py": adapter.text(adapter.CORE), "shared/kit/__init__.py": ""})
        miner = "from kit import bittensor_v10 as bt\n\nbt.logging.info(1)\n"
        for first, expected in (("", []), ("FROM python:3 AS shared\n", [("app/Dockerfile", 3)])):
            text = f"{first}FROM python:3\nCOPY miner.py ./\nCOPY --from=shared . /shared\n"
            self.write({"app/Dockerfile": text, "app/miner.py": miner})
            with self.subTest(first):
                self.assertEqual(self.found("B-DEP-IMAGE"), expected)

    def test_the_second_file(self) -> None:
        self.migrated({"miner.py": "from bittensor_v10 import Axon\n"}, net=True)
        self.assertEqual(self.copies("COPY miner.py bittensor_v10.py ./\n"), [("Dockerfile", 1)])
        self.assertEqual(self.copies("COPY miner.py bittensor_v10.py bittensor_v10_net.py ./\n"), [])

    def test_folders(self) -> None:
        self.write(
            {"src/" + adapter.CORE: adapter.text(adapter.CORE), "src/miner.py": MIGRATED, "src/a/b.py": "\n"}
        )
        self.assertEqual(self.copies("COPY src/ src/\n"), [])
        self.assertEqual(self.copies("COPY src/a src/a\n"), [])
        self.assertEqual(self.copies("COPY src/miner.py src/\n"), [("Dockerfile", 1)])

    def test_the_folder_of_the_dockerfile_may_be_what_is_built(self) -> None:
        self.write({"app/" + adapter.CORE: adapter.text(adapter.CORE), "app/miner.py": MIGRATED})
        self.write({"app/Dockerfile": "COPY miner.py ./\n"})
        self.assertEqual(self.found("B-DEP-IMAGE"), [("app/Dockerfile", 1)])
        self.write({"app/Dockerfile": "COPY miner.py bittensor_v10.py ./\n"})
        self.assertEqual(self.found("B-DEP-IMAGE"), [])

    def test_the_ignore_file(self) -> None:
        self.migrated({})
        for text, wanted in (
            ("*\n!miner.py\n", 1),
            ("*\n!*.py\n", 0),
            ("# x\n**/bittensor_v10.py\n", 1),
            ("*\n", 0),
        ):
            with self.subTest(text):
                self.assertEqual(
                    self.copies("COPY . .\n", **{".dockerignore": text}), [("Dockerfile", 1)] * wanted
                )

    def test_a_repository_without_the_adapter(self) -> None:
        self.write({"miner.py": MINER})
        self.assertEqual(self.copies("COPY miner.py ./\n"), [])


class CompanionTests(Folder):
    def notes(self) -> list[tuple[str, int]]:
        notes = scan_repo(self.root).notes
        return [(note.path, note.line) for note in notes if note.kind == "old-companion"]

    def test_older_packages_than_the_adapter_was_tried_with(self) -> None:
        self.migrated({"miner.py": "from bittensor_v10 import Axon\n"}, net=True)
        self.write(
            {"requirements.txt": "bittensor>=11.3.16,<11.4\nnumpy==1.26.4\naiohttp==3.9.0\nfastapi>=0.99\n"}
        )
        self.assertEqual(self.notes(), [("requirements.txt", 2), ("requirements.txt", 3)])

    def test_only_for_the_file_that_needs_them(self) -> None:
        self.migrated({})
        self.write({"requirements.txt": "bittensor>=11.3.16,<11.4\naiohttp==3.9.0\n"})
        self.assertEqual(self.notes(), [])

    def test_overlap(self) -> None:
        for left, right, wanted in (
            ("==1.26.4", ">=2.0.1,<3", False),
            ("<2", ">=2.0.1,<3", False),
            ("~=1.26", ">=2.0.1,<3", False),
            (">=1.20", ">=2.0.1,<3", True),
            ("", ">=2.0.1,<3", True),
            ("^2.1", ">=2.0.1,<3", True),
            (">2.0.1,<2.0.3", ">=2.0.1,<3", True),
            ("?", ">=2.0.1,<3", True),
        ):
            with self.subTest(left):
                self.assertIs(overlap(left, right), wanted)


class UndeclaredTests(Folder):
    def test_what_the_adapter_needs_where_nothing_names_bittensor(self) -> None:
        self.write({"miner.py": "import bittensor as bt\n\nclass Ask(bt.Synapse):\n    x: int = 0\n"})
        self.write({"requirements.txt": "torch\n"})
        result = apply_repo(self.root, adapter=True, write=True, force=True)
        for said in (to_markdown(scan_repo(self.root)), apply_to_markdown(result)):
            self.assertIn("aiohttp", said)
            self.assertIn("fastapi", said)

    def test_without_the_adapter_nothing_is_guessed(self) -> None:
        self.write({"miner.py": "import aiohttp\nimport bittensor as bt\n"})
        self.assertEqual(
            [note for note in scan_repo(self.root).notes if note.kind == "undeclared-package"], []
        )


class NothingReadTests(Folder):
    def test_notebooks_are_named(self) -> None:
        self.migrated(
            {"a.ipynb": '{"cells": [{"source": ["import bittensor as bt"]}]}', "b.ipynb": '{"cells": []}'}
        )
        result = verify_repo(self.root)
        self.assertEqual([item.path for item in result.scan.unparseable], ["a.ipynb"])

    def test_no_python_file_is_no_pass(self) -> None:
        self.write({"a.ipynb": '{"cells": [{"source": ["import bittensor as bt"]}]}'})
        self.assertEqual(verify_repo(self.root).exit_code, 1)


class LoggingAdviceTests(Folder):
    def test_a_file_that_was_not_migrated_did_not_leave_bittensors_logging(self) -> None:
        before = self.root / "before"
        self.root = self.root / "after"
        old = {"miner.py": MINER, "validator.py": MINER}
        self.migrated({"validator.py": MINER})
        for name, text in old.items():
            before.mkdir(exist_ok=True)
            (before / name).write_text(text)
        self.assertEqual(verify_repo(self.root, baseline=before).logging_status, "not required")


class FollowedTests(Folder):
    def missing(self, body: str) -> list[int]:
        self.migrated({"miner.py": "import bittensor_v10 as bt\n" + body})
        return [one.line for one in scan_repo(self.root).findings]

    def test_an_annotation_in_quotes(self) -> None:
        self.assertEqual(self.missing('def f(chain: "bt.Subtensor"):\n    chain.nothing_like_it()\n'), [3])
        self.assertEqual(
            self.missing('def f(chain: "Optional[bt.Subtensor]"):\n    chain.nothing_like_it()\n'), [3]
        )
        self.assertEqual(self.missing('def f(chain: "not python("):\n    chain.nothing_like_it()\n'), [])

    def test_what_a_function_of_the_file_returns(self) -> None:
        made = "def make():\n    return bt.Subtensor()\nchain = make()\nchain.nothing_like_it()\n"
        self.assertEqual(self.missing(made), [5])
        said = "def make() -> bt.Subtensor:\n    return x()\nchain = make()\nchain.nothing_like_it()\n"
        self.assertEqual(self.missing(said), [5])
        self.assertEqual(
            self.missing("async def make():\n    return bt.Subtensor()\nmake().nothing_like_it()\n"), []
        )
        other = (
            "def make():\n    if x:\n        return y\n    return bt.Subtensor()\nmake().nothing_like_it()\n"
        )
        self.assertEqual(self.missing(other), [])


if __name__ == "__main__":
    unittest.main()
