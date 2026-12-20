"""Finding bittensor 10 Synapse protocols (auditor.migrate.synapses). Static, offline."""

import tempfile
import unittest
from pathlib import Path

from auditor.files import load_repo
from auditor.migrate.scan import load_sdk
from auditor.migrate.synapses import find_protocol

SDK = load_sdk()

TEMPLATE = {
    "template/__init__.py": "from . import protocol\n",
    "template/protocol.py": (
        "import typing\n"
        "import bittensor as bt\n"
        "\n"
        "\n"
        "class Dummy(bt.Synapse):\n"
        "    dummy_input: int\n"
        "    dummy_output: typing.Optional[int] = None\n"
        "\n"
        "    def deserialize(self) -> int:\n"
        "        return self.dummy_output\n"
    ),
    "template/base/__init__.py": "",
    "template/base/miner.py": (
        "import bittensor as bt\n"
        "\n"
        "\n"
        "class BaseMinerNeuron:\n"
        "    def __init__(self):\n"
        "        self.axon = bt.axon()\n"
        "        self.axon.attach(\n"
        "            forward_fn=self.forward,\n"
        "            blacklist_fn=self.blacklist,\n"
        "            priority_fn=self.priority,\n"
        "        )\n"
    ),
    "neurons/miner.py": (
        "import template\n"
        "from template.base.miner import BaseMinerNeuron\n"
        "\n"
        "\n"
        "class Miner(BaseMinerNeuron):\n"
        "    async def forward(self, synapse: template.protocol.Dummy) -> template.protocol.Dummy:\n"
        "        synapse.dummy_output = synapse.dummy_input * 2\n"
        "        return synapse\n"
        "\n"
        "    async def blacklist(self, synapse: template.protocol.Dummy):\n"
        "        return False, 'ok'\n"
        "\n"
        "    async def priority(self, synapse: template.protocol.Dummy) -> float:\n"
        "        return 0.0\n"
    ),
    "template/validator/__init__.py": "",
    "template/validator/forward.py": (
        "from template.protocol import Dummy\n"
        "\n"
        "\n"
        "async def forward(self):\n"
        "    responses = await self.dendrite(\n"
        "        axons=[],\n"
        "        synapse=Dummy(dummy_input=self.step),\n"
        "        deserialize=True,\n"
        "    )\n"
        "    return responses\n"
    ),
}


def protocol_of(files):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for rel, text in files.items():
            path = root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        return find_protocol(load_repo(root), SDK)


def by_name(protocol, name, path=None):
    found = [s for s in protocol.synapses if s.name == name and (path is None or s.path == path)]
    assert len(found) == 1, (name, path, [(s.name, s.path) for s in protocol.synapses])
    return found[0]


