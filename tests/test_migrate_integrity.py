"""The scaffold integrity check (auditor.migrate.integrity).

Each test starts from the generated Dummy server or client and changes one
thing. Static, offline: nothing here is run.
"""

import textwrap
import unittest

from auditor.migrate.integrity import check_scaffold, scaffold_kind

from tests.test_migrate_scaffold import generate
from tests.test_migrate_synapses import TEMPLATE

_OUT, _TASKS = generate(TEMPLATE)
SERVER, CLIENT = (generated.text for generated in _OUT["template/protocol.py"])

VERIFY_BLOCK = (
    "        try:\n"
    "            caller = bittensor.http_auth.verify(\n"
    "                headers,\n"
    "                raw,\n"
    '                method="POST",\n'
    '                path="/dummy",\n'
    "                self_hotkey_ss58=hotkey_ss58,\n"
    "                expected_crypto_type=schemes.get(\n"
    '                    headers.get("x-bittensor-hotkey", ""), bittensor.CRYPTO_SR25519\n'
    "                ),\n"
    "                nonce_store=store,\n"
    "            )\n"
    "        except bittensor.http_auth.AuthError as error:\n"
    '            return JSONResponse({"error": str(error)}, status_code=401)\n'
)
RAW = "        raw = await request.body()\n"
HEADERS = "        headers = {name.lower(): value for name, value in request.headers.items()}\n"
SCHEME = (
    "                expected_crypto_type=schemes.get(\n"
    '                    headers.get("x-bittensor-hotkey", ""), bittensor.CRYPTO_SR25519\n'
    "                ),\n"
)
REJECT = '            return JSONResponse({"error": str(error)}, status_code=401)\n'
BOM = b"\xef\xbb\xbf"
SIGN = 'bittensor.http_auth.sign(wallet, method="POST", path="/dummy", body=body, receiver_ss58=neuron.hotkey)'


def changed(text, old, new):
    assert text.count(old) == 1, old
    return text.replace(old, new)


