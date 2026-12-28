"""tools/check_owners.py: who could take a subnet over, as the tool works it out, against the node's own answer."""

import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from auditor.chain import storage_key
from tests.fake_votes import account, block_hash
from tests.test_owner import NOW, RIVAL, Locks, lock

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("check_owners", ROOT / "tools" / "check_owners.py")
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)


class Node(Locks):
    """The same, and it can be asked for its own answer: ``king`` is a hotkey, ``conviction`` in alpha."""

    def __init__(self, king, conviction, **more):
        super().__init__(**more)
        self.stored[storage_key("NetworksAdded", 7)] = b"\x01"
        self.king, self.conviction = king, conviction

    def __call__(self, method, params):
        if method == "chain_getFinalizedHead":
            return block_hash(NOW)
        if method == "chain_getHeader":
            return {"number": hex(NOW)}
        if method != "state_call":
            return super().__call__(method, params)
        name, given, at = params
        assert at == block_hash(NOW)
        if name.endswith("get_most_convicted_hotkey_on_subnet"):
            assert given == "0x0700", given
            return "0x01" + account(self.king).hex() if self.king else "0x00"
        assert (
            name.endswith("get_hotkey_conviction") and given == "0x" + account(self.king).hex() + "0700"
        ), params
        return "0x" + round(self.conviction * 1e9 * 2**64).to_bytes(16, "little").hex()


LOCKS = {100: lock(50_000, 50_000), 102: lock(90_000, 60_000)}


class CheckTests(unittest.TestCase):
    def run_it(self, node, *arguments):
        said = io.StringIO()
        with mock.patch.object(tool, "node", return_value=node), contextlib.redirect_stdout(said):
            code = tool.main(list(arguments))
        return code, said.getvalue()

    def test_the_same_answer(self):
        with tempfile.TemporaryDirectory() as tmp:
            place = Path(tmp, "report.json")
            code, said = self.run_it(Node(102, 60_000, lasting=LOCKS), str(place))
            told = json.loads(place.read_text(encoding="utf-8"))
        self.assertEqual(code, 0)
        self.assertIn("1 of 1", said)
        self.assertEqual((told["block"], told["subnets"], told["with_locks"], told["same"]), (NOW, 1, 1, 1))
        self.assertEqual(told["others_have_locked"], 1)

    def test_another_hotkey_has_the_most(self):
        code, said = self.run_it(Node(100, 50_000, lasting=LOCKS))
        self.assertEqual(code, 1)
        self.assertNotIn("subnet 7", said)  # public logs do not point at anybody
        self.assertIn("subnet 7", self.run_it(Node(100, 50_000, lasting=LOCKS), "--names")[1])

    def test_another_conviction(self):
        self.assertEqual(self.run_it(Node(102, 60_100, lasting=LOCKS))[0], 1)

    def test_the_node_sees_a_lock_that_the_tool_does_not(self):
        self.assertEqual(self.run_it(Node(102, 60_000))[0], 1)

    def test_no_locks_anywhere_is_no_success(self):
        code, said = self.run_it(Node(None, 0))
        self.assertEqual(code, 1)
        self.assertIn("too little", said)

    def test_the_rival_is_told_apart(self):
        code, _ = self.run_it(Node(100, 50_000, lasting={100: LOCKS[100]}, owns={100: RIVAL}))
        self.assertEqual(code, 0)


if __name__ == "__main__":
    unittest.main()
