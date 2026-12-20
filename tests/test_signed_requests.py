"""Bittensor 11 signed requests as protocol evidence. Static text only.

The snippets imitate the public shape of ``bittensor.http_auth`` (btauth/1)
and of hand-rolled hotkey-signed headers; nothing here is imported or run.
"""

import shutil
import tempfile
import unittest
from pathlib import Path

from auditor import run_audit
from auditor.report import to_markdown

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "examples/fixtures"


class SignedRequestProtocolTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        shutil.copytree(FIXTURES / "complete", self.root, dirs_exist_ok=True)
        # Remove the fixture's own protocol surface so only the snippet counts.
        (self.root / "protocol.py").unlink()

    def put(self, name, body):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")

    def protocol(self):
        report = run_audit(self.root)
        return report, report.check("protocol")

    def assert_pass(self, name, body, expect):
        self.put(name, body)
        report, check = self.protocol()
        self.assertEqual(check.status, "pass", to_markdown(report))
        self.assertEqual(check.evidence[0].path, name)
        self.assertIn(expect, check.evidence[0].message)
        (self.root / name).unlink()

    def test_baseline_without_any_protocol_surface_fails(self):
        _report, check = self.protocol()
        self.assertEqual(check.status, "fail")

    def test_sdk_http_auth_sign_and_verify_count(self):
        self.assert_pass(
            "client.py",
            "import bittensor as bt\n"
            "def send(wallet, body, receiver):\n"
            "    headers = bt.http_auth.sign(wallet, method='POST', path='/task',\n"
            "                                body=body, receiver_ss58=receiver)\n"
            "    return headers\n",
            "btauth/1 signed request (http_auth.sign)")
        self.assert_pass(
            "server.py",
            "from bittensor import http_auth\n"
            "def check(headers, raw, me):\n"
            "    caller = http_auth.verify(headers, raw, method='POST', path='/task',\n"
            "                              self_hotkey_ss58=me)\n"
            "    return caller.hotkey_ss58\n",
            "btauth/1 signed request")
        self.assert_pass(
            "auth.py",
            "from bittensor.http_auth import verify\n"
            "def check(headers, raw):\n    return verify(headers, raw, method='GET', path='/')\n",
            "btauth/1 signed request")

    def test_hand_rolled_hotkey_signed_headers_count(self):
        self.assert_pass(
            "task_client.py",
            "import hashlib, time\n"
            "class Client:\n"
            "    def _auth(self, method, path, body):\n"
            "        stamp = str(int(time.time()))\n"
            "        payload = f'{method}\\n{path}\\n{hashlib.sha256(body).hexdigest()}\\n{stamp}'\n"
            "        return {\n"
            "            'X-Hotkey': self.key.ss58_address,\n"
            "            'X-Timestamp': stamp,\n"
            "            'X-Signature': self.key.sign(payload.encode()).hex(),\n"
            "        }\n",
            "hotkey-signed request headers")
        self.assert_pass(
            "epistula.py",
            "def headers(keypair, body):\n"
            "    message = body.hex()\n"
            "    return {'Epistula-Version': '2',\n"
            "            'Epistula-Signed-By': keypair.ss58_address,\n"
            "            'Epistula-Request-Signature': '0x' + keypair.sign(message).hex()}\n",
            "hotkey-signed request headers")

    def test_half_signals_names_and_text_do_not_count(self):
        cases = {
            # Header names without any signing call.
            "headers.py": "def h(hotkey, sig):\n    return {'X-Hotkey': hotkey, 'X-Signature': sig}\n",
            # A signing call without hotkey/signature request headers.
            "signer.py": "def s(key, data):\n    return {'payload': data, 'sig': key.sign(data)}\n",
            # Constants and comments only.
            "consts.py": "# uses bittensor.http_auth.sign for btauth/1\n"
                         "HEADER = 'X-Bittensor-Signature'\nOTHER = 'X-Bittensor-Hotkey'\n",
            # An unrelated sign() and verify() on another object.
            "math_utils.py": "import math\ndef f(x):\n    return math.copysign(1, x)\n"
                             "def g(ssl, cert):\n    return ssl.verify(cert)\n",
            # A stub that never builds headers.
            "stub.py": "def _auth(self, method, path, body):\n    pass\n",
        }
        for name, body in cases.items():
            with self.subTest(name=name):
                self.put(name, body)
                _report, check = self.protocol()
                self.assertNotEqual(check.status, "pass", name)
                (self.root / name).unlink()

    def test_signed_requests_in_tests_do_not_count(self):
        self.put("tests/test_client.py",
                 "import bittensor as bt\n"
                 "def test_sign(wallet):\n"
                 "    assert bt.http_auth.sign(wallet, method='GET', path='/', body=b'')\n")
        _report, check = self.protocol()
        self.assertNotEqual(check.status, "pass")


if __name__ == "__main__":
    unittest.main()
