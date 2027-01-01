"""What the chain says about a subnet, read without bittensor (auditor/chain.py)."""

from __future__ import annotations

import contextlib
import http.client
import io
import json
import unittest
import urllib.error
from concurrent.futures import ThreadPoolExecutor
from time import monotonic as real_time  # the tests replace both in the module
from time import sleep as really_sleep
from unittest import mock

from auditor.chain import (
    AT_ONCE,
    KNOWN_RUNTIME,
    NETWORKS,
    ChainError,
    Split,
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
        self.assertEqual((found.block, found.block_hash, found.runtime), (BLOCK, HASH, KNOWN_RUNTIME))
        self.assertEqual((found.version_key, found.commit_reveal, found.tempo), (21706, False, 99))
        self.assertEqual((found.exists, found.started_at, found.price), (True, 5_228_683, 500_000))
        self.assertEqual(found.announced, ((10005000, 2), (1, 1)))
        self.assertEqual(Subnet.from_dict(json.loads(json.dumps(found.to_dict()))), found)

    def test_a_setting_that_nobody_changed_has_the_chain_s_default(self) -> None:
        found = read_subnet(Chain(7, name=""), 7)
        self.assertEqual((found.version_key, found.commit_reveal, found.tempo), (0, True, 360))
        self.assertEqual((found.rate_limit, found.places, found.mechanisms), (100, 256, 1))
        self.assertEqual((found.name, found.repository, found.announced), ("", "", ()))

    def test_who_gets_the_rewards(self) -> None:
        burning = Split(0.9446, 0.0, 0.0, 0.0554, 0.0)
        found = read_subnet(Chain(7, split=burning, withheld=0.25, recycles=True), 7)
        self.assertEqual((found.split, found.withheld, found.recycles), (burning, 0.25, True))
        self.assertEqual(found.to_dict()["split"]["burned"], 0.9446)
        self.assertEqual(Subnet.from_dict(json.loads(json.dumps(found.to_dict()))), found)
        self.assertIsNone(read_subnet(Chain(7, split=None), 7).split)  # a chain that does not have it yet
        for name, value in (("SubnetEmissionWeights", b"\x10" + bytes(32)), ("MinerBurned", bytes(8))):
            with self.assertRaisesRegex(ChainError, f"{name} has another shape"):
                read_subnet(Chain(7, raw={storage_key(name, 7): value}), 7)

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
        self.assertEqual(
            plain("[Claim](https://here)"), "[Claim] (https://here)"
        )  # no link that shows other words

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


class Archive:
    """A node that counts: how many requests come in a minute, and how much of the past it gives out.

    Its clock runs two hundred times as fast as ours.
    """

    FAST = 200

    def __init__(self, several=None, wrong=None, work=10**9, requests=10**9, rest=60) -> None:
        self.several, self.wrong, self.work, self.requests, self.rest = (
            several,
            wrong or {},
            work,
            requests,
            rest,
        )
        self.began, self.filled = real_time(), 0.0
        self.sizes, self.bodies, self.naps, self.answered, self.times = [], [], [], [], []
        self.refused = 0

    @property
    def clock(self) -> float:
        return (real_time() - self.began) * self.FAST

    @contextlib.contextmanager
    def at_work(self):
        with (
            mock.patch("auditor.chain.time.sleep", self.sleep),
            mock.patch("auditor.chain.time.monotonic", lambda: self.clock),
            mock.patch("auditor.chain.urllib.request.urlopen", self.opened),
        ):
            yield

    def sleep(self, pause: float) -> None:
        self.naps.append(pause)
        really_sleep(pause / self.FAST)

    def opened(self, request, timeout):
        really_sleep(0.4 / self.FAST)
        body = json.loads(request.data)
        self.bodies.append(body)
        self.sizes.append(len(body) if isinstance(body, list) else 1)
        self.times = [one for one in self.times if one > self.clock - 60]
        if len(self.times) >= (self.requests if self.refused == 0 else 100 * bool(self.requests)):
            self.refused += 1
            raise self.error(429, {"Retry-After": str(self.rest)})
        self.times.append(self.clock)
        if isinstance(body, list) and self.several is not None:
            if isinstance(self.several, int):
                raise self.error(self.several, {})
            return io.BytesIO(self.several)
        told = [self.answer(one) for one in body] if isinstance(body, list) else self.answer(body)
        return io.BytesIO(json.dumps(told[::-1] if isinstance(told, list) else told).encode())  # in any order

    def error(self, code: int, headers: dict) -> urllib.error.HTTPError:
        return urllib.error.HTTPError("http://node", code, "no", headers, io.BytesIO(b""))

    def answer(self, asked: dict) -> dict:
        number = asked["params"][0]
        self.work += int((self.clock - self.filled) * 2)
        self.filled = self.clock
        if self.work <= 0:
            return {"id": asked["id"], "error": {"message": "Historical work rate limit exceeded"}}
        self.work -= 1
        if number in self.wrong:
            return {"id": asked["id"], "error": {"message": self.wrong[number]}}
        self.answered.append(number)
        return {"id": asked["id"], "result": f"{asked['method']} {number}"}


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

    def test_what_is_asked_at_once_goes_out_together(self) -> None:
        """A public node counts the requests from one address: two hundred questions must not be two hundred."""
        told = Archive()
        with told.at_work(), ThreadPoolExecutor(AT_ONCE) as pool:
            ask = node("local")
            found = list(pool.map(lambda number: ask("state_get", [number]), range(200)))
        self.assertEqual(found, [f"state_get {number}" for number in range(200)])  # to each its own answer
        self.assertLess(len(told.sizes), 100)
        self.assertEqual(sum(told.sizes), 200)

    def test_a_few_that_ask_one_thing_after_the_other_share_their_requests(self) -> None:
        told = Archive()
        with told.at_work(), ThreadPoolExecutor(6) as pool:
            ask = node("local")
            list(
                pool.map(
                    lambda first: [ask("state_get", [first + step]) for step in range(20)], range(0, 600, 100)
                )
            )
        self.assertEqual(sum(told.sizes), 120)
        self.assertLess(len(told.sizes), 60)

    def test_one_question_goes_out_as_it_always_did(self) -> None:
        told = Archive()
        with told.at_work():
            node("local")("state_get", [1])
        self.assertEqual(told.bodies, [{"jsonrpc": "2.0", "id": 1, "method": "state_get", "params": [1]}])

    def test_a_node_that_takes_only_one_question_at_a_time(self) -> None:
        for wrong in (b'{"error": {"code": -32600, "message": "batches are off"}}', b"", b"[]", 400, 413):
            with self.subTest(wrong):
                told = Archive(several=wrong)
                with told.at_work(), ThreadPoolExecutor(AT_ONCE) as pool:
                    ask = node("local")
                    found = list(pool.map(lambda number: ask("state_get", [number]), range(30)))
                self.assertEqual(found, [f"state_get {number}" for number in range(30)])
                self.assertLess(sum(size > 1 for size in told.sizes), 5)  # it is not tried again and again

    def test_an_error_goes_to_the_one_who_asked(self) -> None:
        told = Archive(wrong={3: "State already discarded"})
        with told.at_work(), ThreadPoolExecutor(AT_ONCE) as pool:
            ask = node("local")
            asked = [pool.submit(ask, "state_get", [number]) for number in range(8)]
            for number, one in enumerate(asked):
                if number == 3:
                    with self.assertRaisesRegex(ChainError, "can be read: State already discarded"):
                        one.result()
                else:
                    self.assertEqual(one.result(), f"state_get {number}")

    def test_only_what_was_refused_is_asked_again(self) -> None:
        told = Archive(work=20)
        with told.at_work(), ThreadPoolExecutor(AT_ONCE) as pool:
            ask = node("local")
            found = list(pool.map(lambda number: ask("state_get", [number]), range(60)))
        self.assertEqual(found, [f"state_get {number}" for number in range(60)])
        self.assertEqual(sorted(told.answered), list(range(60)))  # none of them twice
        self.assertGreater(told.clock, 15)  # two in a second, once the store is empty

    def test_a_slow_node_gets_full_portions(self) -> None:
        """Eight that ask one thing after the other: four of their questions go out every two seconds, not one."""
        told = Archive(work=4)
        with told.at_work(), ThreadPoolExecutor(8) as pool:
            ask = node("local")
            list(
                pool.map(
                    lambda first: [ask("state_get", [first + step]) for step in range(9)], range(0, 80, 10)
                )
            )
        late = told.sizes[len(told.sizes) // 2 : -3]
        self.assertGreater(sum(late) / len(late), 3, told.sizes)

    def test_a_node_that_names_the_rest_gets_it(self) -> None:
        """The archive node: 429, "Too many requests from this source", Retry-After: 60."""
        told = Archive(requests=5)
        with told.at_work():
            ask = node("local")
            found = [ask("state_get", [number]) for number in range(80)]
        self.assertEqual(found, [f"state_get {number}" for number in range(80)])
        self.assertEqual(told.refused, 1)  # it was asked again once, after the rest, and then slowly enough
        self.assertTrue(50 < max(told.naps) <= 60, told.naps)

    def test_the_rest_is_for_all_who_ask(self) -> None:
        """Requests that were under way when the first one was refused are no new refusals."""
        told = Archive(requests=5)
        with told.at_work(), ThreadPoolExecutor(AT_ONCE) as pool:
            ask = node("local")
            found = list(pool.map(lambda number: ask("state_get", [number]), range(300)))
        self.assertEqual(found, [f"state_get {number}" for number in range(300)])
        self.assertLess(told.refused, 6)

    def test_who_was_refused_once_is_not_slow_for_ever(self) -> None:
        """Eight hundred questions after one refusal: four every two seconds would take 400 seconds."""
        told = Archive(requests=5)
        with told.at_work(), ThreadPoolExecutor(AT_ONCE) as pool:
            ask = node("local")
            found = list(pool.map(lambda number: ask("state_get", [number]), range(800)))
            took = told.clock
        self.assertEqual(found, [f"state_get {number}" for number in range(800)])
        self.assertLess(
            told.refused, 6
        )  # and it is not refused again for that: at most a hundred in a minute
        self.assertLess(took, 250)

    def test_a_rest_that_is_too_long(self) -> None:
        told = Archive(requests=0, rest=3600)
        with told.at_work():
            with self.assertRaisesRegex(ChainError, r"\(429\).*3600 seconds.*nothing about it was checked"):
                node("local")("state_get", [1])
        self.assertEqual(told.naps, [])

        told = Archive(requests=0)  # it promises 60 seconds again and again
        with told.at_work():
            ask = node("local")
            with self.assertRaisesRegex(ChainError, r"\(429\)"):
                ask("state_get", [1])
            self.assertTrue(100 < sum(told.naps) < 200, told.naps)
            slept = len(told.naps)
            with self.assertRaisesRegex(ChainError, r"\(429\)"):
                ask("state_get", [1])
            self.assertLess(
                sum(told.naps[slept:]), 5
            )  # no rest again; the clock would tell how fast the machine is

    def test_an_answer_that_breaks_off(self) -> None:
        with (
            mock.patch("auditor.chain.time.sleep"),
            mock.patch("auditor.chain.urllib.request.urlopen", side_effect=http.client.IncompleteRead(b"[")),
            ThreadPoolExecutor(4) as pool,
        ):
            ask = node("local")
            for one in [pool.submit(ask, "state_get", [number]) for number in range(4)]:
                with self.assertRaisesRegex(ChainError, "cannot be reached"):
                    one.result(timeout=10)

    def test_a_connection_that_breaks_is_made_again(self) -> None:
        """A node far away drops one now and then: a minute of reading is not thrown away for it."""
        broken = [
            http.client.IncompleteRead(b"["),
            http.client.RemoteDisconnected("gone"),
            TimeoutError("The read operation timed out"),
            urllib.error.URLError(ConnectionResetError(104, "reset")),
        ]
        for one in broken:
            answers = [one, io.BytesIO(b'{"id": 1, "result": "here"}')]
            with (
                self.subTest(repr(one)),
                mock.patch("auditor.chain.time.sleep") as sleep,
                mock.patch("auditor.chain.urllib.request.urlopen", side_effect=answers),
            ):
                self.assertEqual(node("local")("state_get", [1]), "here")
                self.assertEqual(sleep.call_count, 1)

    def test_a_connection_that_breaks_every_time_is_given_up(self) -> None:
        for one, times in (
            (ConnectionResetError(104, "reset"), 3),
            (urllib.error.URLError(ConnectionRefusedError(111, "refused")), 1),  # nobody is there: at once
            (urllib.error.URLError(OSError("Tunnel connection failed: 403 Forbidden")), 1),
        ):
            with (
                self.subTest(repr(one)),
                mock.patch("auditor.chain.time.sleep"),
                mock.patch("auditor.chain.urllib.request.urlopen", side_effect=one) as opened,
                self.assertRaisesRegex(ChainError, "cannot be reached.*nothing about it was checked"),
            ):
                node("local")("state_get", [1])
            self.assertEqual(opened.call_count, times)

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
