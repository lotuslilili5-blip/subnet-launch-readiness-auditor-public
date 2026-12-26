"""The adapter: files that `migrate apply --adapter` puts into a repository.

They let code written for bittensor 10 run on bittensor 11. To this tool they
are data: read as text and indexed with `ast`, never imported or run.
`tools/adapter/build.py` writes them from the official bittensor 10.5.0 wheel.

`probes.py` is not one of them: it holds the questions that `migrate prove` asks both SDKs.
"""

from __future__ import annotations

import ast
import functools
import hashlib
from collections.abc import Sequence
from pathlib import Path

from ..sdkindex import SdkIndex, Symbol, index_modules

HERE = Path(__file__).resolve().parent
CORE = "bittensor_v10.py"
NET = "bittensor_v10_net.py"  # Axon, Dendrite and Synapse; CORE loads it when they are used
FILES = (CORE, NET)
MARKER = "# slra-adapter/1"
# The same files as a package, for `migrate apply --adapter --package`: `pyproject.toml` is beside them. The commit is
# one of the public repository that has both files as they are here; `tools/check_package.py` installs and compares them.
PACKAGE = "bittensor-v10-adapter"
PACKAGE_COMMIT = "404bd2d4011e74361fb629144ee6c41b52493022"
PACKAGE_URL = (
    "https://github.com/lotuslilili5-blip/subnet-launch-readiness-auditor-public/archive/"
    f"{PACKAGE_COMMIT}.zip#subdirectory=auditor/migrate/adapter"
)
# Import name -> requirement, for what the files import and bittensor 11 does not bring. The
# requirements are bittensor 10.5.0's own; it asks for any uvicorn, and 0.20.0 is the oldest tried.
REQUIRES = {
    CORE: {"numpy": "numpy>=2.0.1,<3.0.0"},
    NET: {"aiohttp": "aiohttp>=3.13.4,<4.0", "fastapi": "fastapi>=0.110.1", "uvicorn": "uvicorn>=0.20.0"},
}
# The same for single names, which import theirs when they are used.
_RAW = {"async_substrate_interface": "async-substrate-interface>=2.0.4,<3.0.0"}
REQUIRES_LATER = {
    "substrate": _RAW,
    # calls that a subnet composes, signs and sends itself
    "compose_call": _RAW,
    "validate_extrinsic_params": _RAW,
    "sign_and_send_extrinsic": _RAW,
    "get_extrinsic_fee": _RAW,
    "Tensor": {"msgpack_numpy": "msgpack-numpy-opentensor~=0.5"},
}


def text(name: str) -> str:
    return data(name).decode("utf-8")


@functools.lru_cache(maxsize=None)
def data(name: str) -> bytes:
    """The file as this tool writes it, whatever line endings the tool's own checkout has."""
    return (HERE / name).read_bytes().replace(b"\r\n", b"\n")


@functools.lru_cache(maxsize=None)
def sha256(name: str) -> str:
    return hashlib.sha256(data(name)).hexdigest()


def is_unchanged(name: str, content: bytes) -> bool:
    """Whether `content` is the file `name` as this tool writes it; the line endings of a checkout do not count."""
    return hashlib.sha256(content.replace(b"\r\n", b"\n")).hexdigest() == sha256(name)


@functools.lru_cache(maxsize=None)
def _tables() -> dict[str, dict[str, str]]:
    """The core file's tables: `_NAMES` and `_NET_NAMES` (bittensor 10 module -> its names) and `_OLD_NAMES`."""
    found = {}
    for node in ast.parse(text(CORE)).body:
        name = ast.unparse(node.targets[0]) if isinstance(node, ast.Assign) else ""
        if name in ("_NAMES", "_NET_NAMES", "_OLD_NAMES"):
            found[name] = ast.literal_eval(node.value)
    return found


@functools.lru_cache(maxsize=None)
def name_table() -> dict[str, str]:
    """Every public name the adapter carries -> the bittensor 10 module that defines it."""
    tables = _tables()["_NAMES"] | _tables()["_NET_NAMES"]
    return {name: module for module, names in tables.items() for name in names.split()}


@functools.lru_cache(maxsize=None)
def net_names() -> frozenset[str]:
    """The names that need NET next to CORE."""
    return frozenset(name for names in _tables()["_NET_NAMES"].values() for name in names.split())


def old_names() -> dict[str, str]:
    """The lower-case names bittensor 9 still had for its classes -> the class."""
    return _tables()["_OLD_NAMES"]


@functools.lru_cache(maxsize=None)
def modules() -> dict[str, str]:
    """The bittensor 10 modules it answers for, by the last part of their path: `balance` -> `bittensor.utils.balance`.

    `bittensor_v10.utils.balance` and `bittensor_v10.balance` are both that module.
    """
    paths = set()
    for module in name_table().values():
        parts = module.split(".")
        if parts[0] == "bittensor":
            paths |= {".".join(parts[:size]) for size in range(2, len(parts) + 1)}
    found: dict[str, str] = {}
    for path in sorted(paths, key=lambda path: path.count(".")):
        found.setdefault(path.rpartition(".")[2], path)
    return found


@functools.lru_cache(maxsize=None)
def lacks(v10: SdkIndex) -> tuple[str, ...]:
    """The names of `import bittensor` in bittensor 10 that the adapter does not have."""
    return tuple(name for name in v10.names(v10.package) if resolve([name]) is None)


@functools.lru_cache(maxsize=None)
def surface() -> SdkIndex:
    """What the adapter defines, under `bittensor_v10.`; what it only refers to does not resolve."""
    core, net = CORE.removesuffix(".py"), NET.removesuffix(".py")
    loads = f"from {net} import {', '.join(sorted(net_names()))}\n"
    return index_modules(core, {core: f"{text(CORE)}\n{loads}", net: text(NET)})


def resolve(parts: Sequence[str]) -> Symbol | None:
    """What `bittensor_v10.<parts>` is, as the file itself answers; `None` when it lacks it.

    A first name it lacks is the installed SDK's, if that has it. What hangs below a value
    (`NETWORKS.index`), and what a class takes from a base of another package
    (`Synapse.model_fields`), is their own affair, so the answer is the value or the class.
    """
    root, inside = CORE.removesuffix(".py"), "bittensor"
    parts = [old_names().get(part, part) if index == 0 else part for index, part in enumerate(parts)]
    for index, part in enumerate(parts):
        found = surface().resolve(f"{root}.{part}") if index == 0 or part in name_table() else None
        if f"{inside}.{part}" in modules().values():
            inside = f"{inside}.{part}"
        elif found is not None:
            for below in parts[index + 1 :]:
                if found.kind in ("function", "method"):
                    return None  # the adapter's have no cache_info() or other extras
                if found.kind != "class":
                    return found
                member = surface().members(found.qualname).get(below)
                if member is None:
                    return found if surface().inherits_unknown(found.qualname) else None
                found = member
            return found
        elif part in modules():
            inside = modules()[part]
        else:
            return None
    return Symbol(inside, "module")
