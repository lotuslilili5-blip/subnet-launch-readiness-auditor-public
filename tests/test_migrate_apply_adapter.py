"""`migrate apply --adapter`: the adapter's files, the imports, the pins and the report. Offline."""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from auditor.__main__ import main
from auditor.migrate import adapter
from auditor.migrate.apply import KEPT, ApplyResult, apply_repo
from auditor.migrate.rewrite import PIN_FORMAT, PIN_LAST
from auditor.migrate.scan import scan_repo
from auditor.migrate.verify import verify_repo

EXAMPLE = Path(__file__).resolve().parent.parent / "examples" / "v10-subnet"
GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
GIT += ["-c", "core.autocrlf=false"]  # which Git for Windows sets

INIT = '"""A subnet."""\n'
CHAIN = """import bittensor as bt
from bittensor.core.chain_data import AxonInfo


def serving(netuid: int) -> list[AxonInfo]:
    subtensor = bt.Subtensor()
    bt.logging.info(f"at {subtensor.get_current_block()}")
    return [axon for axon in subtensor.metagraph(netuid).axons if axon.is_serving]
"""
SWAPPED = CHAIN.replace(
    "import bittensor as bt\nfrom bittensor.core.chain_data import AxonInfo\n",
    "from pkg import bittensor_v10 as bt\nfrom pkg.bittensor_v10 import AxonInfo\n",
)
MAIN = "from pkg.chain import serving\n\nprint(serving(1))\n"
REPO = {
    "pkg/__init__.py": INIT,
    "pkg/chain.py": CHAIN,
    "main.py": MAIN,
    "requirements.txt": "bittensor==10.5.0\ntorch\n",
}
PINNED = "bittensor>=11.3.16,<11.4\n"
NUMPY = "numpy>=2.0.1,<3.0.0\n"


def run(argv: list[str]) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(argv)
    return code, out.getvalue(), err.getvalue()


class AdapterCase(unittest.TestCase):
    maxDiff = None

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.root = self.tmp / "repo"
        self.root.mkdir()

    def write(self, files: dict[str, str], root: Path | None = None) -> None:
        for rel, text in files.items():
            path = (root or self.root) / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(text.encode("utf-8"))

    def files(self, root: Path | None = None) -> dict[str, str]:
        root = root or self.root
        return {
            path.relative_to(root).as_posix(): path.read_bytes().decode("utf-8")
            for path in sorted(root.rglob("*"))
            if path.is_file() and ".git" not in path.relative_to(root).parts
        }

    def commit(self) -> None:
        for step in (["init", "-q"], ["add", "-A"], ["commit", "-q", "-m", "start"]):
            subprocess.run([*GIT, *step], cwd=self.root, check=True, capture_output=True)

    def apply(self, **options: bool) -> ApplyResult:
        return apply_repo(self.root, adapter=True, **{"write": True, "force": True, **options})


