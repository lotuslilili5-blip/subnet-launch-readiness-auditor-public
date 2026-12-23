"""Scaffold generation for bittensor 10 Synapse protocols (auditor.migrate.scaffold).

Generated code is compiled here, never run. Static, offline.
"""

import posixpath
import tempfile
import unittest
from pathlib import Path

from auditor.files import load_repo
from auditor.migrate.integrity import check_scaffold
from auditor.migrate.scaffold import (
    client_module,
    models_module,
    plan_scaffold,
    select_synapses,
    server_module,
    snake,
)
from auditor.migrate.scan import load_sdk, scan_source
from auditor.migrate.synapses import find_protocol

from tests.test_migrate_synapses import TEMPLATE

SDK = load_sdk()


def write(root, files):
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")


def models_for(files, protocol_path):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        write(root, files)
        protocol = find_protocol(load_repo(root), SDK)
        synapses = [s for s in protocol.synapses if s.path == protocol_path and not s.is_base]
        paths = {protocol_path} | {f.path for s in synapses for f in s.fields}
        sources = {path: (root / path).read_text(encoding="utf-8") for path in paths}
        return models_module(protocol_path, sources, synapses)


def compiles(test, text):
    try:
        compile(text, "<generated>", "exec", dont_inherit=True)
    except SyntaxError as error:  # pragma: no cover - the failure message is the point
        test.fail(f"does not compile: {error}\n{text}")


def tasks_of(tasks, kind):
    return [task for task in tasks if task.kind == kind]


ASK = (
    "from typing import List, Literal, Optional\n"
    "import bittensor as bt\n"
    "from pydantic import Field\n"
    "from .data import Bucket, Unused\n"
    "\n"
    "Mode = Literal[\"a\", \"b\"]\n"
    "\n"
    "\n"
    "class Ask(bt.Synapse):\n"
    "    mode: Mode = \"a\"\n"
    "    items: List[Bucket] = Field(default_factory=list)\n"
)


