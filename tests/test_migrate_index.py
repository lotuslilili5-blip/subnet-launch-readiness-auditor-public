"""Tests for the import-free bittensor symbol index (auditor.migrate.sdkindex).

Every test builds a small fake wheel, so nothing here needs bittensor or
network access.
"""

from __future__ import annotations

import contextlib
import hashlib
import inspect
import io
import json
import re
import tempfile
import unittest
import zipfile
from pathlib import Path

from auditor.migrate.sdkindex import (
    Param,
    SdkIndex,
    SdkIndexError,
    Symbol,
    build_index,
    dumps,
    main,
)

MINI_WHEEL = {
    "bittensor-0.0.1.dist-info/METADATA": (
        "Metadata-Version: 2.1\nName: bittensor\nVersion: 0.0.1\n"
    ),
    "bittensor/__init__.py": '''
from ._core import Thing, make
from . import tools
from .extra import *
from .logs import logging
from .sync import SyncClient
import ext_pkg as _ext

thing = Thing
Key = _ext.Key
__version__ = "0.0.1"
_NOTE = "gone"
_REMOVED_V10_HINTS = {"Old": "use " "Thing", "axon": _NOTE}
''',
    "bittensor/_core.py": '''
class Base:
    netuid: int
    tempo = 360

    def ping(self, x, *, y=1):
        return x

    @property
    def height(self):
        return 1

    @staticmethod
    def util(a, b=0):
        return a

    @classmethod
    def make_default(cls, n):
        return cls()


class Items:
    def get(self, key):
        return key


class Thing(Base):
    def __init__(self, network="x", *, retries=2):
        self.items = Items(self)
        self._state = None
        self.network, (self.endpoint, *self.fallbacks) = network, (network, network)

    async def go(self, a, /, b, *args, c, **kw):
        return a

    def private_key(self):
        return None

    def _hidden(self):
        return None


def make(n):
    return Thing()
''',
    "bittensor/tools.py": "def helper():\n    return 1\n",
    "bittensor/extra.py": (
        '__all__ = ["Shown"]\n\n\nclass Shown:\n    pass\n\n\nclass Hidden:\n    pass\n'
    ),
    "bittensor/logs.py": '''
class Machine:
    def info(self, msg="", prefix="", suffix="", *args, stacklevel=1, **kwargs):
        return None


logging = Machine()
''',
    "bittensor/ns.py": '''
class Subnets:
    def metagraph(self, *args, **kwargs):
        return None

    def extra(self):
        return None
''',
    "bittensor/ns.pyi": '''
class Subnets:
    async def metagraph(self, netuid: int, block: int | None = None, *, commitments: bool = True): ...
''',
    "bittensor/client.py": '''
from .ns import Subnets


class Client:
    def __init__(self, network="finney"):
        self.subnets = Subnets(self)
''',
    "bittensor/sync.py": '''
from .client import Client


class _SyncNamespace:
    def __init__(self, inner, call):
        self._inner = inner


class SyncClient:
    def __init__(self, network="finney"):
        self._client = Client(network)
        self.subnets = _SyncNamespace(self._client.subnets, self._call)

    def _call(self, coro):
        return coro
''',
    "bittensor/cli/cmd.py": "def hidden():\n    return 1\n",
}


class SdkIndexTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        cls.wheel = Path(cls._tmp.name) / "bittensor-0.0.1-py3-none-any.whl"
        with zipfile.ZipFile(cls.wheel, "w") as archive:
            for name, text in MINI_WHEEL.items():
                archive.writestr(name, text)
        cls.sha = hashlib.sha256(cls.wheel.read_bytes()).hexdigest()

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def index(self) -> SdkIndex:
        data = build_index(self.wheel, expected_sha256=self.sha, license="MIT")
        return SdkIndex.from_dict(data)

    def test_resolves_classes_aliases_members_and_params(self) -> None:
        idx = self.index()
        thing = idx.resolve("bittensor.Thing")
        self.assertEqual(thing.kind, "class")
        self.assertEqual(
            thing.params,
            (
                Param("network", "positional_or_keyword", True),
                Param("retries", "keyword_only", True),
            ),
        )
        self.assertEqual(idx.resolve("bittensor.thing").qualname, "bittensor._core.Thing")
        self.assertEqual([p.name for p in idx.resolve("bittensor.Thing.ping").params], ["x", "y"])
        self.assertEqual(idx.resolve("bittensor.Thing.height").kind, "property")  # inherited
        self.assertEqual(idx.resolve("bittensor.Thing.items.get").kind, "method")  # attribute target
        self.assertEqual(
            [p.kind for p in idx.resolve("bittensor.Thing.go").params],
            [
                "positional_only",
                "positional_or_keyword",
                "var_positional",
                "keyword_only",
                "var_keyword",
            ],
        )
        self.assertEqual(idx.resolve("bittensor.tools.helper").kind, "function")
        self.assertTrue(idx.is_module("bittensor.tools"))
        self.assertFalse(idx.is_module("bittensor.Thing"))

    def test_unknown_private_excluded_and_external(self) -> None:
        idx = self.index()
        self.assertIsNone(idx.resolve("bittensor.Missing"))
        self.assertIsNone(idx.resolve("bittensor._NOTE"))
        self.assertEqual(
            idx.resolve("bittensor.Key"),
            Symbol("bittensor.Key", "external", None, "ext_pkg.Key"),
        )
        self.assertEqual(idx.resolve("bittensor.Key.sign").kind, "external")
        self.assertEqual(idx.resolve("bittensor.Key.sign").target, "ext_pkg.Key.sign")

    def test_removed_hints_resolve_constants(self) -> None:
        self.assertEqual(self.index().removed_v10(), {"Old": "use Thing", "axon": "gone"})

    def test_hash_mismatch_refused(self) -> None:
        with self.assertRaises(SdkIndexError):
            build_index(self.wheel, expected_sha256="0" * 64, license="MIT")

    def test_json_round_trip_and_no_secret_shaped_maps(self) -> None:
        data = build_index(self.wheel, expected_sha256=self.sha, license="MIT")
        text = json.dumps(data)
        self.assertIsNone(re.search(r'"private_key"\s*:\s*"', text))
        again = SdkIndex.from_dict(json.loads(text))
        self.assertEqual(again.resolve("bittensor.Thing.items.get").kind, "method")
        self.assertEqual(again.resolve("bittensor.Thing.private_key").kind, "method")
        self.assertEqual((again.version, again.sha256, again.license), ("0.0.1", self.sha, "MIT"))

    def test_dumps_is_valid_json_with_one_record_per_line(self) -> None:
        data = build_index(self.wheel, expected_sha256=self.sha, license="MIT")
        text = dumps(data)
        self.assertEqual(json.loads(text), data)
        records = len(data["modules"]) + len(data["classes"]) + len(data["removed_v10"])
        self.assertLess(len(text.splitlines()), records + 16)

    def test_method_decorators_class_attributes_and_privacy(self) -> None:
        idx = self.index()
        self.assertEqual([p.name for p in idx.resolve("bittensor.Thing.util").params], ["a", "b"])
        self.assertEqual(
            idx.resolve("bittensor.Thing.make_default").params,
            (Param("n", "positional_or_keyword", False),),
        )
        self.assertEqual(idx.resolve("bittensor.Thing.netuid").kind, "attribute")
        self.assertEqual(idx.resolve("bittensor.Thing.tempo").kind, "attribute")
        for unpacked in ("network", "endpoint", "fallbacks"):  # self.a, (self.b, *self.c) = ...
            self.assertEqual(idx.resolve(f"bittensor.Thing.{unpacked}").kind, "attribute", unpacked)
        # what a class has for itself is known too, so that a name of an older release can be told from it
        self.assertEqual(idx.resolve("bittensor.Thing._hidden").kind, "method")
        self.assertEqual(idx.resolve("bittensor.Thing._state").kind, "attribute")
        self.assertIsNone(idx.resolve("bittensor.Thing._gone"))
        self.assertIsNone(idx.resolve("bittensor._core"))  # but not what a module has for itself
        self.assertIsNone(idx.resolve("bittensor._core.Thing"))
        members = idx.members("bittensor._core.Thing")
        self.assertTrue({"__init__", "go", "items", "ping", "height", "netuid", "_hidden"} <= set(members))
        self.assertEqual(members["ping"].qualname, "bittensor._core.Base.ping")

    def test_module_level_instance_targets_its_class(self) -> None:
        idx = self.index()
        logging = idx.resolve("bittensor.logging")
        self.assertEqual((logging.kind, logging.target), ("attribute", "bittensor.logs.Machine"))
        self.assertEqual(
            [p.name for p in idx.resolve("bittensor.logging.info").params],
            ["msg", "prefix", "suffix", "args", "stacklevel", "kwargs"],
        )
        self.assertEqual(idx.resolve("bittensor.__version__").kind, "attribute")

    def test_star_import_respects_all(self) -> None:
        idx = self.index()
        self.assertEqual(idx.resolve("bittensor.Shown").kind, "class")
        self.assertIsNone(idx.resolve("bittensor.Hidden"))

    def test_pyi_signatures_override_py_and_names_merge(self) -> None:
        idx = self.index()
        self.assertEqual(
            idx.resolve("bittensor.ns.Subnets.metagraph").params,
            (
                Param("netuid", "positional_or_keyword", False),
                Param("block", "positional_or_keyword", True),
                Param("commitments", "keyword_only", True),
            ),
        )
        self.assertEqual(idx.resolve("bittensor.ns.Subnets.extra").kind, "method")

    def test_sync_namespace_proxy_points_at_namespace_class(self) -> None:
        idx = self.index()
        subnets = idx.resolve("bittensor.SyncClient.subnets")
        self.assertEqual((subnets.kind, subnets.target), ("attribute", "bittensor.ns.Subnets"))
        self.assertEqual(
            idx.resolve("bittensor.SyncClient.subnets.metagraph").params[0].name, "netuid"
        )
        self.assertEqual(idx.resolve("bittensor.SyncClient._client").target, "bittensor.client.Client")

    def test_main_refuses_unpinned_version_and_wrong_hash(self) -> None:
        out = Path(self._tmp.name) / "index.json"
        with contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(
                main([str(self.wheel), "--version", "0.0.1", "--out", str(out)]), 3
            )
            self.assertEqual(
                main([str(self.wheel), "--version", "11.3.16", "--out", str(out)]), 3
            )
        self.assertFalse(out.exists())
        self.assertIn("0.0.1", err.getvalue())