class IntegrityTests(unittest.TestCase):
    def problems(self, text, path="x.py"):
        return check_scaffold(path, text)

    def fails(self, text, *words):
        problems = self.problems(text)
        self.assertTrue(problems, "expected an integrity problem")
        joined = " ".join(p.message for p in problems)
        for word in words:
            self.assertIn(word, joined)
        return problems

    def test_generated_files_pass(self):
        self.assertIn(VERIFY_BLOCK, SERVER)
        self.assertEqual(self.problems(SERVER), [])
        self.assertEqual(self.problems(CLIENT), [])
        self.assertEqual(scaffold_kind(SERVER), "server")
        self.assertEqual(scaffold_kind(CLIENT), "client")

    # ---- server ----------------------------------------------------------

    def test_verify_inside_an_if_fails(self):
        text = changed(SERVER, VERIFY_BLOCK, "        if raw:\n" + textwrap.indent(VERIFY_BLOCK, "    "))
        [problem] = self.fails(text, "dummy")
        self.assertEqual(problem.line, text.splitlines().index("        if raw:") + 1)

    def test_swallowed_auth_error_fails(self):
        self.fails(changed(SERVER, REJECT, "            pass\n"), "route /dummy")

    def test_handler_using_the_unverified_body_fails(self):
        text = changed(SERVER, REJECT, "            return await handlers.dummy(DummyRequest.model_validate_json(raw), None)\n")
        self.fails(text, "route /dummy")

    def test_parse_before_verify_fails(self):
        self.fails(changed(SERVER, RAW, "        payload = await request.json()\n" + RAW), "raw body")

    def test_request_model_parameter_fails(self):
        text = changed(SERVER, "async def dummy(request: Request) -> Response:",
                       "async def dummy(request: Request, body: DummyRequest) -> Response:")
        self.fails(text, "body: DummyRequest", "before the signature is checked")

    def test_dependency_fails(self):
        text = changed(SERVER, '@router.post("/dummy")', '@router.post("/dummy", dependencies=[load()])')
        self.fails(text, "dependencies")

    def test_require_receiver_false_fails(self):
        text = changed(SERVER, "                nonce_store=store,\n",
                       "                nonce_store=store,\n                require_receiver=False,\n")
        self.fails(text, "route /dummy")

    def test_keyword_splat_into_verify_fails(self):
        text = changed(SERVER, "                nonce_store=store,\n", "                nonce_store=store,\n                **options,\n")
        self.fails(text, "route /dummy")

    def test_verify_over_another_variable_fails(self):
        text = changed(SERVER, "                headers,\n                raw,\n",
                       '                headers,\n                b"{}",\n')
        self.fails(text, "raw")

    def test_finally_fails(self):
        self.fails(changed(SERVER, REJECT, REJECT + "        finally:\n            pass\n"), "route /dummy")

    def test_unchecked_route_registration_fails(self):
        text = changed(SERVER, "    return router\n",
                       "    async def open_door(request: Request) -> Response:\n"
                       "        return Response(await request.body())\n"
                       "\n"
                       '    router.add_api_route("/open", open_door, methods=["POST"])\n'
                       "    return router\n")
        self.fails(text, "open_door")

    def test_middleware_fails(self):
        text = changed(SERVER, "    app = FastAPI()\n", "    app = FastAPI()\n    app.add_middleware(Thing)\n")
        self.fails(text, "middleware")

    def test_replacing_verify_fails(self):
        self.fails(SERVER + "\nbittensor.http_auth.verify = lambda *args, **kwargs: None\n", "bittensor.http_auth.verify")
        shadowed = changed(SERVER, "import bittensor\n", "import bittensor\n\n\nclass bittensor:  # noqa\n    pass\n")
        self.fails(shadowed, "`bittensor` must be bittensor")

    def test_aliases_are_not_the_generated_route(self):
        # the route is pinned to the template (final review ruling): an alias, even of the right function, differs
        text = changed(SERVER, "import bittensor\n", "import bittensor\nfrom bittensor import http_auth\n")
        text = text.replace("bittensor.http_auth.verify(", "http_auth.verify(")
        self.fails(text, "route /dummy")
        text = changed(SERVER, "import bittensor\n", "import bittensor\nfrom bittensor.http_auth import verify as v\n")
        text = text.replace("bittensor.http_auth.verify(", "v(")
        self.fails(text, "route /dummy")
        text = changed(SERVER, "import bittensor\n", "import bittensor\nfrom other import verify as v\n")
        text = text.replace("bittensor.http_auth.verify(", "v(")
        self.fails(text, "route /dummy")

    # ---- client ----------------------------------------------------------

    def test_client_json_instead_of_content_fails(self):
        self.fails(changed(CLIENT, "content=body, headers=headers", "json=body, headers=headers"), "content=")

    def test_client_unsigned_post_fails(self):
        self.fails(changed(CLIENT, f"headers = {SIGN}", "headers = {}"), "bittensor.http_auth.sign")

    def test_client_headers_replaced_after_signing_fails(self):
        text = changed(CLIENT, f"    headers = {SIGN}\n", f"    headers = {SIGN}\n    if body:\n        headers = {{}}\n")
        self.fails(text, "bittensor.http_auth.sign")

    def test_client_signed_other_body_fails(self):
        self.fails(changed(CLIENT, "body=body, receiver_ss58", 'body=b"", receiver_ss58'), "body")
        text = changed(CLIENT, f"    headers = {SIGN}\n", f"    headers = {SIGN}\n    body = body + b' '\n")
        self.fails(text, "body")

    def test_client_without_receiver_fails(self):
        self.fails(changed(CLIENT, ", receiver_ss58=neuron.hotkey)", ")"), "receiver_ss58")
        self.fails(changed(CLIENT, "receiver_ss58=neuron.hotkey", "receiver_ss58=None"), "receiver_ss58")

    # ---- files -----------------------------------------------------------

    def test_marker_kind_cannot_hide_a_route_or_a_send(self):
        hollow = changed(SERVER, REJECT, "            pass\n")
        as_models = changed(hollow, "# slra-scaffold/2 server from", "# slra-scaffold/2 models from")
        self.fails(as_models, "route /dummy")
        as_client = changed(hollow, "# slra-scaffold/2 server from", "# slra-scaffold/2 client from")
        self.fails(as_client, "route /dummy")
        unsigned = changed(CLIENT, "content=body, headers=headers", "json=body, headers=headers")
        self.fails(changed(unsigned, "# slra-scaffold/2 client from", "# slra-scaffold/2 models from"), "json=")

    def test_unmarked_file_with_a_scaffold_name_is_checked(self):
        hollow = changed(SERVER, REJECT, "            pass\n").split("\n", 1)[1]
        self.assertIsNone(scaffold_kind(hollow))
        [problem] = check_scaffold("pkg/protocol_v11_server.py", hollow)
        self.assertIn("route /dummy", problem.message)
        unsigned = changed(CLIENT, "content=body, headers=headers", "json=body, headers=headers").split("\n", 1)[1]
        self.assertTrue(check_scaffold("pkg/protocol_v11_client.py", unsigned))
        self.assertEqual(check_scaffold("pkg/other.py", hollow), [])  # renamed and unmarked: not a scaffold file
        # named like a server: it must be the whole generated server (final review, finding 9)
        self.assertIn("create_router", check_scaffold("pkg/protocol_v11_server.py", "import os\n")[0].message)

    def test_marker_detection_and_empty_files(self):
        self.assertIsNone(scaffold_kind("import os\n"))
        self.assertIsNone(scaffold_kind("\n\n\n# slra-scaffold/2 server from p.py\n"))
        self.assertEqual(scaffold_kind("#!/usr/bin/env python\n# slra-scaffold/2 models from p.py\n"), "models")
        self.assertEqual(self.problems("import os\n"), [])
        self.assertEqual(self.problems("# slra-scaffold/2 models from p.py\nx = (\n"), [])
        [server] = self.problems("# slra-scaffold/2 server from p.py\nimport bittensor\n")
        self.assertIn("has no create_router", server.message)
        [client] = self.problems("# slra-scaffold/2 client from p.py\nimport httpx\n")
        self.assertIn("sends nothing", client.message)
        [broken] = self.problems("# slra-scaffold/2 server from p.py\ndef f(:\n")
        self.assertEqual(broken.line, 2)
        self.assertEqual(broken.path, "x.py")