class SynapseDiscoveryTests(unittest.TestCase):
    def test_template_dummy(self):
        protocol = protocol_of(TEMPLATE)
        self.assertTrue(protocol.attach_found)
        dummy = by_name(protocol, "Dummy")
        self.assertEqual((dummy.path, dummy.line), ("template/protocol.py", 5))
        self.assertTrue(dummy.attached)
        self.assertFalse(dummy.streaming or dummy.is_base or dummy.in_tests)
        self.assertEqual([f.name for f in dummy.fields], ["dummy_input", "dummy_output"])
        self.assertEqual(dummy.fields[0].annotation, "int")
        self.assertIsNone(dummy.fields[0].default)
        self.assertTrue(dummy.fields[0].required)
        self.assertEqual(dummy.fields[1].annotation, "typing.Optional[int]")
        self.assertEqual(dummy.fields[1].default, "None")
        self.assertEqual(
            dummy.sides,
            {"dummy_input": frozenset({"request"}), "dummy_output": frozenset({"response"})},
        )
        self.assertEqual(
            sorted((h.kind, h.name, h.path, h.line) for h in dummy.handlers),
            [
                ("blacklist", "blacklist", "neurons/miner.py", 10),
                ("forward", "forward", "neurons/miner.py", 6),
                ("priority", "priority", "neurons/miner.py", 13),
            ],
        )
        self.assertEqual(dummy.methods, (("deserialize", "template/protocol.py", 9),))
        self.assertEqual(len(dummy.call_sites), 1)
        site = dummy.call_sites[0]
        self.assertEqual((site.path, site.line, site.timeout, site.deserialize),
                         ("template/validator/forward.py", 5, None, True))
        self.assertEqual(protocol.unresolved, ())

    def test_inherited_fields_and_bases(self):
        protocol = protocol_of(
            {
                "common/__init__.py": "",
                "common/protocol.py": (
                    "from typing import Optional\n"
                    "import bittensor as bt\n"
                    "from pydantic import ConfigDict, Field\n"
                    "\n"
                    "\n"
                    "class Base(bt.Synapse):\n"
                    "    model_config = ConfigDict(arbitrary_types_allowed=True)\n"
                    "    version: Optional[int] = Field(default=None)\n"
                    "\n"
                    "\n"
                    "class GetIndex(Base):\n"
                    "    index: Optional[str] = Field(default=None, frozen=False)\n"
                    "\n"
                    "\n"
                    "class GetBucket(Base):\n"
                    "    bucket_id: Optional[str] = Field(default=None, frozen=True)\n"
                ),
            }
        )
        base = by_name(protocol, "Base")
        self.assertTrue(base.is_base)
        index = by_name(protocol, "GetIndex")
        self.assertFalse(index.is_base)
        self.assertEqual([(f.name, f.owner) for f in index.fields], [("version", "Base"), ("index", "GetIndex")])
        self.assertEqual(index.config, ("model_config = ConfigDict(arbitrary_types_allowed=True)", "common/protocol.py", 7))
        self.assertEqual({f.path for f in index.fields}, {"common/protocol.py"})
        bucket = by_name(protocol, "GetBucket")
        self.assertTrue(bucket.fields[1].frozen)
        self.assertEqual(bucket.sides["bucket_id"], frozenset({"request"}))
        self.assertFalse(protocol.attach_found)

    def test_aliases_and_from_imports(self):
        protocol = protocol_of(
            {
                "a.py": "from bittensor import Synapse as S\n\nclass A(S):\n    x: int\n",
                "b.py": "import bittensor\n\nclass B(bittensor.Synapse):\n    x: int\n",
                "c.py": "from bittensor.core.synapse import Synapse\n\nclass C(Synapse):\n    x: int\n",
                "d.py": "class D(object):\n    x: int\n",
            }
        )
        self.assertEqual(sorted(s.name for s in protocol.synapses), ["A", "B", "C"])

    def test_streaming_synapse_is_marked(self):
        protocol = protocol_of({"p.py": "import bittensor as bt\n\nclass P(bt.StreamingSynapse):\n    q: str\n"})
        self.assertTrue(by_name(protocol, "P").streaming)

    def test_positional_attach_and_unresolved(self):
        protocol = protocol_of(
            {
                "proto.py": "import bittensor as bt\n\nclass Q(bt.Synapse):\n    x: int\n",
                "srv.py": (
                    "import bittensor as bt\n"
                    "from proto import Q\n"
                    "\n"
                    "\n"
                    "class M:\n"
                    "    def start(self):\n"
                    "        axon = bt.axon()\n"
                    "        axon.attach(self.f, self.b)\n"
                    "        axon.attach(forward_fn=lambda s: s)\n"
                    "\n"
                    "    def f(self, synapse: Q) -> Q:\n"
                    "        return synapse\n"
                    "\n"
                    "    def b(self, synapse: Q):\n"
                    "        return False, ''\n"
                ),
            }
        )
        q = by_name(protocol, "Q")
        self.assertTrue(q.attached)
        self.assertEqual(sorted((h.kind, h.name) for h in q.handlers), [("blacklist", "b"), ("forward", "f")])
        self.assertEqual(len(protocol.unresolved), 1)
        self.assertEqual(protocol.unresolved[0][:2], ("srv.py", 9))
        self.assertIn("lambda", protocol.unresolved[0][2])

    def test_unsure_side_is_empty(self):
        protocol = protocol_of({"p.py": "import bittensor as bt\n\nclass P(bt.Synapse):\n    note: str = ''\n"})
        self.assertEqual(by_name(protocol, "P").sides, {"note": frozenset()})

    def test_test_paths_give_no_signals(self):
        files = dict(TEMPLATE)
        files["tests/test_dummy.py"] = (
            "import bittensor as bt\n"
            "from template.protocol import Dummy\n"
            "\n"
            "\n"
            "def test_it():\n"
            "    Dummy(dummy_input=1, dummy_output=2)\n"
            "\n"
            "\n"
            "class Probe(bt.Synapse):\n"
            "    x: int\n"
        )
        protocol = protocol_of(files)
        self.assertEqual(by_name(protocol, "Dummy").sides["dummy_output"], frozenset({"response"}))
        self.assertTrue(by_name(protocol, "Probe").in_tests)

    def test_duplicate_names_in_two_modules(self):
        synapse = "import bittensor as bt\n\nclass GetIndex(bt.Synapse):\n    index: str = ''\n"
        protocol = protocol_of(
            {
                "common/__init__.py": "",
                "common/old.py": synapse,
                "common/new.py": synapse,
                "neurons/miner.py": (
                    "import bittensor as bt\n"
                    "from common.new import GetIndex\n"
                    "\n"
                    "\n"
                    "class Miner:\n"
                    "    def __init__(self):\n"
                    "        bt.axon().attach(forward_fn=self.get_index)\n"
                    "\n"
                    "    async def get_index(self, synapse: GetIndex) -> GetIndex:\n"
                    "        synapse.index = 'x'\n"
                    "        return synapse\n"
                ),
            }
        )
        self.assertTrue(by_name(protocol, "GetIndex", "common/new.py").attached)
        self.assertFalse(by_name(protocol, "GetIndex", "common/old.py").attached)

    def test_string_annotation_and_relative_import(self):
        protocol = protocol_of(
            {
                "pkg/__init__.py": "",
                "pkg/protocol.py": "import bittensor as bt\n\nclass Ask(bt.Synapse):\n    q: str\n    a: str = ''\n",
                "pkg/serve.py": (
                    "import bittensor as bt\n"
                    "from .protocol import Ask\n"
                    "\n"
                    "\n"
                    "async def answer(synapse: 'Ask') -> 'Ask':\n"
                    "    synapse.a = synapse.q\n"
                    "    return synapse\n"
                    "\n"
                    "\n"
                    "bt.axon().attach(forward_fn=answer)\n"
                ),
            }
        )
        ask = by_name(protocol, "Ask")
        self.assertTrue(ask.attached)
        self.assertEqual(ask.sides, {"q": frozenset({"request"}), "a": frozenset({"response"})})


if __name__ == "__main__":
    unittest.main()