DYNAMIC_WHEEL = {
    "bittensor-0.0.2.dist-info/METADATA": (
        "Metadata-Version: 2.1\nName: bittensor\nVersion: 0.0.2\n"
    ),
    "bittensor/__init__.py": '''
from .intents import REGISTRY as _REGISTRY
from . import keys

_EXPORTS = {cls.__name__: cls for cls in _REGISTRY.values()}
globals().update(_EXPORTS)


def __getattr__(name):
    raise AttributeError(name)
''',
    "bittensor/intents/__init__.py": "from .registry import REGISTRY, register\nfrom .ops import Stake\n",
    "bittensor/intents/registry.py": '''
REGISTRY = {}


def register(cls):
    REGISTRY[cls.op] = cls
    return cls
''',
    "bittensor/intents/ops.py": '''
from .registry import register


@register
class Stake:
    op = "stake"

    def __init__(self, netuid, amount):
        self.netuid = netuid


class Helper:
    pass
''',
    "bittensor/keys.py": '''
def __getattr__(name):
    if name == "Wallet":
        from . import intents
        return intents
    raise AttributeError(name)
''',
}


class DynamicExportTests(unittest.TestCase):
    """Names a package creates at import time, which reading the source must model."""

    def build(self, files: dict[str, str]) -> dict:
        with tempfile.TemporaryDirectory() as tmp:
            wheel = Path(tmp) / "bittensor-0.0.2-py3-none-any.whl"
            with zipfile.ZipFile(wheel, "w") as archive:
                for name, text in files.items():
                    archive.writestr(name, text)
            sha = hashlib.sha256(wheel.read_bytes()).hexdigest()
            return build_index(wheel, expected_sha256=sha, license="MIT")

    def test_registered_classes_are_exported_at_the_top_level(self) -> None:
        idx = SdkIndex.from_dict(self.build(DYNAMIC_WHEEL))
        stake = idx.resolve("bittensor.Stake")
        self.assertEqual((stake.kind, stake.qualname), ("class", "bittensor.intents.ops.Stake"))
        self.assertEqual([p.name for p in stake.params], ["netuid", "amount"])
        self.assertIsNone(idx.resolve("bittensor.Helper"))
        # a module __getattr__ that only raises adds no names
        self.assertIsNone(idx.resolve("bittensor.Nope"))

    def test_module_getattr_that_returns_opens_the_module(self) -> None:
        idx = SdkIndex.from_dict(self.build(DYNAMIC_WHEEL))
        self.assertEqual(idx.resolve("bittensor.keys.Wallet").kind, "dynamic")
        self.assertEqual(idx.resolve("bittensor.keys.Wallet.anything").kind, "dynamic")
        self.assertIsNone(idx.resolve("bittensor.intents.Nope"))

    def test_a_package_left_out_of_the_index_is_there_with_names_it_does_not_know(self) -> None:
        idx = SdkIndex.from_dict(self.build({**DYNAMIC_WHEEL, "bittensor/cli/app.py": "def main(): pass\n"}))
        self.assertTrue(idx.is_module("bittensor.cli"))
        self.assertEqual(idx.resolve("bittensor.cli.app.main").kind, "dynamic")
        self.assertIsNone(SdkIndex.from_dict(self.build(DYNAMIC_WHEEL)).resolve("bittensor.cli"))

    def test_names_that_one_assignment_unpacks(self) -> None:
        code = "A, (B, *C) = range(9), [1, 2]\n(D, E) = f()\nclass K:\n    LOW, HIGH = 1, 2\n    M, N = f()\n"
        idx = SdkIndex.from_dict(self.build({**DYNAMIC_WHEEL, "bittensor/slots.py": code}))
        for name in ("A", "B", "C", "D", "E", "K.LOW", "K.HIGH", "K.M", "K.N"):
            with self.subTest(name):
                self.assertEqual(idx.resolve(f"bittensor.slots.{name}").kind, "attribute")

    def test_a_class_with_a_base_from_elsewhere_has_members_the_index_does_not_know(self) -> None:
        code = (
            "import abc\nfrom abc import ABC\nfrom typing import Generic, Protocol, TypeVar\nfrom pydantic import BaseModel\n"
            "T = TypeVar('T')\n"
            "class Failure(Exception): pass\nclass Late(Failure): pass\nclass Model(BaseModel): pass\n"
            "class Plain: pass\nclass Old(object): pass\nclass Shape(ABC, Generic[T]): pass\nclass Kind(Protocol[T]): pass\n"
            "class Meta(abc.ABC): pass\nclass Child(Plain, Old): pass\n"
        )
        idx = SdkIndex.from_dict(json.loads(dumps(self.build({**DYNAMIC_WHEEL, "bittensor/kinds.py": code}))))
        inherits = {
            name: idx.inherits_unknown(f"bittensor.kinds.{name}")
            for name in ("Failure", "Late", "Model", "Plain", "Old", "Shape", "Kind", "Meta", "Child")
        }
        self.assertEqual({name for name, unknown in inherits.items() if unknown}, {"Failure", "Late", "Model"})

    def test_a_dataclass_is_called_with_its_fields(self) -> None:
        code = (
            "import dataclasses\nfrom dataclasses import KW_ONLY, InitVar, dataclass, field\nfrom typing import ClassVar\n"
            "@dataclass\nclass Base:\n    op: ClassVar[str]\n    netuid: int\n    tip: int = 0\n    note = 'x'\n"
            "@dataclasses.dataclass(eq=False)\nclass Child(Base):\n    netuid: str\n    uids: list = field(default_factory=list)\n"
            "    made: int = field(init=False)\n    seed: InitVar[int] = 1\n    named: int = field(kw_only=True)\n"
            "    _: KW_ONLY\n    last: int\n"
            "class Plain(Child):\n    extra: int\n"
            "@dataclass(kw_only=True)\nclass Named:\n    a: int\n    b: int = field(default=1, kw_only=False)\n"
            "@dataclass(init=False)\nclass Bare:\n    a: int\n"
            "@dataclass\nclass Own:\n    a: int\n    def __init__(self, other): pass\n"
            "@dataclass\nclass Empty: pass\n"
            "@dataclass\nclass Fewer(Base):\n    tip: ClassVar[int] = 3\n"
            "class NoData:\n    a: int\n"
        )
        idx = SdkIndex.from_dict(json.loads(dumps(self.build({**DYNAMIC_WHEEL, "bittensor/data.py": code}))))
        module: dict = {"__name__": "data"}  # what Python itself makes of the same classes
        exec(compile(code, "data.py", "exec", dont_inherit=True), module)
        for name in ("Base", "Child", "Plain", "Named", "Own", "Empty", "Fewer"):
            made = tuple(
                Param(p.name, p.kind.name.lower(), p.default is not p.empty)
                for p in inspect.signature(module[name]).parameters.values()
            )
            self.assertEqual(idx.resolve(f"bittensor.data.{name}").params, made, name)
        for name in ("Bare", "NoData"):  # no constructor of their own: not known, so never judged
            self.assertIsNone(idx.resolve(f"bittensor.data.{name}").params, name)

    def test_unmodelled_globals_update_is_refused(self) -> None:
        files = {**DYNAMIC_WHEEL, "bittensor/keys.py": "globals().update({'X': 1})\n"}
        with self.assertRaisesRegex(SdkIndexError, "bittensor.keys"):
            self.build(files)
        files = {**DYNAMIC_WHEEL, "bittensor/keys.py": "globals()['X'] = 1\n"}
        with self.assertRaisesRegex(SdkIndexError, "bittensor.keys"):
            self.build(files)