class ModelsTests(unittest.TestCase):
    def test_snake(self):
        self.assertEqual(snake("GetMinerIndex"), "get_miner_index")
        self.assertEqual(snake("Dummy"), "dummy")
        self.assertEqual(snake("HTTPQuery"), "http_query")

    def test_dummy_models(self):
        generated, tasks = models_for(TEMPLATE, "template/protocol.py")
        self.assertEqual(generated.path, "template/protocol_v11.py")
        self.assertEqual(generated.kind, "models")
        self.assertEqual(generated.source, "template/protocol.py")
        text = generated.text
        self.assertEqual(text.splitlines()[0], "# slra-scaffold/2 models from template/protocol.py")
        self.assertIn("For Dummy, the validator sends a DummyRequest and the miner answers with a", " ".join(text.split()))
        self.assertIn("import pydantic\n", text)
        self.assertIn("import typing\n", text)
        self.assertIn("class DummyRequest(pydantic.BaseModel):\n", text)
        self.assertIn("\n    dummy_input: int\n", text)
        self.assertIn("class DummyResponse(pydantic.BaseModel):\n", text)
        self.assertIn("\n    dummy_output: typing.Optional[int] = None\n", text)
        self.assertNotIn("import bittensor", text)
        self.assertNotIn("bt.", text)
        self.assertEqual(text.count("import typing\n"), 1)
        compiles(self, text)
        self.assertEqual([t.kind for t in tasks], ["deserialize"])
        self.assertEqual((tasks[0].path, tasks[0].line), ("template/protocol.py", 9))

    def test_copies_needed_imports_and_aliases(self):
        generated, tasks = models_for({"pkg/__init__.py": "", "pkg/data.py": "", "pkg/protocol.py": ASK}, "pkg/protocol.py")
        text = generated.text
        self.assertIn("from typing import List, Literal\n", text)
        self.assertNotIn("Optional", text)
        self.assertIn("from .data import Bucket\n", text)
        self.assertNotIn("Unused", text)
        self.assertIn("from pydantic import Field\n", text)
        self.assertIn('Mode = Literal["a", "b"]\n', text)
        self.assertLess(text.index("from typing import"), text.index("Mode = Literal"))
        self.assertIn('    mode: Mode = "a"\n', text)
        self.assertIn("    items: List[Bucket] = Field(default_factory=list)\n", text)
        compiles(self, text)
        side = tasks_of(tasks, "field-side")
        self.assertEqual(len(side), 2)
        self.assertTrue(any("Ask.items" in t.message for t in side) and any("Ask.mode" in t.message for t in side))

    def test_local_class_is_copied_once(self):
        source = (
            "import enum\n"
            "import bittensor as bt\n"
            "\n"
            "\n"
            "class Kind(enum.Enum):\n"
            "    A = 'a'\n"
            "\n"
            "\n"
            "class Ask(bt.Synapse):\n"
            "    first: Kind\n"
            "    second: Kind = Kind.A\n"
        )
        generated, _tasks = models_for({"p.py": source}, "p.py")
        text = generated.text
        self.assertEqual(text.count("class Kind(enum.Enum):"), 1)
        self.assertIn("import enum\n", text)
        self.assertLess(text.index("class Kind"), text.index("class AskRequest"))
        compiles(self, text)

    def test_bittensor_typed_field_becomes_any(self):
        source = "import bittensor as bt\n\n\nclass Ask(bt.Synapse):\n    t: bt.Tensor\n"
        generated, tasks = models_for({"p.py": source}, "p.py")
        self.assertIn("    t: typing.Any\n", generated.text)
        self.assertNotIn("bt.Tensor\n", generated.text.split("class AskRequest")[1].split("t: typing.Any")[1])
        [task] = tasks_of(tasks, "bittensor-type")
        self.assertEqual((task.path, task.line), ("p.py", 5))
        self.assertIn("bt.Tensor", task.message)
        compiles(self, generated.text)

    def test_unresolved_name_becomes_any(self):
        source = (
            "import bittensor as bt\n"
            "try:\n"
            "    from fast import Thing\n"
            "except ImportError:\n"
            "    Thing = dict\n"
            "\n"
            "\n"
            "class Ask(bt.Synapse):\n"
            "    thing: Thing\n"
            "    other: int = 0\n"
        )
        generated, tasks = models_for({"p.py": source}, "p.py")
        self.assertIn("    thing: typing.Any\n", generated.text)
        [task] = tasks_of(tasks, "unresolved-name")
        self.assertIn("Thing", task.message)
        compiles(self, generated.text)

    def test_unsure_field_goes_to_request_with_task(self):
        source = "import bittensor as bt\n\n\nclass Ask(bt.Synapse):\n    note: str = ''\n"
        generated, tasks = models_for({"p.py": source}, "p.py")
        request = generated.text.split("class AskRequest")[1].split("class AskResponse")[0]
        self.assertIn("    note: str = ''\n", request)
        [task] = tasks_of(tasks, "field-side")
        self.assertEqual((task.path, task.line), ("p.py", 5))

    def test_methods_become_tasks(self):
        source = (
            "import bittensor as bt\n"
            "from pydantic import field_validator\n"
            "\n"
            "\n"
            "class Ask(bt.Synapse):\n"
            "    q: str\n"
            "\n"
            "    @field_validator('q')\n"
            "    def check(cls, value):\n"
            "        return value\n"
            "\n"
            "    def deserialize(self):\n"
            "        return self.q\n"
        )
        generated, tasks = models_for({"p.py": source}, "p.py")
        self.assertNotIn("def check", generated.text)
        self.assertNotIn("field_validator", generated.text)
        self.assertEqual([(t.kind, t.line) for t in tasks if t.kind in {"method", "deserialize"}],
                         [("method", 9), ("deserialize", 12)])

    def test_inherited_config_is_copied(self):
        source = (
            "from typing import Optional\n"
            "import bittensor as bt\n"
            "from pydantic import ConfigDict, Field\n"
            "\n"
            "\n"
            "class Base(bt.Synapse):\n"
            "    model_config = ConfigDict(\n"
            "        arbitrary_types_allowed=True\n"
            "    )\n"
            "    version: Optional[int] = Field(default=None)\n"
            "\n"
            "\n"
            "class GetBucket(Base):\n"
            "    bucket_id: Optional[str] = Field(default=None, frozen=True)\n"
        )
        generated, _tasks = models_for({"p.py": source}, "p.py")
        text = generated.text
        self.assertEqual(text.count("    model_config = ConfigDict(\n"), 2)
        self.assertIn("from pydantic import ConfigDict, Field\n", text)
        self.assertNotIn("class Base", text)
        compiles(self, text)


