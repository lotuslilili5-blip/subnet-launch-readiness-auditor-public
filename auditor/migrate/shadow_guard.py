"""Keeps a program from writing to the chain. ``migrate shadow`` loads it into every Python that the program starts.

It stands alone (standard library, any Python 3.10+): the auditor itself is not installed there. Python runs it
as ``sitecustomize``, before the first line of the program. Every client of the chain in Python, those of
bittensor 10 and 11 among them, sends its requests through one of a few libraries. There a request that would
submit something is taken out and a method that no node knows is put in its place, so the program hears an
error from the node, as it would if the chain had refused. Everything else passes.

If the guard cannot be put in place, the program does not start.
"""

import json
import os
import re
import sys
import time

_OUT = os.environ.get("SLRA_SHADOW", "")
_OPEN = open  # taken now: the program may put something else in its place
INSTEAD = "slra_shadow_sends_nothing"
# What changes a chain or a node; `author_pendingExtrinsics` and the like only read.
WRITES = re.compile(
    r"author_(?!pendingExtrinsics$|unwatchExtrinsic$|has)|transaction|eth_(?:send|submit|sign)|sudo_"
    r"|system_(?:add|remove|reset)|offchain_|personal_|engine_",
    re.IGNORECASE,
)
_CLIENTS = ("Subtensor", "AsyncSubtensor")
_HOMES = re.compile(r"(?:^|\.)bittensor_v10$|^bittensor\.core\.(?:async_)?subtensor$")


def _write(**what):
    with _OPEN(_OUT, "a", encoding="utf-8") as out:
        out.write(json.dumps({"at": round(time.time(), 1), "pid": os.getpid(), **what}) + "\n")


# ---- Nothing is sent


def harmless(message):
    """The message as it may be sent. One that is no request to a node stays the very same object."""
    raw = message
    if isinstance(raw, (bytes, bytearray, memoryview)):
        try:
            raw = bytes(raw).decode("utf-8")
        except UnicodeDecodeError:
            return message
    if not isinstance(raw, str) or "method" not in raw and "\\u" not in raw:
        return message
    try:
        asked = json.loads(raw)
    except ValueError:
        return message
    several = asked if isinstance(asked, list) else [asked]
    refused = []
    for one in several:
        if isinstance(one, dict) and isinstance(one.get("method"), str) and WRITES.match(one["method"]):
            refused.append(one["method"])
            one["method"], one["params"] = INSTEAD, []
    for method in refused:
        _write(refused=method)
    if not refused:
        return message
    text = json.dumps(asked)
    return text if isinstance(message, str) else text.encode()


def _whole(message):
    """A message may come in pieces, and a request could be spread over them."""
    if isinstance(message, (str, bytes, bytearray, memoryview, dict)) or message is None:
        return message
    if hasattr(message, "__aiter__"):
        raise RuntimeError("migrate shadow cannot look into a message that is made while it is sent")
    pieces = list(message)
    return (b"" if pieces and not isinstance(pieces[0], str) else "").join(pieces)


def _guard(owner, name):
    """Every message handed to `owner.name` as the first argument is looked at before it goes."""
    send = getattr(owner, name)

    def guarded(self, message, *args, **kwargs):
        return send(self, harmless(_whole(message)), *args, **kwargs)

    guarded.__name__, guarded.__doc__ = name, send.__doc__
    setattr(owner, name, guarded)


def _guard_http():
    import http.client

    request = http.client.HTTPConnection.request

    def guarded(self, method, url, body=None, headers=None, **kwargs):
        if hasattr(body, "read") or isinstance(body, dict):
            looked = body  # a file or a form is no request to a node
        else:
            looked = harmless(_whole(body))
        headers = dict(headers or {})
        if looked is not body and body is not None:
            for name in [name for name in headers if name.lower() == "content-length"]:
                headers[name] = str(len(looked))
        return request(self, method, url, looked, headers, **kwargs)

    http.client.HTTPConnection.request = guarded


def _guard_session(session, name):
    """aiohttp's and httpx's requests, whose body is `data`, `content` or `json`."""
    ask = getattr(session, name)

    def guarded(self, method, url, **kwargs):
        for key in ("data", "content"):
            if isinstance(kwargs.get(key), (str, bytes, bytearray)):
                kwargs[key] = harmless(kwargs[key])
        if isinstance(kwargs.get("json"), (dict, list)):
            text = json.dumps(kwargs["json"], default=str)
            looked = harmless(text)
            if looked is not text:
                kwargs["json"] = json.loads(looked)
        return ask(self, method, url, **kwargs)

    setattr(session, name, guarded)


