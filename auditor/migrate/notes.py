"""Things to check that raise no error: a value that changes, or a package that is gone.

A finding is code bittensor 11.3 cannot run. A note is code that runs and may do
something else than under 10.x, or a package that only bittensor 10 installed. Notes
are shown beside the findings; they never count as one and never change an exit code.
"""

from __future__ import annotations

import ast
from collections.abc import Iterable
from dataclasses import dataclass

from ..files import Repo
from ..imports import catches_import, type_checking
from . import adapter
from .adapted import ADAPTER
from .deps import find_pins, overlap
from .rules import ZERO_ACCOUNT

# The version_key bittensor 10.5.0 sends unless told otherwise (its settings.version_as_int).
V10_VERSION_KEY = 10005000

VERSION_KEY = "set-weights-version-key"
ZERO_OWNER = "zero-owner"
SELLS_ALL = "sells-everywhere"
UNDECLARED = "undeclared-package"
REPLACED = "replaced-name"
STAND_IN = "stand-in"
SDK_ASKED = "installed-sdk"
RUN_TIME = "name-at-run-time"
OLD_COMPANION = "old-companion"
UNREAD = "unread-package"
SUPERSEDED = "superseded-package"
OWN_NAME = "own-name"
EARLIER_11 = "earlier-11"

VERSION_KEY_MESSAGE = (
    f"No version_key, so 11.3 sends 0; bittensor 10.5.0 sent {V10_VERSION_KEY} by default. A subnet "
    "that sets WeightsVersionKey refuses weights with a lower key; where weights are committed first, the "
    "commit still reports success and they are dropped when they are revealed. Pass the key your subnet asks "
    "for: version_key=subtensor.query(bittensor.storage.SubtensorModule.WeightsVersionKey, [netuid])."
)
ZERO_OWNER_MESSAGE = (
    "For a hotkey nobody owns, 11.3 returns the all-zero account "
    f"{ZERO_ACCOUNT}, where bittensor 10 returned None. Compare with that address: a check for "
    "None, or for an empty value, no longer catches it."
)
SELLS_ALL_MESSAGE = (
    "This sells the hotkey's stake on every subnet, with no price limit. bittensor 10's unstake_all emptied one "
    "subnet, with a limit of 0.5 %: that is bittensor.RemoveStake(hotkey_ss58=..., netuid=..., "
    "amount_alpha=\"all\", rate_tolerance=0.005). Nothing to do if every subnet is meant."
)
REPLACED_MESSAGE = (
    "This replaces {name} in the installed package. On bittensor 11, code that takes {name} from the "
    "adapter has the adapter's own and does not see that: replace it in {where} instead."
)
RUN_TIME_MESSAGE = (
    "{func}() asks the adapter for a name that is chosen at run time. It has bittensor 10's names, except {lacks}: "
    "asked for one of those, it answers as if bittensor had no such name."
)
RUN_TIME_CHANGE_MESSAGE = "{func}() changes the adapter. Files that import bittensor itself do not see that."
SDK_ASKED_MESSAGE = (
    "This gives the test the installed bittensor and not the adapter. If the test is about what your code uses, "
    "ask for the adapter's module ({where})."
)
OLD_COMPANION_MESSAGE = (
    "The adapter uses {name}, and was tried with the versions that bittensor 10.5.0 asks for ({wanted}). This asks "
    "for {spec}, so it may fail in the adapter: raise it if you can, and run your tests."
)
UNREAD_MESSAGE = (
    "{name} is installed from git, and its code was not read here. If it uses bittensor 10, it does not run on 11 "
    "either: scan that repository too."
)
SUPERSEDED_MESSAGE = (
    "{package} is superseded by bittensor 11, but {names} may still use it: installed from git, not read here. Keep "
    "this requirement until you have looked."
)
OWN_NAME_MESSAGE = (
    "The repository sets {name} here itself. So its uses are not reported: they work on bittensor 11 once this line "
    "has run, and only as far as what is put there does the same."
)
EARLIER_11_MESSAGE = (
    "This asks for bittensor 11 already, but not for {target}, which this check compares with. Nothing else was found, "
    "so nothing has to change."
)
STAND_IN_MESSAGE = (
    "This puts a stand-in for bittensor into sys.modules. While it is there, the adapter gives out its names. Only "
    "None in its place, for a bittensor that is missing, goes unseen: put None in the place of {where} instead."
)

