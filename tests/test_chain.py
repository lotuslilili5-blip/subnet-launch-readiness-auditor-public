"""What the chain says about a subnet, read without bittensor (auditor/chain.py)."""

from __future__ import annotations

import io
import json
import unittest
from unittest import mock

from auditor.chain import (
    NETWORKS,
    ChainError,
    Subnet,
    endpoint,
    node,
    plain,
    read_subnet,
    result_of,
    storage_key,
    twox,
)
from tests.fake_chain import BLOCK, HASH, Chain, served


class KeyTests(unittest.TestCase):
    def test_a_known_key(self) -> None:
        """System.Events: the key that every Substrate chain has."""
        self.assertEqual(
            (twox(b"System", 2) + twox(b"Events", 2)).hex(),
            "26aa394eea5630e07c48ae0c9558cef780d41e5e16056765bc8461851072c9d7",
        )

    def test_a_long_text(self) -> None:
        """xxHash64 of more than 32 bytes takes another way: these two values are xxhash's own."""
        self.assertEqual(twox(b"a" * 40, 1)[::-1].hex(), "569ea6843111ef03")
        self.assertEqual(twox(bytes(range(100)), 1)[::-1].hex(), "6ac1e58032166597")

    def test_the_number_of_the_subnet_is_in_the_key(self) -> None:
        self.assertTrue(storage_key("Tempo", 258).endswith("0201"))
        self.assertTrue(storage_key("Tempo", 258, "twox64").endswith("0201"))
        self.assertEqual(len(storage_key("Tempo", 1, "blake2")), 2 + 2 * (32 + 16 + 2))


class ReadTests(unittest.TestCase):
    def test_the_settings_of_a_subnet(self) -> None:
        chain = Chain(
            7, version_key=21706, commit_reveal=0, tempo=99, nodes=(10005000, 1, 10005000), price=500_000
        )
        found = read_subnet(chain, 7)
        self.assertEqual((found.block, found.block_hash, found.runtime), (BLOCK, HASH, 602))
        self.assertEqual((found.version_key, found.commit_reveal, found.tempo), (21706, False, 99))
        self.assertEqual((found.exists, found.started_at, found.price), (True, 5_228_683, 500_000))
        self.assertEqual(found.announced, ((10005000, 2), (1, 1)))
        self.assertEqual(Subnet.from_dict(json.loads(json.dumps(found.to_dict()))), found)

    def test_a_setting_that_nobody_changed_has_the_chain_s_default(self) -> None:
        found = read_subnet(Chain(7, name=""), 7)
        self.assertEqual((found.version_key, found.commit_reveal, found.tempo), (0, True, 360))
        self.assertEqual((found.rate_limit, found.places, found.mechanisms), (100, 256, 1))
        self.assertEqual((found.name, found.repository, found.announced), ("", "", ()))

    def test_a_subnet_that_is_not_there(self) -> None:
        self.assertFalse(read_subnet(Chain(7), 8).exists)

    def test_a_value_of_another_length_is_refused(self) -> None:
        for key in (storage_key("Tempo", 7), storage_key("Axons", 7) + "00" * 32):
            chain = Chain(7, nodes=(1,), raw={key: b"\1\2\3"}, runtime=700)
            with self.assertRaisesRegex(ChainError, r"another shape.*runtime 700.*nothing about the subnet"):
                read_subnet(chain, 7)

    def test_an_identity_that_is_cut_short(self) -> None:
        key = storage_key("SubnetIdentitiesV3", 7, "blake2")
        for raw in (b"", b"\x28ab", b"\x03\0\0\0", b"\x04a"):
            with self.subTest(raw), self.assertRaisesRegex(ChainError, "no answer that can be read"):
                read_subnet(Chain(7, raw={key: raw}), 7)

    def test_an_owner_s_text_stays_text(self) -> None:
        found = read_subnet(Chain(7, name="A\n# B <img src=x> `c` | d\x1b[31m", repository="x" * 300), 7)
        self.assertEqual(found.name, "A # B (img src=x) 'c' / d [31m")
        self.assertEqual(len(found.repository), 200)
        self.assertEqual(plain("\u202eabc"), "abc")

    def test_answers_that_are_no_answers(self) -> None:
        for wrong in (None, [], {}, "x", 7, [{}], [{"changes": 3}]):
            for method in (
                "chain_getHeader",
                "state_getRuntimeVersion",
                "state_queryStorageAt",
                "state_getKeysPaged",
            ):
                chain = Chain(7)
                with self.subTest(wrong=wrong, method=method):
                    try:
                        read_subnet(lambda name, params: wrong if name == method else chain(name, params), 7)
                    except ChainError as error:
                        self.assertIn("no answer", str(error))
                    else:  # no keys is an answer: nobody serves an address
                        self.assertEqual((method, wrong), ("state_getKeysPaged", []))

    def test_an_item_without_an_answer_is_not_an_unset_one(self) -> None:
        chain, key = Chain(7, version_key=5), storage_key("WeightsVersionKey", 7)

        def silent(method: str, params: list) -> object:
            answer = chain(method, params)
            if method == "state_queryStorageAt":
                answer[0]["changes"] = [one for one in answer[0]["changes"] if one[0] != key]
            return answer

        with self.assertRaisesRegex(ChainError, "no answer that can be read"):
            read_subnet(silent, 7)

    def test_a_number_that_no_subnet_has(self) -> None:
        for netuid in (-1, 65536):
            with self.assertRaisesRegex(ChainError, "from 0 to 65535"):
                read_subnet(Chain(7), netuid)