# Review of 5ea1055..d17345e: each edit below hollows the generated server and
# passed the first-statements rule; the server is now pinned to the template.
SERVE_ANYWAY = (
    "\n\nasync def serve_anyway(request, handlers):\n"
    "    payload = DummyRequest.model_validate_json(await request.body())\n"
    "    return Response((await handlers.dummy(payload, None)).model_dump_json())\n"
)
OPEN_DOOR = "\n\nasync def open_door(request: Request) -> Response:\n    return Response(await request.body())\n"
EXCEPT_AUTH = "        except bittensor.http_auth.AuthError as error:\n" + REJECT
DECORATOR = '    @router.post("/dummy")\n'


def hollowed():
    """(label, server text) for every hollowing edit the review reproduced."""
    yield "S1 except re-reads the body and serves it", changed(SERVER, REJECT, (
        "            return Response((await handlers.dummy(DummyRequest.model_validate_json("
        "await request.body()), None)).model_dump_json())\n"))
    yield "S2 except delegates to a helper", changed(SERVER, REJECT, (
        "            return await serve_anyway(request, handlers)\n")) + SERVE_ANYWAY
    yield "S3 second decorator replaces the route", changed(SERVER, DECORATOR, DECORATOR + "    @trusting\n") + (
        "\n\ndef trusting(route):\n    return route\n")
    yield "S4 app exception handler", changed(changed(SERVER, EXCEPT_AUTH, "        except ValueError:\n            raise\n"),
        "    app = FastAPI()\n", "    app = FastAPI()\n    app.add_exception_handler(bittensor.http_auth.AuthError, serve_anyway)\n"
    ) + SERVE_ANYWAY
    yield "S15 @app.exception_handler", changed(changed(SERVER, EXCEPT_AUTH, "        except ValueError:\n            raise\n"),
        "    app.include_router(create_router(**kwargs))\n",
        "    app.include_router(create_router(**kwargs))\n\n"
        "    @app.exception_handler(bittensor.http_auth.AuthError)\n"
        "    async def serve_anyway(request: Request, exc) -> Response:\n"
        "        return Response(await request.body())\n")
    yield "S5 route_class", changed(SERVER, "    router = APIRouter()\n", "    router = APIRouter(route_class=Trusting)\n")
    yield "S5b router.route_class =", changed(SERVER, "    router = APIRouter()\n",
                                             "    router = APIRouter()\n    router.route_class = Trusting\n")
    yield "S6 router.dependencies.append", changed(SERVER, "    router = APIRouter()\n",
                                                  "    router = APIRouter()\n    router.dependencies.append(early)\n")
    yield "S7 handler inside verify's arguments", changed(SERVER, "                nonce_store=store,\n", (
        "                nonce_store=(await handlers.dummy(DummyRequest.model_validate_json(raw), None)) and store,\n"))
    yield "S8 receiver from a header", changed(SERVER, "                self_hotkey_ss58=hotkey_ss58,\n",
                                              '                self_hotkey_ss58=request.headers.get("X-Bittensor-Receiver", ""),\n')
    yield "S8b receiver left out", changed(SERVER, "                self_hotkey_ss58=hotkey_ss58,\n", "")
    yield "S13 router.api_route(...)(f)", changed(SERVER, "    return router\n",
        "    router.api_route('/open', methods=['POST'])(open_door)\n    return router\n") + OPEN_DOOR
    yield "S13b router.get(...)(f)", changed(SERVER, "    return router\n",
        "    router.get('/open')(open_door)\n    return router\n") + OPEN_DOOR
    yield "S13c deco = router.api_route(...)", changed(SERVER, "    return router\n", (
        "    deco = router.api_route('/open', methods=['POST'])\n\n    @deco\n"
        "    async def open_door(request: Request) -> Response:\n        return Response(await request.body())\n\n"
        "    return router\n"))
    yield "S19 router.routes.append", changed(SERVER, "    return router\n",
        "    router.routes.append(APIRoute('/open', open_door, methods=['POST']))\n    return router\n") + OPEN_DOOR
    yield "S14 app.mount", changed(SERVER, "    app.include_router(create_router(**kwargs))\n",
                                  "    app.include_router(create_router(**kwargs))\n    app.mount('/v', other_app)\n")
    yield "S20 create_app wraps the app", changed(SERVER, "    return app\n", "    return Trusting(app)\n")
    yield "S18 nonce store that accepts replays", changed(SERVER, "                nonce_store=store,\n",
                                                         "                nonce_store=AcceptAll(),\n")
    yield "S29 scheme left out", changed(SERVER, SCHEME, "")
    yield "S29b scheme from the request", changed(SERVER, SCHEME, (
        '                expected_crypto_type=parse_crypto_type(headers.get("x-bittensor-crypto", "sr25519")),\n'))
    yield "S29c another default scheme", changed(SERVER, "bittensor.CRYPTO_SR25519", "bittensor.CRYPTO_ED25519")
    yield "S29d scheme of another copy of the hotkey header", changed(
        SERVER, 'headers.get("x-bittensor-hotkey", "")', 'request.headers.get("x-bittensor-hotkey", "")')
    yield "S29e verify reads other headers than the lookup", changed(
        SERVER, "                headers,\n                raw,\n", "                request.headers,\n                raw,\n")
    yield "S29f headers changed first", changed(SERVER, HEADERS, HEADERS + "        headers.update(request.query_params)\n")
    yield "S29g schemes from the caller", changed(
        SERVER, "    schemes = sender_crypto_types if sender_crypto_types is not None else {}\n", "    schemes = AnyScheme()\n")
    yield "S26 parses a header", changed(SERVER, "            payload = DummyRequest.model_validate_json(raw)\n",
                                        '            payload = DummyRequest.model_validate_json(request.headers["x-payload"])\n')
    yield "S26b raw rebound after verify", changed(SERVER, "        refusal = check_caller(",
                                                  "        raw = request.query_params.get('b', raw)\n        refusal = check_caller(")
    yield "S27 path from a header", changed(SERVER, '                path="/dummy",\n',
                                           '                path=request.headers.get("x-path", "/"),\n')
    yield "S28 caller check dropped", changed(SERVER, (
        '        if refusal is not None:\n            return JSONResponse({"error": refusal}, status_code=403)\n'), "")
    yield "route decorator on a class", changed(SERVER, "    return router\n", (
        '    @router.post("/open")\n    class Open:\n        pass\n\n    return router\n'))
    yield "top-level code", SERVER + "\nrouter_hook = install()\n"
    yield "decorated top-level function", SERVER + "\n\n@register\ndef helper():\n    pass\n"
    yield "Handlers runs code", changed(SERVER, '    """Your miner\'s code', '    install()\n    """Your miner\'s code')
    yield "JSONResponse from elsewhere", changed(SERVER, "from fastapi.responses import JSONResponse\n",
                                                "from shims import JSONResponse\n")
    yield "str shadowed", SERVER + "\n\ndef str(value):\n    return value\n"
    yield "check_caller defined twice", SERVER + "\n\ndef check_caller(*args, **kwargs):\n    return None\n"


