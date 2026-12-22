"""The provider client of `migrate ai`, against local fake servers. Offline."""

import json
import os
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

from auditor.migrate import llm
from auditor.migrate.llm import ANTHROPIC_VERSION, ProviderError, complete, endpoint_from
from auditor.model import AuditError

KEY = "INVALID-TEST-ONLY-NOT-A-CREDENTIAL"


class FakeServer:
    """A local HTTP server that answers each POST with the next scripted reply.

    A reply is ``(status, headers, body)`` (body: dict as JSON, str or bytes) or a
    callable taking the recorded request and returning one. The last reply is
    repeated once the script runs out. Every request is recorded as
    ``{"path", "headers" (lower-cased), "body" (parsed JSON or raw text)}``.
    """

    def __init__(self, *replies):
        self.replies = list(replies)
        self.requests = []
        server = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802 (http.server's name)
                raw = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode("utf-8")
                try:
                    body = json.loads(raw)
                except ValueError:
                    body = raw
                request = {"path": self.path, "headers": {k.lower(): v for k, v in self.headers.items()}, "body": body}
                server.requests.append(request)
                reply = server.replies.pop(0) if len(server.replies) > 1 else server.replies[0]
                if callable(reply):
                    reply = reply(request)
                status, headers, payload = reply
                data = json.dumps(payload).encode() if isinstance(payload, (dict, list)) else (
                    payload.encode() if isinstance(payload, str) else payload)
                self.send_response(status)
                for name, value in headers.items():
                    self.send_header(name, value)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):  # noqa: N802 - a followed redirect arrives as a GET
                self.do_POST()

            def log_message(self, *args):
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)

    @property
    def url(self):
        return f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.httpd.shutdown()
        self.httpd.server_close()


def anthropic_reply(text, stop="end_turn", extra=()):
    content = [*extra, {"type": "text", "text": text}]
    return 200, {"Content-Type": "application/json"}, {
        "id": "msg_test", "type": "message", "role": "assistant", "model": "m", "content": content,
        "stop_reason": stop, "usage": {"input_tokens": 1, "output_tokens": 1},
    }


def openai_reply(text, finish="stop"):
    return 200, {"Content-Type": "application/json"}, {
        "id": "c1", "object": "chat.completion",
        "choices": [{"index": 0, "message": {"role": "assistant", "content": text}, "finish_reason": finish}],
    }


class EndpointTests(unittest.TestCase):
    def test_http_only_for_loopback(self):
        for base in ("http://example.com", "https://user:pw@example.com", "https://example.com/v1?x=1",
                     "https://example.com/v1#f", "ftp://example.com", "https://"):
            with self.subTest(base=base), self.assertRaises(AuditError):
                endpoint_from("openai", "m", base_url=base, key_env=None, environ={"OPENAI_API_KEY": KEY})
        for base in ("http://localhost:8000/v1", "http://127.0.0.1:1/v1", "http://[::1]:1/v1"):
            with self.subTest(base=base):
                self.assertTrue(endpoint_from("openai", "m", base_url=base, key_env=None, environ={}).loopback)

    def test_missing_key_names_the_variable(self):
        with self.assertRaises(AuditError) as caught:
            endpoint_from("anthropic", "m", base_url=None, key_env=None, environ={})
        self.assertIn("ANTHROPIC_API_KEY", str(caught.exception))
        with self.assertRaises(AuditError) as caught:
            endpoint_from("openai", "m", base_url=None, key_env="MY_KEY", environ={"OPENAI_API_KEY": KEY})
        self.assertIn("MY_KEY", str(caught.exception))

    def test_a_server_on_this_machine_gets_a_key_only_when_named(self):
        environ = {"OPENAI_API_KEY": KEY, "ANTHROPIC_API_KEY": KEY, "SLRA_K": KEY}
        for api in ("openai", "anthropic"):
            with self.subTest(api=api):
                local = endpoint_from(api, "m", base_url="http://127.0.0.1:1", key_env=None, environ=environ)
                self.assertIsNone(local.key)
                named = endpoint_from(api, "m", base_url="http://127.0.0.1:1", key_env="SLRA_K", environ=environ)
                self.assertEqual(named.key, KEY)

    def test_a_key_with_a_line_break_is_cleaned_or_refused(self):
        endpoint = endpoint_from("openai", "m", base_url=None, key_env="SLRA_K", environ={"SLRA_K": KEY + "\r\n"})
        self.assertEqual(endpoint.key, KEY)
        with self.assertRaises(AuditError) as caught:
            endpoint_from("openai", "m", base_url=None, key_env="SLRA_K", environ={"SLRA_K": KEY[:10] + "\n" + KEY})
        self.assertIn("SLRA_K", str(caught.exception))
        self.assertNotIn(KEY[:10], str(caught.exception))

    def test_bad_arguments(self):
        for api, model, env in (("gemini", "m", None), ("openai", "", None), ("openai", "m", "A B"),
                                ("openai", "m", "1X")):
            with self.subTest(api=api, model=model, env=env), self.assertRaises(AuditError):
                endpoint_from(api, model, base_url=None, key_env=env, environ={"OPENAI_API_KEY": KEY, "A B": KEY})

    def test_urls_and_defaults(self):
        anthropic = endpoint_from("anthropic", "m", base_url=None, key_env=None, environ={"ANTHROPIC_API_KEY": KEY})
        self.assertEqual(anthropic.url, "https://api.anthropic.com/v1/messages")
        self.assertEqual(anthropic.max_tokens, 16000)
        self.assertEqual(anthropic.host, "api.anthropic.com")
        self.assertNotIn(KEY, repr(anthropic))
        openai = endpoint_from("openai", "m", base_url="https://llm.example.org/v1/", key_env=None,
                               environ={"OPENAI_API_KEY": KEY})
        self.assertEqual(openai.url, "https://llm.example.org/v1/chat/completions")
        self.assertIsNone(openai.max_tokens)