class WriteTests(AdapterCase):
    def test_only_imports_and_requirements_change(self) -> None:
        self.write(REPO)
        result = self.apply()
        self.assertEqual(
            self.files(),
            {
                **REPO,
                "pkg/bittensor_v10.py": adapter.text(adapter.CORE),
                "pkg/chain.py": SWAPPED,
                "requirements.txt": f"{PINNED}{NUMPY}torch\n",
            },
        )
        self.assertEqual((result.written, result.exit_code), (True, 0))
        self.assertEqual((result.remaining, result.follow_up, result.by_hand), ((), (), ()))
        again = self.apply()
        self.assertEqual((again.diff(), again.written, again.exit_code), ("", False, 0))

    def test_what_is_written_passes_scan_and_verify(self) -> None:
        self.write(REPO, self.tmp / "before")
        self.write(REPO)
        self.apply()
        scan = scan_repo(self.root)
        self.assertEqual((scan.findings, scan.notes, scan.exit_code), ((), (), 0))
        self.assertEqual(verify_repo(self.root, baseline=self.tmp / "before").exit_code, 0)

    def test_a_dry_run_writes_nothing_and_its_patch_is_the_change(self) -> None:
        self.write(REPO)
        self.commit()
        code, out, err = run(["migrate", "apply", str(self.root), "--adapter", "--diff", f"{self.tmp}/p"])
        self.assertEqual((self.files(), code, err), (REPO, 0, ""))
        self.assertIn("planned, nothing written", out)
        subprocess.run([*GIT, "apply", f"{self.tmp}/p"], cwd=self.root, check=True, capture_output=True)
        patched = self.files()
        subprocess.run([*GIT, "clean", "-fdq"], cwd=self.root, check=True, capture_output=True)
        subprocess.run([*GIT, "checkout", "-q", "."], cwd=self.root, check=True, capture_output=True)
        self.assertEqual(self.files(), REPO)
        code, _out, err = run(["migrate", "apply", str(self.root), "--adapter", "--write"])
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.files(), patched)

    def test_network_classes_bring_the_second_file_and_its_packages(self) -> None:
        self.write({**REPO, "pkg/miner.py": "import bittensor as bt\n\naxon = bt.Axon()\n"})
        self.apply()
        files = self.files()
        self.assertEqual(files["pkg/bittensor_v10_net.py"], adapter.text(adapter.NET))
        self.assertEqual(
            files["requirements.txt"],
            f"{PINNED}aiohttp>=3.13.4,<4.0\nfastapi>=0.110.1\n{NUMPY}uvicorn>=0.20.0\ntorch\n",
        )

    def test_each_program_gets_its_own(self) -> None:
        own = "from {0}.chain import bt\n\nprint(bt.Subtensor())\n"
        files = {
            f"{side}/{rel}": text.replace("pkg", f"{side}_lib")
            for side in ("miner", "validator")
            for rel, text in {
                "requirements.txt": "bittensor==10.5.0\n",
                f"{side}_lib/__init__.py": "",
                f"{side}_lib/chain.py": CHAIN,
                "main.py": own.format(f"{side}_lib"),
            }.items()
        }
        self.write(files)
        self.assertEqual(self.apply().exit_code, 0)
        after = self.files()
        for side in ("miner", "validator"):
            self.assertIn(f"{side}/{side}_lib/bittensor_v10.py", after)
            self.assertEqual(after[f"{side}/requirements.txt"], PINNED + NUMPY)
        self.assertEqual(len(after), len(files) + 2)

    def test_what_the_adapter_lacks_keeps_the_pin_where_it_is(self) -> None:
        self.write({**REPO, "pkg/pay.py": "import bittensor as bt\n\nbt.Subtensor().add_stake(bt.Wallet())\n"})
        result = self.apply()
        files = self.files()
        self.assertEqual(files["pkg/chain.py"], SWAPPED)
        self.assertIn("from . import bittensor_v10 as bt", files["pkg/pay.py"])
        self.assertEqual(files["requirements.txt"], REPO["requirements.txt"])
        self.assertEqual([finding.path for finding in result.remaining], ["pkg/pay.py", "requirements.txt"])
        declined = [reason for plan in result.plans for _finding, reason in plan.declined]
        self.assertEqual((declined, result.exit_code), ([PIN_LAST.format(count=1)], 1))

    def test_versions_can_stay(self) -> None:
        self.write(REPO)
        result = self.apply(keep_pins=True)
        self.assertEqual(self.files()["requirements.txt"], REPO["requirements.txt"])
        self.assertEqual(self.files()["pkg/chain.py"], SWAPPED)
        self.assertEqual([finding.rule for finding in result.remaining], ["A-DEP-PIN"])
        self.assertEqual([r for plan in result.plans for _f, r in plan.declined], [KEPT])
        self.assertEqual(result.exit_code, 1)
        self.assertEqual(self.apply().exit_code, 0)  # the versions alone, later
        self.assertEqual(self.files()["requirements.txt"], f"{PINNED}{NUMPY}torch\n")

    def test_a_file_that_is_changed_by_hand(self) -> None:
        setup = 'from setuptools import setup\n\nsetup(name="x", install_requires=["bittensor==10.5.0"])\n'
        files = {**REPO, "setup.py": setup}
        del files["requirements.txt"]
        self.write(files)
        result = self.apply()
        self.assertEqual(self.files()["setup.py"], setup)
        self.assertEqual([r for plan in result.plans for _f, r in plan.declined], [PIN_FORMAT])
        (by_hand,) = result.by_hand
        self.assertEqual((by_hand.path, by_hand.reason), ("setup.py", PIN_FORMAT))
        self.assertEqual([need.requirement for need in by_hand.needs], [NUMPY.strip()])

    def test_nothing_to_do(self) -> None:
        self.write({**REPO, "pkg/chain.py": "import bittensor\n\nclient = bittensor.Client()\n"})
        result = self.apply()
        self.assertEqual(result.adapter.copies, ())
        self.assertEqual(self.files()["requirements.txt"], f"{PINNED}torch\n")