def generate(files):
    """{protocol path: (server, client)} and every task, for the synapses select_synapses keeps."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        write(root, files)
        groups, tasks = select_synapses(find_protocol(load_repo(root), SDK))
        out = {}
        for path, synapses in groups.items():
            package = (root / posixpath.dirname(path) / "__init__.py").is_file()
            server, server_tasks = server_module(path, synapses, package=package)
            client, client_tasks = client_module(path, synapses, package=package)
            out[path] = (server, client)
            tasks = [*tasks, *server_tasks, *client_tasks]
        return out, tasks


def scans_clean(test, generated):
    scan = scan_source(SDK, generated.path, generated.text)
    test.assertEqual(scan.findings, ())
    test.assertEqual(scan.unchecked, ())
    test.assertIsNone(scan.problem)


def order_of(test, text, needles):
    positions = [text.index(needle) for needle in needles]
    test.assertEqual(positions, sorted(positions), needles)


SERVED = {
    "proto.py": (
        "import bittensor as bt\n"
        "\n"
        "\n"
        "class Ask(bt.Synapse):\n"
        "    q: str\n"
        "\n"
        "\n"
        "class Other(bt.Synapse):\n"
        "    q: str\n"
        "\n"
        "\n"
        "class Talk(bt.StreamingSynapse):\n"
        "    q: str\n"
    ),
    "serve.py": (
        "import bittensor as bt\n"
        "from proto import Ask, Talk\n"
        "\n"
        "\n"
        "def answer(synapse: Ask) -> Ask:\n"
        "    return synapse\n"
        "\n"
        "\n"
        "def talk(synapse: Talk) -> Talk:\n"
        "    return synapse\n"
        "\n"
        "\n"
        "axon = bt.axon()\n"
        "axon.attach(forward_fn=answer)\n"
        "axon.attach(forward_fn=talk)\n"
        "axon.attach(forward_fn=lambda s: s)\n"
    ),
}


class ReviewModelsTests(unittest.TestCase):
    """Final review of stage 3: what the models module used to lose."""

    def test_copied_definitions_keep_their_decorators_importable(self):
        protocol = (
            "from dataclasses import dataclass\n"
            "from enum import Enum, unique\n"
            "\n"
            "import bittensor as bt\n"
            "\n"
            "\n"
            "@unique\n"
            "class Kind(Enum):\n"
            "    A = 'a'\n"
            "\n"
            "\n"
            "@dataclass\n"
            "class Point:\n"
            "    x: int = 0\n"
            "\n"
            "\n"
            "class Ask(bt.Synapse):\n"
            "    kind: Kind\n"
            "    point: Point\n"
        )
        generated, tasks = models_for({"proto.py": protocol}, "proto.py")
        text = generated.text
        self.assertIn("@unique\nclass Kind(Enum):", text)
        self.assertIn("from enum import Enum, unique\n", text)
        self.assertIn("from dataclasses import dataclass\n", text)
        compiles(self, text)

    def test_what_a_synapse_cannot_carry_over_becomes_a_task(self):
        protocol = (
            "import bittensor as bt\n"
            "import pydantic\n"
            "\n"
            "\n"
            "class Meta(pydantic.BaseModel):\n"
            "    tag: str\n"
            "\n"
            "\n"
            "class Ask(bt.Synapse, Meta):\n"
            "    q: str\n"
            "\n"
            "    class Config:\n"
            "        extra = 'forbid'\n"
        )
        _generated, tasks = models_for({"proto.py": protocol}, "proto.py")
        dropped = [t for t in tasks if t.kind == "dropped"]
        self.assertEqual([(t.path, t.line) for t in dropped], [("proto.py", 9), ("proto.py", 12)])
        self.assertIn("Meta", dropped[0].message)
        self.assertIn("class Config", dropped[1].message)


class ServerClientTests(unittest.TestCase):
    def test_dummy_server_routes_and_order(self):
        out, _tasks = generate(TEMPLATE)
        server, _client = out["template/protocol.py"]
        self.assertEqual((server.path, server.kind, server.source),
                         ("template/protocol_v11_server.py", "server", "template/protocol.py"))
        text = server.text
        self.assertEqual(text.splitlines()[0], "# slra-scaffold/2 server from template/protocol.py")
        self.assertIn('    @router.post("/dummy")\n    async def dummy(request: Request) -> Response:\n', text)
        order_of(self, text, [
            "raw = await request.body()",
            "caller = bittensor.http_auth.verify(",
            "check_caller(get_metagraph(), caller.hotkey_ss58",
            "payload = DummyRequest.model_validate_json(raw)",
            "result = await handlers.dummy(payload, caller)",
            'return Response(result.model_dump_json(), media_type="application/json")',
        ])
        verify = text[text.index("bittensor.http_auth.verify("):]
        verify = verify[:verify.index("            )\n")]
        for argument in ("headers,", "raw", 'method="POST"', 'path="/dummy"',
                         "self_hotkey_ss58=hotkey_ss58", "expected_crypto_type=", "nonce_store=store"):
            self.assertIn(argument, verify)
        # 11.3: the scheme comes from the server's own mapping, for the hotkey verify reads
        self.assertIn('schemes.get(\n                    headers.get("x-bittensor-hotkey", ""), '
                      "bittensor.CRYPTO_SR25519\n", verify)
        self.assertIn("    sender_crypto_types: Optional[Mapping[str, int]] = None,\n", text)
        self.assertNotIn("require_receiver", text)
        self.assertIn("except bittensor.http_auth.AuthError as error:", text)
        self.assertIn("status_code=401", text)
        self.assertIn("status_code=403", text)
        self.assertIn("except pydantic.ValidationError", text)
        self.assertIn("status_code=422", text)
        self.assertIn("class Handlers(Protocol):", text)
        self.assertIn("async def dummy(self, request: DummyRequest, caller: bittensor.http_auth.Caller) -> DummyResponse:", text)
        self.assertIn("bittensor.http_auth.InMemoryNonceStore()", text)
        self.assertIn("metagraph.by_hotkey(hotkey_ss58)", text)
        self.assertIn("neuron.validator_permit", text)
        self.assertIn("bittensor.ServeAxon(netuid=netuid, ip=ip, port=port)", text)
        self.assertIn("def create_app(**kwargs) -> FastAPI:", text)
        self.assertIn("uvicorn.run(", text)
        compiles(self, text)
        scans_clean(self, server)

    def test_dummy_client_signs_what_it_sends(self):
        out, _tasks = generate(TEMPLATE)
        _server, client = out["template/protocol.py"]
        self.assertEqual((client.path, client.kind), ("template/protocol_v11_client.py", "client"))
        text = client.text
        self.assertEqual(text.splitlines()[0], "# slra-scaffold/2 client from template/protocol.py")
        self.assertIn("DEFAULT_TIMEOUT = 12.0\n", text)
        self.assertIn("async def query_dummy(\n", text)
        self.assertIn("-> list[Optional[DummyResponse]]:", text)
        self.assertIn("body = request.model_dump_json().encode()", text)
        self.assertIn("if neuron.axon is None:\n        return None", text)
        self.assertIn('bittensor.http_auth.sign(wallet, method="POST", path="/dummy", body=body, receiver_ss58=neuron.hotkey)', text)
        self.assertIn('client.post(f"http://{neuron.axon}/dummy", content=body, headers=headers)', text)
        self.assertIn("except httpx.HTTPError:", text)
        self.assertIn("DummyResponse.model_validate_json(response.content)", text)
        order_of(self, text, ["headers = bittensor.http_auth.sign(", 'headers["Content-Type"] = "application/json"', "await client.post("])
        compiles(self, text)
        scans_clean(self, client)

    def test_relative_import_only_inside_a_package(self):
        out, _tasks = generate(TEMPLATE)
        server, client = out["template/protocol.py"]
        self.assertIn("from .protocol_v11 import DummyRequest, DummyResponse\n", server.text)
        self.assertIn("from .protocol_v11 import DummyRequest, DummyResponse\n", client.text)
        files = {rel: text for rel, text in TEMPLATE.items() if rel != "template/__init__.py"}
        files["neurons/miner.py"] = files["neurons/miner.py"].replace(
            "import template\n", "import template.protocol\n")
        out, _tasks = generate(files)
        server, client = out["template/protocol.py"]
        self.assertIn("from protocol_v11 import DummyRequest, DummyResponse\n", server.text)
        self.assertIn("from protocol_v11 import DummyRequest, DummyResponse\n", client.text)

    def test_tasks_for_handlers_and_call_sites(self):
        _out, tasks = generate(TEMPLATE)
        where = {t.kind: (t.path, t.line) for t in tasks}
        self.assertEqual(where["forward"], ("neurons/miner.py", 6))
        self.assertEqual(where["blacklist"], ("neurons/miner.py", 10))
        self.assertEqual(where["priority"], ("neurons/miner.py", 13))
        self.assertEqual(where["call-site"], ("template/validator/forward.py", 5))
        [forward] = tasks_of(tasks, "forward")
        self.assertIn("Handlers.dummy", forward.message)
        [blacklist] = tasks_of(tasks, "blacklist")
        self.assertIn("check_caller", blacklist.message)
        [call] = tasks_of(tasks, "call-site")
        self.assertIn("query_dummy(", call.message)
        self.assertIn("timeout=12.0", call.message)
        self.assertIn("deserialize", call.message)
        self.assertIn("template/protocol_v11_client.py", call.message)

    def test_unattached_and_streaming(self):
        out, tasks = generate(SERVED)
        server, client = out["proto.py"]
        self.assertIn('@router.post("/ask")', server.text)
        self.assertNotIn("/other", server.text)
        self.assertNotIn("Other", client.text)
        self.assertNotIn("talk", server.text.lower())
        self.assertNotIn("talk", client.text.lower())
        [unattached] = tasks_of(tasks, "not-attached")
        self.assertEqual((unattached.path, unattached.line), ("proto.py", 8))
        self.assertIn("Other", unattached.message)
        [streaming] = tasks_of(tasks, "streaming")
        self.assertEqual((streaming.path, streaming.line), ("proto.py", 12))
        [attach] = tasks_of(tasks, "attach")
        self.assertEqual((attach.path, attach.line), ("serve.py", 16))
        self.assertIn("lambda", attach.message)

    def test_without_attach_every_concrete_synapse_is_served(self):
        files = {"proto.py": SERVED["proto.py"].split("\n\n\nclass Talk")[0] + "\n"}
        out, tasks = generate(files)
        server, _client = out["proto.py"]
        self.assertIn('@router.post("/ask")', server.text)
        self.assertIn('@router.post("/other")', server.text)
        self.assertEqual(sorted((t.kind, t.line) for t in tasks if t.kind == "forward"),
                         [("forward", 4), ("forward", 8)])
        self.assertEqual(tasks_of(tasks, "not-attached"), [])

    def test_route_names_do_not_shadow_router_locals(self):
        files = {"proto.py": "import bittensor as bt\n\n\nclass Store(bt.Synapse):\n    q: str\n"}
        out, _tasks = generate(files)
        server, _client = out["proto.py"]
        self.assertIn('@router.post("/store")\n    async def store_route(request: Request) -> Response:\n', server.text)
        self.assertIn("nonce_store=store,", server.text)
        self.assertIn("async def store(self, request: StoreRequest", server.text)
        compiles(self, server.text)


class PlanTests(unittest.TestCase):
    def plan(self, files):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root, files)
            result = plan_scaffold(root, SDK)
            self.assertEqual(sorted(p.name for p in root.rglob("*_v11*.py")), [])  # planning writes nothing
            return result

    def test_plan_scaffold_template(self):
        result = self.plan(TEMPLATE)
        self.assertEqual([(f.path, f.kind, f.source) for f in result.files], [
            ("template/protocol_v11.py", "models", "template/protocol.py"),
            ("template/protocol_v11_server.py", "server", "template/protocol.py"),
            ("template/protocol_v11_client.py", "client", "template/protocol.py"),
        ])
        for generated in result.files:
            compiles(self, generated.text)
            scans_clean(self, generated)
            self.assertEqual(check_scaffold(generated.path, generated.text), [])
        self.assertEqual((result.existing, result.withheld), ((), ()))
        self.assertEqual(sorted({t.kind for t in result.tasks}),
                         ["blacklist", "call-site", "deserialize", "forward", "priority"])

    def test_two_modules_with_the_same_outputs_get_nothing(self):
        synapse = "import bittensor as bt\n\n\nclass {name}(bt.Synapse):\n    q: str\n"
        result = self.plan({
            "pkg/__init__.py": synapse.format(name="A"),
            "pkg/pkg.py": synapse.format(name="B"),
            "serve.py": (
                "import bittensor as bt\nfrom pkg import A\nfrom pkg.pkg import B\n\n\n"
                "def a(synapse: A) -> A:\n    return synapse\n\n\n"
                "def b(synapse: B) -> B:\n    return synapse\n\n\n"
                "axon = bt.axon()\naxon.attach(forward_fn=a)\naxon.attach(forward_fn=b)\n"
            ),
        })
        self.assertEqual(result.files, ())
        self.assertEqual(sorted({path for path, _ in result.withheld}),
                         ["pkg/pkg_v11.py", "pkg/pkg_v11_client.py", "pkg/pkg_v11_server.py"])
        conflicts = [t for t in result.tasks if t.kind == "conflict"]
        self.assertEqual(sorted(t.path for t in conflicts), ["pkg/__init__.py", "pkg/pkg.py"])
        self.assertIn("pkg/pkg_v11_server.py", conflicts[0].message)

    def test_no_synapse_no_files(self):
        result = self.plan({"pkg/m.py": "import bittensor as bt\n\nbt.logging.info('x')\n"})
        self.assertEqual((result.files, result.tasks, result.existing, result.withheld), ((), (), (), ()))


if __name__ == "__main__":
    unittest.main()
