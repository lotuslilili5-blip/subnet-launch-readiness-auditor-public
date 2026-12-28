"""tools/check_scores.py: the miners' pay worked out from the validators' scores, against what the chain wrote down."""

import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.fake_votes import HEAD, Together, Votes

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("check_scores", ROOT / "tools" / "check_scores.py")
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)

POWERS = {0: 0.6, 1: 0.4}


def subnet(netuid, booked, given=None, **more):
    given = {0: {2: 1}, 1: {2: 1}} if given is None else given
    return Votes([1, 2, 3, 4], POWERS, given, booked, netuid=netuid, **more)


class CheckTests(unittest.TestCase):
    def run_it(self, *subnets, arguments=()):
        said = io.StringIO()
        with (
            mock.patch.object(tool, "node", return_value=Together(*subnets)),
            contextlib.redirect_stdout(said),
        ):
            code = tool.main(list(arguments))
        return code, said.getvalue()

    def test_all_the_same(self):
        with tempfile.TemporaryDirectory() as tmp:
            place = Path(tmp, "report.json")
            code, said = self.run_it(
                subnet(1, {2: 1.0}), subnet(2, {2: 1.0}, single=True), arguments=[str(place)]
            )
            told = json.loads(place.read_text(encoding="utf-8"))
        self.assertEqual(code, 0)
        self.assertIn("2 of 2: what the tool works out", said)
        self.assertEqual((told["block"], told["subnets"], told["compared"], told["same"]), (HEAD, 2, 2, 2))
        self.assertEqual(told["who_decides"], {"owner": 1, "other": 0, "several": 0, "single": 1, "none": 0})

    def test_the_chain_pays_by_another_rule(self):
        code, said = self.run_it(subnet(1, {2: 1.0}), subnet(2, {2: 0.9, 3: 0.1}))
        self.assertEqual(code, 1)
        self.assertIn("1 of 2:", said)
        self.assertNotIn("subnet 2", said)  # public logs do not point at anybody
        self.assertIn(
            "subnet 2, mechanism 0: 10.0% of the pay differs",
            self.run_it(subnet(2, {2: 0.9, 3: 0.1}), arguments=["--names"])[1],
        )

    def test_hardly_anything_to_compare_is_no_success(self):
        code, said = self.run_it(subnet(1, {2: 1.0}), subnet(2, None), subnet(3, None))
        self.assertEqual(code, 1)
        self.assertIn("Not compared: 2", said)
        self.assertIn("too little", said)
        self.assertEqual(self.run_it(subnet(2, None))[0], 1)


if __name__ == "__main__":
    unittest.main()