class CopyTests(AdapterCase):
    def test_a_changed_copy_is_put_back_and_a_missing_one_made(self) -> None:
        self.write(REPO)
        self.apply()
        core = self.root / "pkg" / adapter.CORE
        core.write_bytes(core.read_bytes().replace(b"42", b"43", 1))
        self.write({"pkg/miner.py": "from pkg.bittensor_v10 import Axon\n\naxon = Axon()\n"})
        result = self.apply()
        self.assertEqual(
            [(copy.path, copy.restored) for copy in result.adapter.copies],
            [("pkg/bittensor_v10.py", True), ("pkg/bittensor_v10_net.py", False)],
        )
        self.assertEqual(self.files()["pkg/bittensor_v10.py"], adapter.text(adapter.CORE))
        self.assertEqual(self.files()["pkg/bittensor_v10_net.py"], adapter.text(adapter.NET))
        self.assertEqual(result.exit_code, 0)

    def test_nothing_changes_when_a_copy_cannot_be_written(self) -> None:
        self.write({**REPO, "neurons/lone.py": CHAIN})  # two copies
        before, opened = self.files(), []

        def full(path: Path, *args: str, **options: str) -> io.TextIOBase:
            opened.append(path)
            if len(opened) == 2:
                raise OSError(28, "No space left on device")
            return open(path, *args, **options)

        with unittest.mock.patch("auditor.migrate.apply.open", full, create=True), self.assertRaises(OSError):
            self.apply()
        self.assertEqual(len(opened), 2)
        self.assertEqual(self.files(), before)

    @unittest.skipUnless(shutil.which("git"), "git is not installed")
    def test_a_copy_that_git_ignores_is_refused(self) -> None:
        self.write({**REPO, ".gitignore": "*_v10.py\n"})
        self.commit()
        code, _out, err = run(["migrate", "apply", str(self.root), "--adapter", "--write"])
        self.assertEqual(code, 3)
        self.assertIn("pkg/bittensor_v10.py is ignored by git", err)
        self.assertEqual(self.files()["pkg/chain.py"], CHAIN)
        code, _out, err = run(["migrate", "apply", str(self.root), "--adapter", "--write", "--force"])
        self.assertEqual((code, err), (0, ""))
        self.assertIn("pkg/bittensor_v10.py", self.files())


class ReportTests(AdapterCase):
    def test_the_report_says_what_goes_where_and_why(self) -> None:
        self.write({**REPO, "neurons/lone.py": "import bittensor as bt\n\nbt.logging.info('x')\n"})
        code, out, _err = run(["migrate", "apply", str(self.root), "--adapter"])
        lines = adapter.text(adapter.CORE).count("\n")
        digest = hashlib.sha256(adapter.data(adapter.CORE)).hexdigest()
        self.assertIn(f"`pkg/bittensor_v10.py`: new, {lines:,} lines, SHA-256 `{digest}`", out)
        self.assertIn("main.py imports it on line 1", out)  # so what is beside it is found too
        self.assertIn("neurons/lone.py", out)
        self.assertIn("nothing else imports it, so it is taken for a script", out)
        self.assertIn(f"added `{NUMPY.strip()}` (neurons/lone.py:1 needs numpy", out)
        self.assertNotIn("def __getattr__", out)  # the adapter's own text is not printed
        self.assertIn("one by one", out)  # images and packages that name each file
        self.assertEqual(code, 0)

    def test_json(self) -> None:
        self.write(REPO)
        code, out, _err = run(["migrate", "apply", str(self.root), "--adapter", "--json"])
        data = json.loads(out)
        self.assertEqual(code, 0)
        self.assertEqual(
            data["adapter"]["files"],
            [
                {
                    "path": "pkg/bittensor_v10.py",
                    "restored": False,
                    "lines": adapter.text(adapter.CORE).count("\n"),
                    "sha256": adapter.sha256(adapter.CORE),
                }
            ],
        )
        (user,) = data["adapter"]["users"]
        self.assertEqual((user["path"], user["module"]), ("pkg/chain.py", "pkg.bittensor_v10"))
        self.assertEqual(data["adapter"]["left"], [])
        self.assertEqual(data["requirements_by_hand"], [])

    def test_what_tests_replace_is_pointed_out(self) -> None:
        self.write({**REPO, "tests/test_chain.py": 'monkeypatch.setattr("bittensor.Subtensor", fake)\n'})
        code, out, _err = run(["migrate", "apply", str(self.root), "--adapter"])
        self.assertIn("## Also check", out)
        self.assertIn("replace it in pkg/bittensor_v10.py instead", out)
        self.assertNotIn("Installing bittensor 10 also installed", out)  # those are declared now
        self.assertEqual(code, 0)
        data = json.loads(run(["migrate", "apply", str(self.root), "--adapter", "--json"])[1])
        self.assertEqual(
            [(note["kind"], note["path"], note["line"]) for note in data["adapter"]["notes"]],
            [("replaced-name", "tests/test_chain.py", 1)],
        )

    def test_why_no_file_takes_it(self) -> None:
        def section(chain: str) -> tuple[int, str]:
            self.write({**REPO, "pkg/chain.py": chain})
            code, out, _err = run(["migrate", "apply", str(self.root), "--adapter"])
            return code, out[out.index("## Adapter") :].split("\n## ")[0]

        code, text = section(
            "import bittensor as bt\nfrom bittensor_wallet import Keypair\n\nbt.SetWeights(1, Keypair)\n"
        )
        self.assertIn("No file takes it.", text)
        self.assertIn("`pkg/chain.py`: it uses SetWeights (line 4), which only bittensor 11 has", text)
        self.assertEqual(code, 1)
        text = section("print('nothing of bittensor')\n")[1]
        self.assertIn("Not needed: no file here uses a name of bittensor that it has.", text)

    def test_a_file_with_code_for_both_is_not_called_finished(self) -> None:
        both = (
            "import bittensor as bt\n\n\ndef new():\n    return bt.Client().subnets.metagraph(1)\n\n\n"
            "def old(s: bt.Subtensor):\n    return s.get_hotkey_owner('5F')\n"
        )
        self.write({**REPO, "pkg/both.py": both})
        code, out, _err = run(["migrate", "apply", str(self.root), "--adapter"])
        why = "it uses subnets.metagraph (line 5), which only bittensor 11 has, so at least part of it is written for 11"
        self.assertIn(f"- `pkg/both.py`: {why}\n", out)
        self.assertIn(
            "`pkg/both.py:9` `return s.get_hotkey_owner('5F')`", out[out.index("## Left for hand work") :]
        )
        self.assertEqual(code, 1)

    def test_options_that_do_not_go_together(self) -> None:
        self.write(REPO)
        code, _out, err = run(["migrate", "apply", str(self.root), "--adapter", "--scaffold"])
        self.assertEqual(code, 3)
        self.assertIn("--scaffold", err)