# Import name -> distributions that make it importable, for what installing bittensor 10.5.0
# brings along and installing 11.3.16 does not (both resolved with their own requirements on
# 2026-12-22). The first is the one to declare; the others are the same module under another
# name, or common packages that always require it (their PyPI metadata on that day).
# bittensor_wallet is missing on purpose: rule B-WALLET covers it.
_ARRAYS = (
    "pandas", "scipy", "scikit-learn", "matplotlib", "transformers", "datasets", "torchvision",
    "onnxruntime", "xgboost", "lightgbm", "diffusers", "accelerate", "sentence-transformers",
    "peft", "gradio", "vllm", "numba", "statsmodels", "yfinance",
)
_REQUESTERS = (
    "docker", "diffusers", "vllm", "substrate-interface", "web3", "google-cloud-storage",
    "kaggle", "ccxt", "yfinance",
)
_WEB = ("gradio", "vllm")
_AIOHTTP = ("aiohttp", "bittensor-cli", "vllm", "web3", "litellm", "ccxt")
V10_ONLY_PACKAGES: dict[str, tuple[str, ...]] = {
    "aiohttp": _AIOHTTP,
    "aiosqlite": ("aiosqlite", "async-substrate-interface", "bittensor-cli"),
    "anyio": ("anyio", "fastapi", "httpx", "openai", "sse-starlette", "litellm", *_WEB),
    "async_substrate_interface": ("async-substrate-interface", "bittensor-cli"),
    "asyncstdlib": ("asyncstdlib",),
    "attr": ("attrs", *_AIOHTTP),
    "attrs": ("attrs", *_AIOHTTP),
    "bittensor_drand": ("bittensor-drand",),
    ADAPTER: (adapter.PACKAGE,),  # not from bittensor 10, but declared in the same way
    "certifi": ("certifi", "requests", "httpx", "gradio", "litellm", "selenium", *_REQUESTERS),
    "charset_normalizer": ("charset-normalizer", "requests", *_REQUESTERS),
    "click": ("click", "uvicorn", "flask", "huggingface-hub", "litellm", *_ARRAYS[4:6], *_WEB),
    "colorama": ("colorama",),
    "decorator": ("decorator",),
    "fastapi": ("fastapi", "fastapi-slim", *_WEB),
    "h11": ("h11", "uvicorn", "gradio"),
    "idna": ("idna", "requests", "httpx", "gradio", "litellm", *_REQUESTERS),
    "msgpack": ("msgpack",),
    "msgpack_numpy": ("msgpack-numpy-opentensor", "msgpack-numpy"),
    "multidict": ("multidict", *_AIOHTTP),
    "netaddr": ("netaddr",),
    "numpy": ("numpy", *_ARRAYS),
    "opentelemetry": ("opentelemetry-api", "opentelemetry-sdk", "fastapi", *_WEB),
    "packaging": ("packaging", "pytest", "huggingface-hub", "kaggle", "litellm", *_ARRAYS[3:]),
    "requests": ("requests", *_REQUESTERS),
    "retry": ("retry",),
    "scalecodec": ("cyscale", "scalecodec", "async-substrate-interface", "substrate-interface", "bittensor-cli"),
    "starlette": ("starlette", "fastapi", "fastapi-slim", "sse-starlette", *_WEB),
    "statemachine": ("python-statemachine",),
    "urllib3": ("urllib3", "requests", "selenium", *_REQUESTERS),
    "uvicorn": ("uvicorn", "gradio"),
    "xxhash": ("xxhash", "async-substrate-interface", "substrate-interface", "datasets", "bittensor-cli"),
    "yarl": ("yarl", *_AIOHTTP),
}

# The versions that bittensor 10.5.0 and its packages ask for.
RANGES = {
    # what bittensor 10.5.0 requires itself (its package metadata)
    "aiohttp": ">=3.13.4,<4.0",
    "async-substrate-interface": ">=2.0.4,<3.0.0",
    "asyncstdlib": "~=3.13.0",
    "bittensor-drand": ">=2.0.0,<3.0.0",
    adapter.PACKAGE: f" @ {adapter.PACKAGE_URL}",
    "colorama": "~=0.4.6",
    "cyscale": "==0.5.0",
    "fastapi": ">=0.110.1",
    "msgpack-numpy-opentensor": "~=0.5",
    "netaddr": "==1.3.0",
    "numpy": ">=2.0.1,<3.0.0",
    "python-statemachine": "~=2.1",
    "requests": ">=2.33.0,<3.0",
    "retry": "==0.9.2",
    "pydantic": ">=2.3,<3",
    # what those packages require in turn
    "aiosqlite": ">=0.21.0,<1.0.0",
    "anyio": ">=3.4.0,<5",
    "attrs": ">=17.3.0",
    "certifi": ">=2023.5.7",
    "charset-normalizer": ">=2,<4",
    "click": ">=7.0",
    "decorator": ">=3.4.2",
    "h11": ">=0.8",
    "idna": ">=2.5,<4",
    "msgpack": ">=0.5.2",
    "multidict": ">=4.5,<8.0",
    "opentelemetry-api": ">=1.44.0",
    "starlette": ">=0.37.2",
    "urllib3": ">=1.26,<3",
    "yarl": ">=1.17.0,<2.0",
    # they name no version of these, so an old one
    "packaging": ">=20.0",
    "uvicorn": ">=0.20.0",
    "xxhash": ">=2.0.0",
}