class NodeTests(unittest.TestCase):
    def test_networks(self) -> None:
        self.assertEqual(endpoint("finney"), NETWORKS["finney"])
        self.assertEqual(endpoint("wss://host:443"), "https://host:443")
        self.assertEqual(endpoint("ws://127.0.0.1:9944/"), "http://127.0.0.1:9944/")
        for wrong in (
            "main",
            "",
            "file:///etc/passwd",
            "ftp://host",
            "https://",
            "https://a:b@host",
            "http://[",
            "ws://h:x",
        ):
            with (
                self.subTest(wrong),
                self.assertRaisesRegex(ChainError, "network must be one of finney, test, local"),
            ):
                endpoint(wrong)

    def test_a_node_that_is_not_there(self) -> None:
        with self.assertRaisesRegex(ChainError, "cannot be reached.*nothing about it was checked"):
            node("http://127.0.0.1:1")("chain_getFinalizedHead", [])

    def test_a_node_that_answers(self) -> None:
        with served(Chain(7, version_key=9)) as address:
            self.assertEqual(read_subnet(node(address), 7, address).version_key, 9)

    def test_a_busy_node_is_asked_again(self) -> None:
        with mock.patch("auditor.chain.time.sleep") as sleep:
            with served(Chain(7, version_key=9), busy=[429, 503]) as address:
                self.assertEqual(read_subnet(node(address), 7).version_key, 9)
            self.assertEqual(sleep.call_count, 2)
            for busy in ([429] * 4, [404]):
                with served(Chain(7), busy=list(busy)) as address:
                    with self.assertRaisesRegex(ChainError, rf"answers with an error \({busy[0]}\): nothing"):
                        node(address)("chain_getFinalizedHead", [])

    def test_a_node_that_counts_what_it_gives_out_is_given_time(self) -> None:
        """The public archive node answers "rate limit exceeded" with a status of 200."""
        chain, clock, naps, refusals = Chain(7, version_key=9), [1000.0], [], [2]

        class Answer(io.BytesIO):
            def __enter__(self):
                return self

        def sleep(pause: float) -> None:
            naps.append(pause)
            clock[0] += pause

        def opened(request, timeout):
            asked = json.loads(request.data)
            if refusals[0]:
                refusals[0] -= 1
                return Answer(b'{"error": {"code": 1, "message": "Historical work rate limit exceeded"}}')
            return Answer(json.dumps({"result": chain(asked["method"], asked["params"])}).encode())

        with (
            mock.patch("auditor.chain.time.sleep", sleep),
            mock.patch("auditor.chain.time.monotonic", lambda: clock[0]),
            mock.patch("auditor.chain.urllib.request.urlopen", opened),
        ):
            self.assertEqual(read_subnet(node("local"), 7).version_key, 9)
            self.assertGreater(max(naps), 1)  # it gets a rest
            self.assertGreater(len(naps), 2)  # and then one question after the other

            ask = node("local")
            for _ in range(6):  # 15 refusals before each answer: slow, but it goes on
                refusals[0] = 15
                ask("chain_getFinalizedHead", [])

            refusals[0], began = 10_000, clock[0]
            for wait in (
                (40, 70),
                (0, 5),
            ):  # not one answer in all that time; and the next one does not wait again
                with self.assertRaisesRegex(ChainError, "rate limit exceeded"):
                    ask("chain_getFinalizedHead", [])
                self.assertTrue(wait[0] <= clock[0] - began <= wait[1], clock[0] - began)
                began = clock[0]

    def test_an_error_of_the_node(self) -> None:
        with self.assertRaisesRegex(
            ChainError, "can be read: State (gone)".replace("(", r"\(").replace(")", r"\)")
        ):
            result_of('{"error": {"code": 1, "message": "State\\n<gone>"}}')
        for wrong in ("", "[]", "{}", "<html>", '{"error": 3}', " " * 5_000_001):
            with self.assertRaisesRegex(ChainError, "no answer that can be read$"):
                result_of(wrong)


if __name__ == "__main__":
    unittest.main()
