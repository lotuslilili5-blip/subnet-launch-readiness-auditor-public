"""Run the real why command against pinned archive replies, with sockets disabled."""

from contextlib import redirect_stdout
import gzip
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "examples" / "why-offline"


class OfflineWhy(unittest.TestCase):
    def replay(self, folder=DEMO, **more):
        return subprocess.run(
            [sys.executable, str(folder / "run.py")],
            cwd=ROOT,
            env={**os.environ, "PYTHONPATH": str(ROOT), **more},
            capture_output=True,
            encoding="utf-8",
            timeout=10,
        )

    def test_reproduces_both_original_reports_without_network(self):
        result = self.replay()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("9.7 times as much as before: 2.3 → 22.2 alpha a day", result.stdout)
        self.assertIn("| The subnet's owner | 89.9 % |", result.stdout)
        self.assertIn("It took its place in block 9,836,197", result.stdout)
        self.assertEqual(result.stdout.count("## Is its place in danger?"), 2)
        rows = [
            json.loads(line.split("`")[1])
            for line in result.stdout.splitlines()
            if line.startswith(("- then: `", "- now: `", "- attribution: `"))
        ]
        self.assertEqual(
            rows,
            [
                dict(block=9835959, uid=None, place_taken_in_block=None, rao_of_alpha=0),
                dict(block=9836319, uid=14, place_taken_in_block=9836197, rao_of_alpha=0),
                dict(same_place=False, part_by_the_scores=None, scores=[]),
            ],
        )
        self.assertIn("Not compared, as it is not known to have held one and the same place", result.stdout)

    def test_a_pipe_on_windows_gets_every_sign(self):
        plain, windows = self.replay(), self.replay(PYTHONIOENCODING="cp1252")
        self.assertEqual(windows.returncode, 0, windows.stderr)
        self.assertEqual(windows.stdout, plain.stdout)

    def test_changed_recording_stops_before_either_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "example"
            shutil.copytree(DEMO, folder)
            path = sorted(folder.glob("*.gz"))[-1]
            data = bytearray(path.read_bytes())
            data[len(data) // 2] ^= 1
            path.write_bytes(data)
            result = self.replay(folder)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("checksum", result.stderr)
            self.assertFalse(result.stdout)

    def ask_again(self, changed=None):
        """The runner's ``--ask-the-chain`` with a node that says what was recorded, but for ``changed``."""
        spec = importlib.util.spec_from_file_location("why_offline_run", DEMO / "run.py")
        run = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(run)
        replies = {}
        for net in (105, 68):
            for method, params, reply in json.loads(
                gzip.decompress((DEMO / f"sn{net}.json.gz").read_bytes())
            ):
                if method == "state_queryStorageAt":  # a node does not promise the order of the keys
                    reply = [{**one, "changes": one["changes"][::-1]} for one in reply]
                replies[json.dumps([method, params])] = reply
        for asked in changed or ():
            replies[asked] = "0x00"
        from auditor import why

        said = io.StringIO()
        with (
            patch.object(
                why, "node", return_value=lambda method, params: replies[json.dumps([method, params])]
            ),
            redirect_stdout(said),
        ):
            return run.main(["--ask-the-chain"]), said.getvalue()

    def test_the_recording_can_be_held_against_the_chain(self):
        code, said = self.ask_again()
        self.assertEqual(code, 0)
        self.assertIn(
            "Subnet 105: 112 of 112 recorded replies are what the public archive answers now.", said
        )
        self.assertIn("Subnet 68: 55 of 55 recorded replies are what the public archive answers now.", said)
        code, said = self.ask_again([json.dumps(["chain_getBlockHash", [9836319]])])
        self.assertEqual(code, 1)
        self.assertIn("Subnet 68: 54 of 55 recorded replies", said)
        self.assertIn("another answer: chain_getBlockHash [9836319]", said)

    def test_without_a_network_the_comparison_says_so(self):
        result = subprocess.run(
            [sys.executable, str(DEMO / "run.py"), "--ask-the-chain"],
            cwd=ROOT,
            env={**os.environ, "https_proxy": "http://127.0.0.1:9", "HTTPS_PROXY": "http://127.0.0.1:9"},
            capture_output=True,
            encoding="utf-8",
            timeout=60,
        )
        self.assertEqual(result.returncode, 1)
        self.assertRegex(
            result.stderr, r"^Replay failed: the chain cannot be reached at https://\S+: nothing"
        )
        self.assertFalse(result.stdout)

    def test_genuine_rpc_pairs_and_pinned_blocks(self):
        for net, blocks in ((105, (9839882, 9847082)), (68, (9835959, 9836319))):
            path = DEMO / f"sn{net}.json.gz"
            self.assertLessEqual(path.stat().st_size, 2_000_000)
            rows = json.loads(gzip.decompress(path.read_bytes()))
            self.assertEqual({m for m, _, _ in rows}, {"chain_getBlockHash", "state_queryStorageAt"})
            for block in blocks:
                [at] = [
                    reply
                    for method, params, reply in rows
                    if method == "chain_getBlockHash" and params == [block]
                ]
                self.assertRegex(at, "^0x[0-9a-f]{64}$")
                self.assertIn(at, (DEMO / "README.md").read_text(encoding="utf-8"))
                self.assertTrue(any(m == "state_queryStorageAt" and p[1] == at for m, p, _ in rows))

    def test_socket_creation_is_blocked_during_the_command(self):
        # Exercise the live guard inside the actual command, in a separate interpreter.
        script = """
import runpy, socket, sys
from unittest.mock import patch
from auditor import why

def probe(args):
    socket.socket()
    raise AssertionError("socket creation was allowed")

path = sys.argv.pop()
with patch.object(why, "main", probe):
    runpy.run_path(path, run_name="__main__")
"""
        result = subprocess.run(
            [sys.executable, "-c", script, str(DEMO / "run.py")],
            cwd=ROOT,
            text=True,
            capture_output=True,
            timeout=10,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("offline replay blocked socket.", result.stderr)