@dataclass(frozen=True)
class Note:
    kind: str
    path: str
    line: int
    message: str


def needed_imports(tree: ast.Module) -> dict[str, int]:
    """Each top-level package the file cannot do without, and the line that imports it first.

    An import that may fail (``try: import x except ImportError``) or that never runs
    (``if TYPE_CHECKING:``) is left out.
    """
    found: dict[str, int] = {}
    pending: list[ast.AST] = [tree]
    while pending:
        node = pending.pop()
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            names = [alias.name for alias in node.names] if isinstance(node, ast.Import) else [node.module or ""]
            for name in names if isinstance(node, ast.Import) or node.level == 0 else ():
                top = name.split(".")[0]
                if top == ADAPTER:
                    continue  # a copy of it, or its package: the scan knows which
                found[top] = min(node.lineno, found.get(top, node.lineno))
        elif isinstance(node, (ast.Try, ast.TryStar)) and any(map(catches_import, node.handlers)):
            pending += [*node.handlers, *node.orelse, *node.finalbody]
        elif isinstance(node, ast.If) and type_checking(node.test):
            pending += node.orelse
        else:
            pending += ast.iter_child_nodes(node)
    return found


def stands_in(node: ast.AST) -> bool:
    """Whether ``node`` puts something else in the place of the bittensor module."""
    if isinstance(node, ast.Assign):  # sys.modules["bittensor"] = fake
        return any(
            isinstance(target, ast.Subscript) and _is_modules(target.value) and _names_bittensor(target.slice)
            for target in node.targets
        )
    if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
        return False
    inside = list(ast.walk(node))  # setitem(sys.modules, "bittensor", fake), patch.dict(sys.modules, {...})
    return (
        node.func.attr in ("setitem", "setdefault", "dict", "update")
        and any(map(_is_modules, inside))
        and any(map(_names_bittensor, inside))
    )


def _is_modules(node: ast.AST) -> bool:
    return (isinstance(node, ast.Constant) and node.value == "sys.modules") or (
        isinstance(node, ast.Attribute) and node.attr == "modules"
    )


def _names_bittensor(node: ast.AST) -> bool:
    return (isinstance(node, ast.Constant) and node.value == "bittensor") or (
        isinstance(node, ast.keyword) and node.arg == "bittensor"
    )


def local_names(repo: Repo) -> set[str]:
    """What an import can find in the repository itself."""
    folders = {part for rel in repo.files for part in rel.parts[:-1]}
    return folders | {rel.stem for rel in repo.files if rel.suffix == ".py"}


def undeclared_packages(repo: Repo, imports: Iterable[tuple[str, dict[str, int]]]) -> list[Note]:
    """Packages the code imports, only bittensor 10 installed, and no dependency file declares.

    ``imports`` holds ``(path, needed_imports(tree))`` for the files to look at. One note
    per package, at its first import in path order. The caller makes sure that the
    repository declares its dependencies at all.
    """
    local = local_names(repo)
    first: dict[str, tuple[str, int]] = {}
    for path, names in sorted(imports, key=lambda item: item[0]):
        for name, line in names.items():
            if name in V10_ONLY_PACKAGES and name not in local:
                first.setdefault(name, (path, line))
    declared = {name: any(find_pins(repo, dist) for dist in V10_ONLY_PACKAGES[name]) for name in first}
    return [
        Note(UNDECLARED, path, line, _undeclared_message(name))
        for name, (path, line) in first.items()
        if not declared[name]
    ]


def old_companions(repo: Repo, modules: Iterable[str]) -> list[Note]:
    """The requirements on a package the adapter needs that leave out every version it was tried with."""
    names = {V10_ONLY_PACKAGES[one][0] if one in V10_ONLY_PACKAGES else one for one in modules}
    return [
        Note(OLD_COMPANION, pin.path, pin.line,
             OLD_COMPANION_MESSAGE.format(name=name, wanted=RANGES[name], spec=pin.spec))
        for name in sorted(names.intersection(RANGES))
        for pin in find_pins(repo, name)
        if name != adapter.PACKAGE and not overlap(pin.spec, RANGES[name])
    ]


def _undeclared_message(name: str) -> str:
    package = V10_ONLY_PACKAGES[name][0]
    if name == ADAPTER:
        return f"No dependency file here declares {package}, which is imported as {name}. Add it: {package}{RANGES[package]}"
    what = package if package == name else f"{package} (imported as {name})"
    return (
        f"Installing bittensor 10 also installed {what}; installing 11.3 does not, and no dependency "
        "file here declares it. Add it to your requirements, unless another package you install brings it."
    )


def ordered(notes: Iterable[Note]) -> tuple[Note, ...]:
    return tuple(sorted(set(notes), key=lambda note: (note.path, note.line, note.kind, note.message)))