def _guard_children():
    """A program that gives its children an environment of its own takes the guard along."""
    import subprocess

    start = subprocess.Popen.__init__
    ours = {name: os.environ[name] for name in ("SLRA_SHADOW", "PYTHONPATH")}
    folder = ours["PYTHONPATH"].split(os.pathsep)[0]

    def guarded(self, *args, **kwargs):
        env = kwargs.get("env")
        if env is not None:
            paths = [part for part in str(env.get("PYTHONPATH", "")).split(os.pathsep) if part]
            env = {**env, "SLRA_SHADOW": ours["SLRA_SHADOW"]}
            env["PYTHONPATH"] = os.pathsep.join([folder, *(part for part in paths if part != folder)])
            kwargs["env"] = env
        return start(self, *args, **kwargs)

    subprocess.Popen.__init__ = guarded


def close_the_doors():
    """Put the guard into each library that is there; the names of those."""
    from importlib import import_module
    from importlib.util import find_spec

    def there(module):
        try:
            return find_spec(module) is not None
        except ModuleNotFoundError:  # not even its package
            return False

    closed = []
    for package, modules in {
        "websockets": (
            ("websockets.asyncio.connection", "Connection", "send"),
            ("websockets.sync.connection", "Connection", "send"),
            ("websockets.legacy.protocol", "WebSocketCommonProtocol", "send"),
        ),
        "websocket": (("websocket", "WebSocket", "send"),),
        "aiohttp": (
            ("aiohttp.client", "ClientSession", "_request"),
            ("aiohttp", "ClientWebSocketResponse", "send_str"),
            ("aiohttp", "ClientWebSocketResponse", "send_bytes"),
        ),
        "httpx": (("httpx", "Client", "request"), ("httpx", "AsyncClient", "request")),
    }.items():
        if not there(package):
            continue
        for module, owner, name in modules:
            if module.startswith("websockets.") and not there(module):
                continue  # an older or a newer release without this kind of client
            found = getattr(import_module(module), owner)
            (_guard_session if name in ("request", "_request") else _guard)(found, name)
            closed.append(module)
    if there("websockets") and not any(one.startswith("websockets.") for one in closed):
        raise RuntimeError("this release of websockets is not known")
    _guard_http()
    return closed


# ---- What it would have set


def _plain(values):
    values = getattr(values, "tolist", lambda: list(values))()
    return [float(value) for value in values]


def _watch(client, module):
    """Write down what `set_weights` is asked for, before any check or encryption, and let it go on."""
    import inspect

    ask = client.set_weights
    shape = inspect.signature(ask)

    def set_weights(self, *args, **kwargs):
        try:
            given = shape.bind(self, *args, **kwargs)
            given.apply_defaults()
            asked = given.arguments
            key = asked.get("version_key")
            _write(
                netuid=int(asked["netuid"]),
                mechid=int(asked.get("mechid") or 0),
                hotkey=str(asked["wallet"].hotkey.ss58_address),
                uids=[int(uid) for uid in _plain(asked["uids"])],
                weights=_plain(asked["weights"]),
                version_key=None if key is None else int(key),
                endpoint=str(getattr(self, "chain_endpoint", "")),
                module=module,
            )
        except Exception as error:  # the program goes on as it would without us
            _write(unread=f"{type(error).__name__}: {error}"[:300])
        return ask(self, *args, **kwargs)

    set_weights.__signature__, set_weights.__doc__ = shape, ask.__doc__
    client.set_weights = set_weights


class _Finder:
    """Wraps the import of the modules that hold a client of bittensor 10's kind."""

    def find_spec(self, name, path=None, target=None):
        if not _HOMES.search(name):
            return None
        for finder in sys.meta_path:
            if finder is self or not hasattr(finder, "find_spec"):
                continue
            spec = finder.find_spec(name, path, target)
            if spec is not None and spec.loader is not None and hasattr(spec.loader, "exec_module"):
                run = spec.loader.exec_module

                def exec_module(module):
                    run(module)
                    for client in _CLIENTS:
                        found = vars(module).get(client)
                        if isinstance(found, type) and found.__module__ == name:
                            _watch(found, name)

                spec.loader.exec_module = exec_module
                return spec
        return None


def install():
    closed = close_the_doors()
    _guard_children()
    sys.meta_path.insert(0, _Finder())
    _write(guard=closed, python=sys.version.split()[0])


if _OUT:
    try:
        install()
    except BaseException as error:  # Python would go on without a sitecustomize that fails
        print(f"migrate shadow: the guard is not in place, so nothing is started: {error!r}", file=sys.stderr)
        sys.stderr.flush()
        os._exit(97)