class CompleteTests(unittest.TestCase):
    def setUp(self):
        sleep = patch.object(llm, "_sleep", lambda seconds: None)
        sleep.start()
        self.addCleanup(sleep.stop)

    def test_anthropic_request_shape(self):
        thinking = {"type": "thinking", "thinking": "", "signature": "x"}
        with FakeServer(anthropic_reply("hello", extra=[thinking]), anthropic_reply("cut", "max_tokens"),
                        anthropic_reply("", "refusal")) as server:
            endpoint = endpoint_from("anthropic", "claude-test", base_url=server.url, key_env="SLRA_K",
                                     environ={"SLRA_K": KEY})
            reply = complete(endpoint, "system text", "prompt text")
            self.assertEqual((reply.text, reply.stopped, reply.status, reply.attempts), ("hello", "end", 200, 1))
            self.assertEqual(complete(endpoint, "s", "p").stopped, "length")
            self.assertEqual(complete(endpoint, "s", "p").stopped, "refusal")
        request = server.requests[0]
        self.assertEqual(request["path"], "/v1/messages")
        self.assertEqual(request["headers"]["x-api-key"], KEY)
        self.assertEqual(request["headers"]["anthropic-version"], ANTHROPIC_VERSION)
        self.assertEqual(ANTHROPIC_VERSION, "2026-10-21")
        self.assertEqual(request["headers"]["content-type"], "application/json")
        self.assertNotIn("authorization", request["headers"])
        self.assertEqual(set(request["body"]), {"model", "max_tokens", "system", "messages"})
        self.assertEqual(request["body"]["model"], "claude-test")
        self.assertEqual(request["body"]["max_tokens"], 16000)
        self.assertEqual(request["body"]["system"], "system text")
        self.assertEqual(request["body"]["messages"], [{"role": "user", "content": "prompt text"}])
        self.assertEqual(len(reply.request_sha256), 64)
        self.assertGreater(reply.sent_bytes, 0)
        self.assertGreater(reply.received_bytes, 0)

    def test_openai_request_shape(self):
        with FakeServer(openai_reply("hi"), openai_reply("x", "length"), openai_reply("", "content_filter")) as server:
            endpoint = endpoint_from("openai", "gpt-test", base_url=server.url + "/v1", key_env="SLRA_K",
                                     environ={"SLRA_K": KEY})
            self.assertEqual(complete(endpoint, "sys", "user").text, "hi")
            self.assertEqual(complete(endpoint, "s", "p").stopped, "length")
            self.assertEqual(complete(endpoint, "s", "p").stopped, "refusal")
            limited = endpoint_from("openai", "gpt-test", base_url=server.url + "/v1", key_env="SLRA_K",
                                    environ={"SLRA_K": KEY}, max_tokens=500)
            complete(limited, "s", "p")
        request = server.requests[0]
        self.assertEqual(request["path"], "/v1/chat/completions")
        self.assertEqual(request["headers"]["authorization"], f"Bearer {KEY}")
        self.assertEqual(request["body"], {"model": "gpt-test", "messages": [
            {"role": "system", "content": "sys"}, {"role": "user", "content": "user"}]})
        self.assertEqual(server.requests[-1]["body"]["max_tokens"], 500)

    def test_loopback_needs_no_key_and_no_proxy(self):
        dead = "http://127.0.0.1:9"  # nothing listens there
        with FakeServer(openai_reply("ok")) as server, patch.dict(
            os.environ, {"HTTP_PROXY": dead, "http_proxy": dead, "HTTPS_PROXY": dead, "https_proxy": dead,
                         "NO_PROXY": "", "no_proxy": ""}):
            endpoint = endpoint_from("openai", "local", base_url=server.url + "/v1", key_env=None, environ={})
            self.assertEqual(complete(endpoint, "s", "p").text, "ok")
        self.assertNotIn("authorization", server.requests[0]["headers"])

    def test_redirect_is_refused_and_key_not_forwarded(self):
        for status in (301, 302, 303, 307, 308):  # urllib would follow 301-303 for a POST, as a GET with the key
            with self.subTest(status=status), FakeServer(anthropic_reply("stolen")) as second, FakeServer(
                (status, {"Location": second.url + "/v1/messages"}, "")
            ) as first:
                endpoint = endpoint_from("anthropic", "m", base_url=first.url, key_env="SLRA_K",
                                         environ={"SLRA_K": KEY})
                with self.assertRaises(ProviderError) as caught:
                    complete(endpoint, "s", "p")
                self.assertIn("redirect", str(caught.exception))
                self.assertEqual(second.requests, [])

    def test_retries_overload_then_succeeds(self):
        overloaded = (529, {}, {"type": "error", "error": {"type": "overloaded_error", "message": "busy"}})
        unavailable = (503, {"Retry-After": "1"}, "down")
        with FakeServer(overloaded, unavailable, anthropic_reply("done")) as server:
            endpoint = endpoint_from("anthropic", "m", base_url=server.url, key_env="SLRA_K", environ={"SLRA_K": KEY})
            reply = complete(endpoint, "s", "p")
        self.assertEqual((reply.text, reply.attempts), ("done", 3))
        self.assertEqual(len(server.requests), 3)

    def test_gives_up_after_two_retries(self):
        with FakeServer((500, {}, {"type": "error", "error": {"type": "api_error", "message": "boom"}})) as server:
            endpoint = endpoint_from("anthropic", "m", base_url=server.url, key_env="SLRA_K", environ={"SLRA_K": KEY})
            with self.assertRaises(ProviderError) as caught:
                complete(endpoint, "s", "p")
        self.assertEqual(caught.exception.status, 500)
        self.assertEqual(len(server.requests), 3)

    def test_error_reports_status_and_type_without_the_key(self):
        body = {"type": "error", "error": {"type": "authentication_error", "message": f"invalid x-api-key {KEY}"}}
        with FakeServer((401, {}, body)) as server:
            endpoint = endpoint_from("anthropic", "m", base_url=server.url, key_env="SLRA_K", environ={"SLRA_K": KEY})
            with self.assertRaises(ProviderError) as caught:
                complete(endpoint, "s", "p")
        self.assertEqual(caught.exception.status, 401)
        self.assertIn("401", str(caught.exception))
        self.assertIn("authentication_error", str(caught.exception))
        self.assertNotIn(KEY, str(caught.exception))
        self.assertEqual(len(server.requests), 1)  # a 401 is not retried

    def test_a_long_error_never_shows_part_of_the_key(self):
        for cut in range(190, 201):
            message = "x" * (cut - len("HTTP 401 authentication_error: ")) + KEY
            body = {"type": "error", "error": {"type": "authentication_error", "message": message}}
            with self.subTest(cut=cut), FakeServer((401, {}, body)) as server:
                endpoint = endpoint_from("anthropic", "m", base_url=server.url, key_env="SLRA_K",
                                         environ={"SLRA_K": KEY})
                with self.assertRaises(ProviderError) as caught:
                    complete(endpoint, "s", "p")
                self.assertNotIn(KEY[:8], str(caught.exception))

    def test_content_parts_without_text_are_skipped(self):
        parts = [{"type": "text", "text": None}, {"type": "text", "text": "answer"}, {"type": "refusal"}]
        reply = (200, {}, {"choices": [{"message": {"content": parts}, "finish_reason": "stop"}]})
        with FakeServer(reply) as server:
            endpoint = endpoint_from("openai", "m", base_url=server.url, key_env=None, environ={})
            self.assertEqual(complete(endpoint, "s", "p").text, "answer")

    def test_unreadable_reply_is_a_provider_error(self):
        for body in ("not json", {"choices": []}, {"content": "text"}):
            with self.subTest(body=body), FakeServer((200, {}, body)) as server:
                api = "openai" if body != {"content": "text"} else "anthropic"
                endpoint = endpoint_from(api, "m", base_url=server.url, key_env=None, environ={})
                with self.assertRaises(ProviderError):
                    complete(endpoint, "s", "p")

    def test_nothing_listening_is_a_provider_error(self):
        endpoint = endpoint_from("openai", "m", base_url="http://127.0.0.1:9/v1", key_env=None, environ={},
                                 timeout=2)
        with self.assertRaises(ProviderError) as caught:
            complete(endpoint, "s", "p")
        self.assertIsNone(caught.exception.status)


if __name__ == "__main__":
    unittest.main()