class ExampleTests(AdapterCase):
    """The example subnet of this repository, from bittensor 10 to 11.3 with one command."""

    def test_the_example_needs_only_its_imports_changed(self) -> None:
        shutil.copytree(EXAMPLE, self.root, dirs_exist_ok=True)
        before = self.files()
        self.assertGreater(len(scan_repo(self.root).findings), 20)
        result = self.apply()
        self.assertEqual((result.remaining, result.exit_code), ((), 0))
        scan = scan_repo(self.root)
        self.assertEqual((scan.findings, scan.exit_code), ((), 0))
        self.assertEqual(verify_repo(self.root, baseline=EXAMPLE).exit_code, 0)
        after = self.files()
        for path, text in before.items():
            if path.endswith(".py"):
                kept = [line for line in text.splitlines() if "bittensor as bt" not in line]
                self.assertEqual(
                    [line for line in after[path].splitlines() if "bittensor_v10" not in line], kept
                )

    def test_the_audit_sees_the_same_subnet(self) -> None:
        shutil.copytree(EXAMPLE, self.root, dirs_exist_ok=True)

        def audit() -> tuple[int, dict[str, object]]:
            code, out, _err = run([str(self.root), "--json"])
            return code, {check["id"]: check["status"] for check in json.loads(out)["checks"]}

        before = audit()
        self.apply()
        self.assertEqual(audit(), before)


@unittest.skipUnless(sys.version_info >= (3, 10), "the adapter needs Python 3.10")
class CircularTests(AdapterCase):
    """A package whose __init__ imports the module that takes names from the copy inside the package."""

    def test_the_changed_program_starts(self) -> None:
        self.write(
            {
                "pkg/__init__.py": "from pkg.chain import now\nfrom pkg.util import NAME\n",
                "pkg/chain.py": "import bittensor as bt\nfrom bittensor import logging\n\n"
                "from .util import NAME\n\n\ndef now():\n    return NAME, bt.__version__, logging.__name__\n",
                "pkg/util.py": 'import bittensor\n\nNAME = "n" if bittensor.logging else ""\n',
                "main.py": "import pkg\n\nprint(*pkg.now())\n",
                "requirements.txt": "bittensor==10.5.0\n",
            }
        )
        self.assertEqual(self.apply().exit_code, 0)
        stub = 'import logging\n\n__version__ = "10.5.0"\n'
        self.write({"bittensor/__init__.py": stub, "yaml.py": "", "numpy.py": ""}, self.tmp / "site")
        program = f"import sys; sys.path[:0] = [{str(self.root)!r}, {str(self.tmp / 'site')!r}]; import main"
        done = subprocess.run([sys.executable, "-I", "-c", program], capture_output=True, text=True)
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "n 10.5.0 logging\n", ""))


if __name__ == "__main__":
    unittest.main()