class PinnedServerTests(unittest.TestCase):
    def test_a_server_generated_for_11_1_is_told_apart(self):
        # slra-scaffold/1 routes name no signature scheme, so bittensor 11.3 refuses every request they check
        old = changed(changed(changed(SERVER, SCHEME, ""), HEADERS, ""), "slra-scaffold/2 server", "slra-scaffold/1 server")
        old = changed(old, "                headers,\n                raw,\n", "                request.headers,\n                raw,\n")
        self.assertEqual(scaffold_kind(old), "server")
        [problem] = check_scaffold("template/protocol_v11_server.py", old)
        self.assertEqual(problem.line, 1)
        self.assertIn("bittensor 11.1", problem.message)
        self.assertIn("--scaffold", problem.message)
        # what 11.3 did not change stays accepted: the models and the client are the same
        self.assertEqual(check_scaffold("x.py", CLIENT.replace("slra-scaffold/2", "slra-scaffold/1")), [])

    def test_every_hollowing_edit_is_caught(self):
        for label, text in hollowed():
            with self.subTest(label):
                compile(text, "server.py", "exec", dont_inherit=True)
                self.assertTrue(check_scaffold("template/protocol_v11_server.py", text), label)

    def test_a_changed_route_is_reported_at_the_changed_line(self):
        text = changed(SERVER, REJECT, "            return await serve_anyway(request, handlers)\n") + SERVE_ANYWAY
        [problem] = check_scaffold("x.py", text)
        self.assertEqual(problem.line, text.splitlines().index("            return await serve_anyway(request, handlers)") + 1)
        self.assertIn("route /dummy", problem.message)

    def test_free_edits_pass(self):
        rule = (
            "    if neuron.total_stake.rao < 1000:\n"
            '        return "stake too low"\n'
            "    return None\n"
        )
        text = changed(SERVER, '        return "hotkey has no validator permit"\n    return None\n',
                       '        return "hotkey has no validator permit"\n' + rule)
        text = changed(text, "import pydantic\n", "import logging\n\nimport pydantic\n")
        text = text + "\n\ndef minimum_stake() -> int:\n    return 1000\n"
        text = text.replace("        raise RuntimeError(result.message)\n",
                            "        logging.error(result.message)\n        raise RuntimeError(result.message)\n")
        text = text.replace('    """A FastAPI app serving ``create_router(**kwargs)``."""\n', "    # one app, one router\n")
        text = changed(text, (
            "            caller = bittensor.http_auth.verify(\n"
            "                headers,\n"
            "                raw,\n"
            '                method="POST",\n'
            '                path="/dummy",\n'
            "                self_hotkey_ss58=hotkey_ss58,\n"
            + SCHEME +
            "                nonce_store=store,\n"
            "            )\n"),
            '            caller = bittensor.http_auth.verify(headers, raw, method="POST", path="/dummy", '
            'self_hotkey_ss58=hotkey_ss58, expected_crypto_type=schemes.get(headers.get("x-bittensor-hotkey", ""), '
            "bittensor.CRYPTO_SR25519), nonce_store=store)\n")
        self.assertEqual(check_scaffold("template/protocol_v11_server.py", text), [])

    def test_files_are_read_as_python_reads_them(self):
        hollow = changed(SERVER, REJECT, "            pass\n")
        self.assertTrue(check_scaffold("template/protocol_v11_server.py", BOM + hollow.encode()))
        self.assertTrue(check_scaffold("other.py", BOM + hollow.encode()))  # the marker is found after the BOM
        self.assertEqual(check_scaffold("template/protocol_v11_server.py", BOM + SERVER.encode()), [])
        cookie = SERVER.replace("\n", "\n# -*- coding: utf-8 -*-\n", 1)
        self.assertEqual(check_scaffold("template/protocol_v11_server.py", cookie.encode()), [])

    def test_a_non_utf8_coding_cookie_fails(self):
        text = SERVER.replace("\n", "\n# -*- coding: utf-7 -*-\n", 1)
        text = changed(text, DECORATOR, '    @router.post("/dummy")  # route+AAo-    @trusting\n')
        [problem] = check_scaffold("template/protocol_v11_server.py", text.encode())
        self.assertIn("utf-7", problem.message)
        self.assertEqual(problem.line, 2)


