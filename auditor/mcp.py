"""A server for AI coding tools: the Model Context Protocol over standard input and output.

The coding tool starts ``subnet-auditor-mcp`` (or ``python3 -m auditor.mcp``) and sends one JSON-RPC message
per line; each answer is one line too. A client of the protocol's revision 2026-07-28 says with every request
which revision it speaks. Older clients shake hands first, with ``initialize``. Both are served, by the same
process if need be. What the tools do is in ``tools.py``. Python's standard library only.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import BinaryIO

from auditor import __version__, tools
from auditor.invocation import INSTALLED
from auditor.sarif import SOURCE

MODERN = "2026-07-28"
LEGACY = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
COMMAND = f"{INSTALLED}-mcp"

_SEVERAL_AT_ONCE = frozenset(LEGACY[2:])  # 2025-06-18 took lists of messages out again
_VERSION, _CAPABILITIES, _SERVER = (
    f"io.modelcontextprotocol/{key}" for key in ("protocolVersion", "clientCapabilities", "serverInfo")
)
_INFO = {"name": "subnet-launch-readiness-auditor", "title": "Bittensor 11 migration", "version": __version__}
_OFFERED = {"tools": {}}
_CACHED = {"ttlMs": 3_600_000, "cacheScope": "public"}  # the same for everyone, until the tool is updated
_PARSE, _INVALID, _NO_METHOD, _PARAMS, _NO_VERSION = -32700, -32600, -32601, -32602, -32022


class _Refused(Exception):
    def __init__(self, code: int, message: str, data: dict | None = None) -> None:
        super().__init__(message)
        self.code, self.data = code, data


class Server:
    """One client's server. All it remembers is the revision that a handshake settled."""

    def __init__(self) -> None:
        self.settled: str | None = None

    def answer(self, line: bytes) -> bytes | None:
        """The answer to a message, or None where there is none to give."""
        try:
            message = json.loads(line)
        except (ValueError, RecursionError):
            reply: object = _error(None, _PARSE, "This is not JSON")
        else:
            if isinstance(message, list) and message and self.settled in _SEVERAL_AT_ONCE:
                reply = [one for one in map(self._one, message) if one is not None] or None
            else:
                reply = self._one(message)
        return None if reply is None else json.dumps(reply, separators=(",", ":")).encode("ascii")

    def _one(self, message: object) -> dict | None:
        if not isinstance(message, dict):
            return _error(None, _INVALID, "This is not a request")
        method, number = message.get("method"), message.get("id")
        if method is None and ("result" in message or "error" in message):
            return None  # an answer, though this server asks for nothing
        numbered = isinstance(number, (str, int)) and not isinstance(number, bool)
        if (
            message.get("jsonrpc") != "2.0"
            or not isinstance(method, str)
            or not (numbered or "id" not in message)
        ):
            return _error(number if numbered else None, _INVALID, "This is not a request")
        if not numbered:
            return None  # a notification: there is none that changes anything here
        params = message.get("params", {})
        try:
            if not isinstance(params, dict):
                raise _Refused(_PARAMS, "`params` must be an object")
            return {"jsonrpc": "2.0", "id": number, "result": self._result(method, params)}
        except _Refused as why:
            return _error(number, why.code, str(why), why.data)

    def _result(self, method: str, params: dict) -> dict:
        meta = params.get("_meta")
        if isinstance(meta, dict) and meta.get(_VERSION) is not None:
            return _modern(method, params, meta)
        if method == "initialize":
            asked = params.get("protocolVersion")
            self.settled = asked if asked in LEGACY else LEGACY[0]
            hello = {"protocolVersion": self.settled, "capabilities": _OFFERED, "serverInfo": _INFO}
            return {**hello, "instructions": tools.INSTRUCTIONS}
        if method == "ping":
            return {}
        if self.settled is None:
            raise _Refused(_PARAMS, f"`_meta` lacks {_VERSION}, and there was no `initialize`")
        return _tools(method, params)


def _modern(method: str, params: dict, meta: dict) -> dict:
    """The result for a client that says with each request what it speaks."""
    version = meta[_VERSION]
    if not isinstance(version, str):
        raise _Refused(_PARAMS, f"{_VERSION} must be a string")
    if version != MODERN:
        raise _Refused(
            _NO_VERSION, "Unsupported protocol version", {"supported": [MODERN], "requested": version}
        )
    if not isinstance(meta.get(_CAPABILITIES), dict):
        raise _Refused(_PARAMS, f"`_meta` lacks {_CAPABILITIES}")
    if method == "server/discover":
        about = {"supportedVersions": [MODERN], "capabilities": _OFFERED}
        result = {**about, "instructions": tools.INSTRUCTIONS, **_CACHED}
    else:
        result = {**_tools(method, params), **(_CACHED if method == "tools/list" else {})}
    return {"resultType": "complete", **result, "_meta": {_SERVER: _INFO}}


def _tools(method: str, params: dict) -> dict:
    if method == "tools/list":
        if params.get("cursor") is not None:
            raise _Refused(_PARAMS, "There is no such page: the first has every tool")
        return {"tools": [tool.described() for tool in tools.TOOLS.values()]}
    if method != "tools/call":
        raise _Refused(_NO_METHOD, f"Unknown method: {method}")
    name, arguments = params.get("name"), params.get("arguments")
    if not isinstance(name, str) or not isinstance(arguments, (dict, type(None))):
        raise _Refused(_PARAMS, "`name` must be a string and `arguments` an object")
    if name not in tools.TOOLS:
        raise _Refused(_PARAMS, f"Unknown tool: {name}")
    text, failed = tools.TOOLS[name].call(arguments or {})
    return {"content": [{"type": "text", "text": text}], "isError": failed}


def _error(number: str | int | None, code: int, message: str, data: dict | None = None) -> dict:
    told = {"code": code, "message": message, **({} if data is None else {"data": data})}
    return {"jsonrpc": "2.0", **({} if number is None else {"id": number}), "error": told}


def serve(reader: BinaryIO, writer: BinaryIO) -> None:
    """Answer each line until there is no more, or nobody reads the answers."""
    server = Server()
    for line in reader:
        answer = server.answer(line) if line.strip() else None
        if answer is not None:
            try:
                writer.write(answer + b"\n")
                writer.flush()
            except OSError:
                return


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog=COMMAND,
        description="Gives AI coding tools the bittensor 11 migration and the launch audit, over the Model Context "
        "Protocol. The coding tool starts this program itself and talks to it over standard input and output.",
        epilog=f"For Claude Code: claude mcp add bittensor-11 -- uvx --from git+{SOURCE} {COMMAND}",
    )
    parser.add_argument("--version", action="version", version=f"{COMMAND} {__version__}")
    parser.parse_args(argv)
    if sys.stdin.isatty():
        print(f"Waiting for the messages of an AI coding tool; {COMMAND} --help says more.", file=sys.stderr)
    answers = sys.stdout.buffer
    sys.stdout = sys.stderr  # whatever a part of this tool prints is not a message
    try:
        serve(sys.stdin.buffer, answers)
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
