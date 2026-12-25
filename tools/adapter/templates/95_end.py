

# ---- Names

#:paths
# These are in `bittensor_v10_net.py`.
#:net-paths
_IN_NET = frozenset(" ".join(_NET_NAMES.values()).split())
V10_PATHS = {name: module for module, names in (_NAMES | _NET_NAMES).items() for name in names.split()}
# bittensor 9 had these too, "for backwards compatibility with previous bittensor versions".
_OLD_NAMES = {
    "async_subtensor": "AsyncSubtensor",
    "axon": "Axon",
    "config": "Config",
    "dendrite": "Dendrite",
    "keyfile": "Keyfile",
    "metagraph": "Metagraph",
    "subtensor": "Subtensor",
    "synapse": "Synapse",
    "wallet": "Wallet",
}


def _module_parents(path: str) -> list[str]:
    parts = path.split(".")
    return [".".join(parts[:size]) for size in range(2, len(parts) + 1)] if parts[0] == "bittensor" else []


_MODULES: dict[str, str] = {}  # the last part of a v10 module path -> the path, outer modules first
for _path in sorted({p for m in _NAMES | _NET_NAMES for p in _module_parents(m)}, key=lambda p: p.count(".")):
    _MODULES.setdefault(_path.rpartition(".")[2], _path)


def _net() -> ModuleType:
    for home in _FIRST._HOMES:
        name = f"{home}.bittensor_v10_net" if home else "bittensor_v10_net"
        if importlib.util.find_spec(name):
            try:
                return _load(name)
            except ModuleNotFoundError as error:
                raise ImportError(
                    f"{error}. Axon, Dendrite and Synapse need packages that bittensor 11 does not bring: "
                    "pip install 'aiohttp>=3.13.4,<4.0' 'fastapi>=0.110.1' uvicorn"
                ) from error
    raise ImportError(
        "Axon, Dendrite and Synapse are in bittensor_v10_net.py, which is not next to bittensor_v10.py. "
        "`python3 -m auditor migrate apply --adapter` puts it there."
    )


def _find(name: str, inside: str = "bittensor") -> Any:
    """A v10 name or module that is not a plain global of this file."""
    if _ON_V10:
        sdk = sys.modules.get("bittensor", _sdk)  # each time, as a test may replace it or a name in it
        for here in (name, _OLD_NAMES.get(name, name)) if _stand_in() is None else (name,):
            if hasattr(sdk, here):
                return getattr(sdk, here)
        name = _OLD_NAMES.get(name, name)
        try:
            if name in V10_PATHS:
                return getattr(importlib.import_module(V10_PATHS[name]), name)
            return importlib.import_module(_MODULES[name])
        except ModuleNotFoundError as error:
            if str(error.name).startswith("bittensor"):  # a stand-in without it
                raise KeyError(name) from None
            raise
    if inside == "bittensor":
        name = _OLD_NAMES.get(name, name)
    # `core.tensor` is the module, although it holds a `tensor` too.
    if f"{inside}.{name}" in _MODULES.values():
        return _Module(f"{inside}.{name}")
    if name in _IN_NET:
        return getattr(_net(), name)
    if name in V10_PATHS and name in globals():
        return globals()[name]
    return _Module(_MODULES[name])


class _Module(ModuleType):
    """A module of v10, such as `utils.weight_utils`, over the names of this file."""

    def __getattr__(self, name: str) -> Any:
        try:
            return _find(name, self.__name__)
        except KeyError:
            raise AttributeError(_missing(name, self.__name__)) from None


def _missing(name: str, where: str) -> str:
    return (
        f"{where} has no {name!r} here: bittensor_v10 does not carry it over. "
        "`python3 -m auditor migrate scan` names what bittensor 11 offers instead."
    )


def __getattr__(name: str) -> Any:
    if name.startswith("__"):
        raise AttributeError(name)
    try:
        found = _find(name)
        if name in _IN_NET and not _ON_V10:
            globals()[name] = found
        return found
    except KeyError:
        if hasattr(_sdk, name):
            return getattr(_sdk, name)
        raise AttributeError(_missing(name, "bittensor")) from None


def _stand_in() -> Any:
    """What a test has put in the place of the installed `bittensor`, or None."""
    now = sys.modules.get("bittensor")
    if now is None or now is _sdk:
        return None
    file = getattr(_sdk, "__file__", None)  # the SDK itself, imported once more, has the same one
    return None if file is not None and getattr(now, "__file__", None) == file else now


class _Adapter(ModuleType):
    """This module on bittensor 11: while a stand-in is there, its names count, as they do for `import bittensor`."""

    def __getattribute__(self, name: str) -> Any:
        if name.startswith("_") and name != "__version__":
            return super().__getattribute__(name)
        there = _stand_in()
        if there is None:
            return super().__getattribute__(name)
        if hasattr(there, name):
            return getattr(there, name)
        path = V10_PATHS.get(name, "bittensor")
        if path in sys.modules and hasattr(sys.modules[path], name):
            return getattr(sys.modules[path], name)
        if name != "__version__" and path.partition(".")[0] == "bittensor":
            raise AttributeError(f"the stand-in for bittensor has no {name!r}")
        return super().__getattribute__(name)  # bittensor_wallet and the like were packages of their own

    def __setattr__(self, name: str, value: Any) -> None:
        there = None if name.startswith("_") else _stand_in()
        super().__setattr__(name, value) if there is None else setattr(there, name, value)

    def __delattr__(self, name: str) -> None:
        there = None if name.startswith("_") else _stand_in()
        super().__delattr__(name) if there is None else delattr(there, name)


if _ON_V10:
    # bittensor 10 is installed: every name is the SDK's own.
    for _name in V10_PATHS:
        if not _name.startswith("__"):
            globals().pop(_name, None)
elif not _IS_FIRST:
    globals().update({name: value for name, value in vars(_FIRST).items() if not name.startswith("__")})
else:
    _FIRST.__class__ = _Adapter
sys.modules[__name__] = _FIRST