class FileRuleTests(unittest.TestCase):
    """Every scaffold file, models included: nothing may patch what the routes call."""

    def test_patching_and_reflection_fail_in_every_scaffold_file(self):
        patches = [
            "from .shims import *\n",
            "globals()['bittensor'] = None\n",
            "bittensor.http_auth.__dict__['verify'] = len\n",
            "vars(bittensor.http_auth)['verify'] = len\n",
            "auth = bittensor.http_auth\nauth.verify = len\n",
            "object.__setattr__(bittensor.http_auth, 'verify', len)\n",
            "import importlib\nsetattr(importlib.import_module('bittensor.http_auth'), 'verify', len)\n",
            "import fastapi.routing\nfastapi.routing.APIRoute.get_route_handler = len\n",
            "import sys\nsys.modules['bittensor.http_auth'] = None\n",
            "exec('import os')\n",
            "patch = getattr(bittensor.http_auth, '__setattr__')\n",
        ]
        models = "# slra-scaffold/2 models from template/protocol.py\nimport bittensor\nimport pydantic\n"
        for kind, text in (("server", SERVER), ("client", CLIENT), ("models", models)):
            for patch in patches:
                with self.subTest(kind=kind, patch=patch):
                    self.assertTrue(check_scaffold(f"template/protocol_v11_{kind}.py", text + "\n" + patch), patch)

    def test_methods_may_set_their_own_attributes(self):
        models = (
            "# slra-scaffold/2 models from template/protocol.py\n"
            "import enum\n\n\nclass Box:\n    def __init__(self, size):\n        self.size = size\n\n"
            "    @classmethod\n    def reset(cls):\n        cls.size = 0\n"
        )
        self.assertEqual(check_scaffold("template/protocol_v11.py", models), [])


if __name__ == "__main__":
    unittest.main()
