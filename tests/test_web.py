"""The web page (web/): what it shows is what the command line says."""

from __future__ import annotations

import base64
import contextlib
import dataclasses
import datetime
import gzip
import hashlib
import importlib.util
import io
import json
import re
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock
from urllib.parse import urlsplit

from auditor import files
from auditor.__main__ import main
from auditor.chain import NETWORKS
from auditor.launch import launch_board, to_dict
from auditor.migrate.apply import apply_repo
from auditor.migrate.deps import find_locks
from tests.fake_chain import Chain

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
DEMO = ROOT / "examples" / "v10-subnet"


def load(name: str):
    """A module of web/, which is no package."""
    spec = importlib.util.spec_from_file_location(f"web_{name}", WEB / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


job, build = load("job"), load("build")


def command(*args: str) -> str:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        main(list(args))
    return out.getvalue()


def places(shown: dict, *states: str) -> list[dict]:
    return [{"path": file["path"], **place} for file in shown["files"] for place in file["places"]
            if place["state"] in states]


class ChainTests(unittest.TestCase):
    """The board on the page is the command line's."""

    def send(self, chain: Chain, network: str = "finney"):
        def send(address: str, body: str) -> str:
            self.assertEqual(address, NETWORKS[network])
            asked = json.loads(body)
            return json.dumps({"result": chain(asked["method"], asked["params"])})
        return send

    def test_the_board(self) -> None:
        folder = ROOT / "examples" / "fixtures" / "complete"
        chain = Chain(7, repository="https://github.com/Owner/Subnet", version_key=5, nodes=(1, 10005000))
        told = job.subnet(7, self.send(chain))
        self.assertEqual(json.loads(told)["named"], "owner/subnet")
        shown = json.loads(job.answer(folder, lambda step: None, told, "https://github.com/owner/subnet"))["board"]
        same = to_dict(launch_board(folder, 7, ask=chain, target="https://github.com/owner/subnet", threshold=80))
        self.assertEqual(shown, json.loads(json.dumps(same)))
        self.assertIsNone(job.check(folder)["board"])

    def test_the_test_network(self) -> None:
        told = json.loads(job.subnet(7, self.send(Chain(7), "test"), "test"))
        self.assertEqual((told["netuid"], told["network"]), (7, "test"))
        self.assertEqual(json.loads(job.subnet(7, self.send(Chain(7))))["network"], "finney")

    def test_what_goes_wrong_is_said(self) -> None:
        with self.assertRaisesRegex(job.Refused, "no subnet 8 on the main network. If it is on the test network, choose that beside"):
            job.subnet(8, self.send(Chain(7)))
        with self.assertRaisesRegex(job.Refused, r"^There is no subnet 8 on the test network\.$"):
            job.subnet(8, self.send(Chain(7), "test"), "test")
        with self.assertRaisesRegex(job.Refused, "^The chain could not be reached"):
            job.subnet(7, mock.Mock(side_effect=RuntimeError("NetworkError: send")))
        with self.assertRaisesRegex(job.Refused, "^The node gave no answer that can be read"):
            job.subnet(7, lambda address, body: "<html>")
        self.assertEqual(json.loads(job.subnet(7, self.send(Chain(7))))["named"], "")


class JobTests(unittest.TestCase):
    def repo(self, files: dict[str, str]) -> Path:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for name, text in files.items():
            path = Path(tmp.name, name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        return Path(tmp.name)

    def test_it_says_what_the_command_line_says(self) -> None:
        for folder in (DEMO, ROOT / "examples" / "fixtures" / "complete"):
            with self.subTest(folder=folder.name), tempfile.TemporaryDirectory() as tmp:
                shown = job.check(folder)
                patch = Path(tmp, "p.diff")
                plan = json.loads(command("migrate", "apply", str(folder), "--adapter", "--json", "--diff", str(patch)))
                audit = json.loads(command(str(folder), "--json", "--threshold", "80"))
                self.assertEqual(shown["summary"], plan["summary"])
                self.assertEqual(shown["patch"], patch.read_bytes().decode("utf-8") if patch.exists() else "")
                self.assertEqual([one["message"] for one in plan["remaining"]],
                                 [one["why"] for one in places(shown, "left")])
                self.assertEqual(shown["audit"]["percent"], audit["percent"])
                self.assertEqual(shown["audit"]["exit_code"], audit["exit_code"])
                self.assertEqual(shown["audit"]["checks"], audit["checks"])

    def test_every_place_is_counted_once(self) -> None:
        shown = job.check(DEMO)
        self.assertEqual(len(places(shown, "fixed", "left")), shown["summary"]["findings_before"])
        self.assertEqual(len(places(shown, "left")), shown["summary"]["findings_after"])
        self.assertGreater(shown["summary"]["findings_before"], shown["summary"]["findings_after"])

    def test_what_is_left_stands_at_its_line_in_the_owners_file(self) -> None:
        # The patch makes two lines of the import, so everything below it moves in the changed file.
        root = self.repo({
            "neurons/miner.py": "import bittensor as bt, os\n\n\naxon = bt.Axon()\nchain = bt.ProxyType()\n",
        })
        shown = job.check(root)
        self.assertEqual([(one["line"], one["code"], one["state"]) for one in places(shown, "fixed", "left")],
                         [(4, "axon = bt.Axon()", "fixed"), (5, "chain = bt.ProxyType()", "left")])
        self.assertIn("+import os", shown["patch"])
        self.assertEqual(shown["files"][0]["lines"], 5)

    def test_a_name_that_is_left_of_a_long_import_stands_at_its_own_line(self) -> None:
        # The patch makes one line of the five, and another one for the name that it cannot help with.
        root = self.repo({
            "neurons/miner.py": "from bittensor import (\n    NeuronInfo,\n    AxonInfo,\n    __nowhere__,\n)\n",
        })
        shown = job.check(root)
        self.assertEqual([(one["line"], one["state"]) for one in places(shown, "fixed", "left")],
                         [(2, "fixed"), (3, "fixed"), (4, "left")])

    def test_what_the_patch_would_bring_to_light_is_shown_too(self) -> None:
        # Nothing here is known to do so, but a place must never get lost on its way to the page.
        root = self.repo({"neurons/miner.py": "import bittensor as bt\naxon = bt.Axon()\nprint(axon)\n"})
        plan = apply_repo(root, adapter=True)
        new = dataclasses.replace(plan.before.findings[0], line=3, message="new")
        plan = dataclasses.replace(plan, remaining=[new])
        with mock.patch.object(job, "apply_repo", lambda *_args, **_options: plan):
            shown = job.check(root)
        self.assertEqual([(one["line"], one["state"], one["why"]) for one in places(shown, "left")], [(3, "left", "new")])

    def test_it_draws_the_outline_of_each_file(self) -> None:
        text = "import bittensor as bt\n\nif bt:\n    axon = bt.Axon(\n\t\tport=1)\n" + "#" * 500
        shown = job.check(self.repo({"neurons/miner.py": text}))
        self.assertEqual(shown["files"][0]["outline"], [0, 22, 0, 0, 0, 6, 4, 19, 8, 15, 0, 120])
        self.assertEqual(shown["files"][0]["lines"], 6)

    def test_it_counts_the_owners_changed_lines_without_the_adapter(self) -> None:
        shown = job.check(self.repo({"neurons/miner.py": "import bittensor as bt\naxon = bt.Axon()\n"}))
        self.assertEqual(shown["change"], {"files": 1, "added": 1, "removed": 1,
                                           "new": ["neurons/bittensor_v10.py", "neurons/bittensor_v10_net.py"]})

    def test_a_repository_without_bittensor(self) -> None:
        shown = job.check(self.repo({"main.py": "print('hello')\n"}))
        self.assertEqual((shown["files"], shown["patch"]), ([], ""))
        self.assertEqual(shown["summary"]["findings_before"], 0)
        self.assertEqual(shown["scanned"], 1)

    def test_it_says_which_step_it_is_at_and_writes_nothing(self) -> None:
        root = self.repo({"neurons/miner.py": "import bittensor as bt\naxon = bt.Axon()\n"})
        steps: list[str] = []
        job.check(root, steps.append)
        self.assertEqual(steps, ["migration", "audit"])
        self.assertEqual([path.name for path in root.rglob("*") if path.is_file()], ["miner.py"])

    def test_it_is_plain_data(self) -> None:
        shown = job.check(DEMO)
        self.assertEqual(json.loads(json.dumps(shown)), shown)
        self.assertEqual((shown["sdk_from"], shown["sdk_to"]), ("10.5.0", "11.3.16"))

    def test_a_zip_is_opened_like_a_folder(self) -> None:
        tree = {"neurons/miner.py": b"import bittensor as bt\naxon = bt.Axon()\n", "logo.png": b"x", "node_modules/a.js": b"x"}
        for top in ("", "subnet-main/"):  # GitHub puts everything into one folder
            with self.subTest(top=top), tempfile.TemporaryDirectory() as tmp:
                packed = io.BytesIO()
                with zipfile.ZipFile(packed, "w") as archive:
                    for name, data in tree.items():
                        archive.writestr(zipfile.ZipInfo(top + name, (2026, 12, 1, 10, 0, 0)), data)
                    link = zipfile.ZipInfo(top + "AGENTS.md")
                    link.external_attr = 0o120777 << 16
                    archive.writestr(link, "README.md")
                root = job.unzip(packed.getvalue(), tmp)
                self.assertEqual(root, Path(tmp, top))
                found = {path.relative_to(root).as_posix(): path for path in root.rglob("*") if not path.is_dir()}
                self.assertEqual(set(found), {*tree, "AGENTS.md"})
                self.assertEqual(found["neurons/miner.py"].read_bytes(), tree["neurons/miner.py"])
                self.assertEqual(found["logo.png"].read_bytes(), b"", "only its name matters")
                self.assertTrue(found["AGENTS.md"].is_symlink())
                self.assertEqual(found["neurons/miner.py"].stat().st_mtime, datetime.datetime(2026, 12, 1, 10).timestamp())

    def test_a_zip_that_cannot_be_read_says_why(self) -> None:
        def packed(name: str = "a.py", flag: int = 0) -> bytes:
            out = io.BytesIO()
            with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
                archive.writestr(zipfile.ZipInfo(name), b"#" * 1000)
            data = out.getvalue()
            for sign, place in ((b"PK\3\4", 6), (b"PK\1\2", 8)):  # the flags stand in two places
                at = data.index(sign) + place
                data = data[:at] + bytes([data[at] | flag]) + data[at + 1:]
            return data
        for data, limit, why in ((b"no zip", 9999, "not a zip"), (packed(), 999, "too large"), (packed(flag=1), 9999, "password"),
                                 (packed("../a.py"), 9999, "no files"), (packed("/a.py"), 9999, "no files")):
            with self.subTest(why=why), tempfile.TemporaryDirectory() as tmp:
                with mock.patch.object(job, "ALL", limit), self.assertRaisesRegex(job.Refused, why):
                    job.unzip(data, tmp)
                self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_the_answer_for_the_page_is_text(self) -> None:
        self.assertEqual(json.loads(job.answer(DEMO, lambda step: None)), job.check(DEMO))


class BuildTests(unittest.TestCase):
    """What is put beside the page is this tool, and nothing that was changed on the way."""

    def folder(self) -> Path:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return Path(tmp.name).resolve()  # on macOS it is behind a link

    def test_the_page_gets_the_tool_as_it_is(self) -> None:
        packed = build.pack()
        with zipfile.ZipFile(io.BytesIO(packed)) as archive:
            found = {name: archive.read(name) for name in archive.namelist()}
        tool = {path.relative_to(ROOT).as_posix(): path.read_bytes() for path in (ROOT / "auditor").rglob("*")
                if path.is_file() and "__pycache__" not in path.parts}
        self.assertEqual(found, {**tool, "job.py": (WEB / "job.py").read_bytes()})
        self.assertEqual(build.pack(), packed)

    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_the_page_reads_the_files_that_the_tool_reads(self) -> None:
        root = self.folder()
        names = ("README.md a/B.PY a/.png .gitignore .github/workflows/ci.yml logo.PNG a/x.tar.gz uv.lock Cargo.lock "
                 "poetry.lock a/poetry.lock Pipfile.lock PIPFILE.LOCK pdm.lock pylock.toml yarn.lock package-lock.json "
                 "build/a.py a/dist/b.py x.egg-info/top.txt x.egg-info.py venv/a.py .venv/a.py external/a.py "
                 "auditor-tool/a.py a.b/c.d.e noending a/trailing.").split()
        for name in names:
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text("", encoding="utf-8")
        # as this system's disk has them: Windows drops a last dot, there and on macOS PIPFILE.LOCK is Pipfile.lock
        names = [path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file()]
        repo = files.load_repo(root)
        with mock.patch("auditor.migrate.deps.read_text", lambda path, max_bytes: read.append(path)):
            read: list[Path] = []
            find_locks(repo, "bittensor")
        wanted = {path.as_posix() for path in repo.files} | {path.relative_to(root).as_posix() for path in read}
        code = ("import {isRead} from " + json.dumps((WEB / "source.js").as_uri()) + ";"
                f"console.log(JSON.stringify({json.dumps(names)}.filter((name) => isRead(name, {json.dumps(build.rules())}))))")
        got = subprocess.run(["node", "--input-type=module", "-e", code], capture_output=True, text=True, check=True)
        self.assertEqual(set(json.loads(got.stdout)), wanted)
        self.assertEqual({name for name in names if job.is_read(name)}, wanted, "the same for a zip")

    def test_a_package_is_opened_only_when_its_sum_is_right(self) -> None:
        packed = io.BytesIO()
        with tarfile.open(fileobj=packed, mode="w:gz") as archive:
            for name in ("package/a.wasm", "package/not wanted"):
                info = tarfile.TarInfo(name)
                info.size = 3
                archive.addfile(info, io.BytesIO(b"abc"))
        data = packed.getvalue()
        right = "sha512-" + base64.b64encode(hashlib.sha512(data).digest()).decode()
        out = self.folder()
        package = build.Package("some", "1.0", right, {"a.wasm": "python/a.wasm"})
        build.unpack(data, package, out)
        self.assertEqual([path.relative_to(out).as_posix() for path in out.rglob("*") if path.is_file()], ["python/a.wasm"])
        with self.assertRaisesRegex(SystemExit, "some 1.0"):
            build.unpack(data + b"x", package, out)
        missing = dataclasses.replace(package, files={"b.wasm": "b.wasm"})
        with self.assertRaisesRegex(SystemExit, "b.wasm"):
            build.unpack(data, missing, out)

    def test_sn50_evidence_matches_the_archived_step_and_samples(self) -> None:
        case = json.loads((ROOT / "web/sn50.json").read_text(encoding="utf-8"))
        archive = json.loads(gzip.decompress((ROOT / "web/past.json.gz").read_bytes()))
        step = case["step"]
        moment = datetime.datetime.fromisoformat(case["committed_utc"]).timestamp()
        block, when, before, after, _ = archive["turns"][step["archive_key"]]
        self.assertEqual((block, when, before, after), (
            step["block"], datetime.datetime.fromisoformat(step["utc"]).timestamp(),
            step["previous_block_share"], step["share"],
        ))
        self.assertEqual(round((when - moment) / 60), 34)
        readings = []
        for sample in case["samples"]:
            t, shares, splits = archive["blocks"][sample["block_hash"]]
            self.assertNotIn("50", splits or {})
            self.assertEqual((t, shares["50"]), (datetime.datetime.fromisoformat(sample["utc"]).timestamp(), sample["share"]))
            readings.append((t, shares["50"]))
        self.assertEqual([v for t, v in readings if moment - 14 * 86400 < t < moment], [0] * 28)
        self.assertEqual([v for t, v in readings if t > moment], [0.2176, 0.22, 0.22])

    def test_the_page_is_whole(self) -> None:
        out = self.folder()
        build.page(out, "0123456789abcdef0123456789abcdef01234567")
        text = (out / "index.html").read_text(encoding="utf-8")
        self.assertNotIn("{{", text)
        proof = json.loads((ROOT / "demo-reports" / "chain-proof.json").read_text(encoding="utf-8"))
        self.assertIn(f"{proof['total']:,}", text)
        made = {path.relative_to(out).as_posix() for path in out.rglob("*") if path.is_file()}
        made |= {place for package in build.PACKAGES for place in package.files.values()} | {"example.json", "example.patch"}
        made |= {"bulletin.json", "bulletin.xml", "validators.json", "validators.xml", "rules.json", "rules.xml", "newcomers.json"}  # the programs beside them make them
        asked = set(re.findall(r'(?:src|href)="(?!https?:|[#?]|\./")([^"]+)"', text))
        self.assertIn("bulletin.html?subnets=50", asked)
        # A filtered link still requests the same static asset.
        asked = {urlsplit(link).path for link in asked}
        for path in out.glob("*.js"):
            code = path.read_text(encoding="utf-8")
            asked |= {name.removeprefix("./") for name in re.findall(r'(?:from |Worker\(|fetch\()"([^"]+)"', code)}
        asked |= set(re.findall(r'url\("([^"]+)"\)', (out / "style.css").read_text(encoding="utf-8")))
        self.assertGreater(len(asked), 8)
        self.assertEqual(asked - made, set())
        self.assertFalse([name for name in made if name.endswith((".test.mjs", ".py"))])

    def test_every_browser_test_is_run_before_the_page_goes_out(self) -> None:
        workflow = (ROOT / ".github/workflows/page.yml").read_text(encoding="utf-8")
        line = next(line for line in workflow.splitlines() if "node --test" in line)
        self.assertEqual(line.split(), ["node", "--test", "web/*.test.mjs"])

    def test_a_page_in_another_language_goes_along_without_being_named(self) -> None:
        web, out = self.folder(), self.folder()
        for name in ("job.py", *build.PAGE):
            (web / name).write_bytes((ROOT / "web" / name).read_bytes())
        for name in ("rules.zh.html", "zh.js", "zh-rules.js", "zh.css", "zh.test.mjs", "zh.py", "other.html"):
            (web / name).write_text(name, encoding="utf-8")
        with mock.patch.object(build, "WEB", web):
            build.page(out, "0" * 40)
        made = {path.name for path in out.iterdir()}
        self.assertLessEqual({"rules.zh.html", "zh.js", "zh-rules.js", "zh.css"}, made)
        self.assertFalse({"zh.test.mjs", "zh.py", "other.html"} & made)

    def test_a_page_and_its_chinese_edition_name_each_other(self) -> None:
        editions = sorted(WEB.glob("*.zh.html"))
        self.assertGreaterEqual(len(editions), 5)
        for edition in editions:
            page = WEB / edition.name.replace(".zh.", ".")
            with self.subTest(page=page.name):
                self.assertIn(f'<a lang="zh-Hans" hreflang="zh-Hans" href="{edition.name}">中文</a>', page.read_text(encoding="utf-8"))
                self.assertIn(f'hreflang="en" href="{page.name}"', edition.read_text(encoding="utf-8"))

    def test_the_subnets_that_the_page_offers_come_with_their_list_of_files(self) -> None:
        out, folder = self.folder(), self.folder()
        build.page(out, "0" * 40)
        known = json.loads((out / "tool.json").read_text(encoding="utf-8"))["known"]
        offered = re.findall(r'href="\?repo=https://github.com/([^"]+)/tree/(\w{40})&amp;netuid=\d+"', (out / "index.html").read_text(encoding="utf-8"))
        self.assertEqual({commit: name for name, commit in offered}, known)
        self.assertEqual(len(known), 2)
        (folder / "neurons").mkdir()
        (folder / "neurons" / "a miner \u00e9.py").write_text("one", encoding="utf-8")
        git = ("git", "-C", str(folder), "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false")
        for step in (("init", "-q"), ("add", "-A"), ("commit", "-q", "-m", "one")):
            subprocess.run([*git, *step], check=True)
        build.keep(out, "some/subnet", folder)
        [path] = (out / "known").iterdir()
        kept = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual((kept["name"], kept["sha"]), ("some/subnet", path.stem))
        self.assertGreater(kept["time"], 1_700_000_000_000)
        self.assertEqual(kept["tree"], [{"path": "neurons/a miner \u00e9.py", "mode": "100644", "type": "blob", "size": 3}])

    def test_a_link_to_the_page_has_a_picture(self) -> None:
        text = (WEB / "index.html").read_text(encoding="utf-8")
        said = dict(re.findall(r'<meta (?:property|name)="((?:og|twitter):[\w:]+)" content="([^"]+)">', text))
        self.assertEqual(said["og:image"], said["og:url"] + "preview.png")
        self.assertIn("preview.png", build.PAGE)
        data = (WEB / "preview.png").read_bytes()
        self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
        size = struct.unpack(">II", data[16:24])
        self.assertEqual(size, (int(said["og:image:width"]), int(said["og:image:height"])))
        self.assertLess(len(data), 300_000)

    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_without_javascript_it_names_the_same_command(self) -> None:
        text = (WEB / "index.html").read_text(encoding="utf-8")
        shown = re.search(r"<noscript>.*?<code>(.*?)</code>.*?</noscript>", text, re.S)
        code = ("import {command} from " + json.dumps((WEB / "source.js").as_uri()) + ";"
                "console.log(command('path/to/subnet', ' --write'))")
        got = subprocess.run(["node", "--input-type=module", "-e", code], capture_output=True, text=True, check=True)
        self.assertEqual(shown and shown[1], got.stdout.strip())


if __name__ == "__main__":
    unittest.main()
