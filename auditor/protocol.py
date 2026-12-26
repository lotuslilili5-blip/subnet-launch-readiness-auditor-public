"""The check for a protocol: where the code defines how miners and validators talk to each other.

Evidence, the clearest first: a Synapse class, messages in a protocol module,
requests signed with the hotkey, commitments on the chain, routes and services,
an API schema. A page that only says the program is up is no protocol, and
neither is a client of somebody else's service.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Iterator
from pathlib import Path

from auditor.documents import mention
from auditor.files import Repo, beside, posix, vendored
from auditor.imports import FUNCTIONS, call_name
from auditor.launchers import role_of_path
from auditor.model import FAIL, PASS, WARN, Check, evidence, make_check, miss
from auditor.signs import mainly_native
from auditor.template import SUMMARY, example_synapse
from auditor.testsuite import is_test_path
from auditor.weights import stub_function

Hit = tuple[int, int, str]  # rank (the lowest is the clearest), line, what was found
_SYNAPSE, _SIGNED, _MESSAGES, _CHAIN, _ROUTE, _IMPORT, _SCHEMA = range(7)
_KINDS = {
    _SYNAPSE: "a Synapse class",
    _MESSAGES: "messages in a protocol module",
    _SIGNED: "requests signed with the hotkey",
    _CHAIN: "commitments on the chain",
    _ROUTE: "a route or service of its own",
    _IMPORT: "Synapse messages in use",
    _SCHEMA: "an API schema file",
}

_ROUTES = {"route", "get", "post", "put", "delete", "patch", "api_route", "endpoint", "websocket"}
_ADDED = {
    *("add_api_route", "add_route", "add_get", "add_post", "add_put", "add_delete", "add_patch"),
    *("add_url_rule", "add_api_websocket_route", "add_websocket_route"),
}
_COMMITMENTS = {
    *("set_commitment", "set_reveal_commitment", "get_commitment", "get_all_commitments"),
    *("get_commitment_metadata", "get_revealed_commitment", "get_revealed_commitment_by_hotkey"),
    "get_all_revealed_commitments",
}
# A file without one of these words holds nothing that _hits looks for.
_WORDS = ("synapse", "btauth", "http_auth", ".sign(", "commitment", "subtensor.commit(")
_WORDS += ("websockets.serve(", "servicer_to_server", "do_post", "do_put")
_CALLS = re.compile(
    r"\b(?:add_\w*(?:route|rule|get|post|put|delete|patch)|web\.(?:get|post|put|delete|patch|route))\("
)
_DECORATORS = re.compile(
    r"(?m)^\s*@(?:[\w.]+\.)?(?:route|get|post|put|delete|patch|api_route|endpoint|websocket)\b"
)
_HEALTH_PATH = re.compile(
    r"(?i)/?(?:api/)?(?:v\d+/)?(?:health\w*|heartbeat|live|livez|liveness|ready|readyz|readiness|ping|pong|metrics|version"
    r"|favicon\S*|robots\S*|docs|redoc|scalar|swagger\S*|openapi\S*|)/?"
)
_HEALTH_NAME = re.compile(r"(?i)health|liveness|readiness|heartbeat|metrics|(?:^|_)(?:ping|pong)$|favicon")
_TALKS = re.compile(
    r"(?m)^\s*(?:import|from)\s+(?:httpx|requests|aiohttp|urllib|websockets?|fastapi|flask|starlette)\b"
)
_SIGNATURE = re.compile(r"(?i)signature|(?:^|[-_])sig$")
_SIGNER = re.compile(r"(?i)hotkey|keypair|wallet|signer")
_CODEC = re.compile(r"(?i)(?:parse|format|serialize|deserialize|encode|decode)(?:_.*)?$|(?:de)?serialize")
_MESSAGE_BASES = {"BaseModel", "TypedDict", "NamedTuple", "Struct", "Message"}
_MENTION = re.compile(
    r"(?i)\b(?:synapses?|axon|dendrite|btauth|openapi|fastapi|flask|grpc|websockets?|rest api|on-chain commitments?)\b"
)


def check_protocol(repo: Repo) -> Check:
    found, left = [], []
    for rel in repo.py_files():
        if is_test_path(rel) or vendored(rel):
            continue
        text = repo.text(rel)
        if text and (_names_one(text) or _protocol_module(rel)):
            nodes = repo.nodes(rel)
            examples = [node for node in nodes if example_synapse(node)] if "dummy_input" in text else []
            left += [(rel, node.lineno) for node in examples]
            within = {line for node in examples for line in range(node.lineno, node.end_lineno + 1)}
            found += [(rel, *hit) for hit in _hits(rel, text, nodes) if hit[1] not in within]
    for rel in repo.files:
        if hit := _schema(repo, rel):
            found.append((rel, *hit))
    if found and not (left and all(beside(rel) for rel, *_hit in found)):
        rel, kind, line, message = min(found, key=_order)
        summary = f"Protocol found: {_KINDS[kind]}."
        return make_check(
            "protocol", "Protocol", "structure", PASS, summary, [evidence(posix(rel), line, message)]
        )
    if left:
        rel, line = left[0]
        summary = (
            f"{SUMMARY} protocol was found: a number that the miner doubles. "
            "Replace it with the subnet's own before a launch."
        )
        shown = [evidence(posix(rel), line, "the template's example protocol")]
        return make_check("protocol", "Protocol", "structure", FAIL, summary, shown, hard_fail=True)
    if native := mainly_native(repo):
        summary = (
            f"No protocol found in the Python code. The repository has {native.count} {native.language} source "
            "files, which are not analysed; verify manually."
        )
        return make_check("protocol", "Protocol", "structure", WARN, summary, [native.evidence])
    if said := mention(repo, _MENTION):
        summary = (
            "A protocol is mentioned in the documentation, but none was found in the code or a schema file."
        )
        return make_check("protocol", "Protocol", "structure", WARN, summary, [said])
    return miss(
        "protocol",
        "Protocol",
        "structure",
        "No Synapse class, protocol module with messages, request signed with the hotkey, commitment on the chain, "
        "route, service or API schema found.",
    )


def _order(item: tuple[Path, int, int, str]) -> tuple[bool, int, bool, int, str, int]:
    """The clearest evidence first; of the same kind, a file named after the protocol or a role."""
    rel, kind, line, _message = item
    named = _protocol_module(rel) or role_of_path(rel) is not None
    return beside(rel), kind, not named, len(rel.parts), posix(rel), line


def _protocol_module(rel: Path) -> bool:
    stem = rel.stem.lower()
    return (
        stem == "protocol"
        or stem.startswith("protocol_")
        or stem.endswith("_protocol")
        or rel.parent.name.lower() == "protocol"
    )


def _names_one(text: str) -> bool:
    lowered = text.lower()
    return (
        any(word in lowered for word in _WORDS)
        or (("add_" in lowered or "web." in lowered) and bool(_CALLS.search(lowered)))
        or ("@" in lowered and bool(_DECORATORS.search(lowered)))
    )


def _hits(rel: Path, text: str, nodes: tuple[ast.AST, ...]) -> Iterator[Hit]:
    messages = _protocol_module(rel)
    btauth = "btauth" in text.lower()
    for node in nodes:
        if isinstance(node, ast.ClassDef):
            yield from _class(node, messages)
        elif isinstance(node, FUNCTIONS):
            yield from _function(node, messages)
        elif isinstance(node, ast.Call):
            yield from _call(node)
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name == "Synapse":
                    yield _IMPORT, node.lineno, "imports Synapse"
        elif isinstance(node, ast.Attribute) and node.attr == "Commitments":
            yield _CHAIN, node.lineno, "commitment on the chain (Commitments pallet)"
        elif isinstance(node, ast.Constant) and node.value == "Commitments":
            yield _CHAIN, node.lineno, "commitment on the chain (Commitments pallet)"
        if btauth and (line := _btauth(node)) is not None:
            yield _SIGNED, line, "btauth/1 signed request"
    if ".sign(" in text or "http_auth" in text:
        yield from _signed(text, nodes)


def _class(node: ast.ClassDef, messages: bool) -> Iterator[Hit]:
    bases = [call_name(base) for base in node.bases]
    if any(base.endswith("Synapse") for base in bases):
        yield _SYNAPSE, node.lineno, f"class {node.name} subclasses Synapse"
    elif messages and any(call_name(decorator) == "dataclass" for decorator in node.decorator_list):
        yield _MESSAGES, node.lineno, f"wire-format @dataclass class {node.name}"
    elif messages and _MESSAGE_BASES & set(bases):
        yield _MESSAGES, node.lineno, f"wire-format class {node.name}"
    elif any(base.endswith("HTTPRequestHandler") for base in bases) and not _HEALTH_NAME.search(node.name):
        if any(isinstance(item, FUNCTIONS) and item.name in {"do_POST", "do_PUT"} for item in node.body):
            yield _ROUTE, node.lineno, f"HTTP server class {node.name}"


def _function(node: ast.FunctionDef | ast.AsyncFunctionDef, messages: bool) -> Iterator[Hit]:
    if messages and _CODEC.match(node.name) and not stub_function(node):
        yield _MESSAGES, node.lineno, f"wire-format function {node.name}"
    for decorator in node.decorator_list:
        call = decorator if isinstance(decorator, ast.Call) else None
        name = call_name(decorator)
        if name in _ROUTES and not _is_health(name, call, node.name):
            what = "WebSocket route" if name == "websocket" else f"HTTP route {name}"
            yield _ROUTE, node.lineno, what


def _is_health(name: str, call: ast.Call | None, handler: str) -> bool:
    """A page that says the program is up, its metrics, or the front page."""
    values = [*call.args[:1], *(k.value for k in call.keywords if k.arg in {"path", "rule"})] if call else []
    path = next((v.value for v in values if isinstance(v, ast.Constant) and isinstance(v.value, str)), None)
    if path is not None and name in {
        "get",
        "route",
        "api_route",
        "add_get",
        "add_api_route",
        "add_route",
        "add_url_rule",
    }:
        return bool(_HEALTH_PATH.fullmatch(path)) and (
            path.strip("/") != "" or name in {"get", "add_get", "route"}
        )
    return bool(_HEALTH_NAME.search(handler)) or any(
        _HEALTH_NAME.search(call_name(value)) for value in values
    )


def _call(node: ast.Call) -> Iterator[Hit]:
    name = call_name(node.func)
    owner = node.func.value if isinstance(node.func, ast.Attribute) else None
    if name in _COMMITMENTS and owner is not None:
        yield _CHAIN, node.lineno, f"commitment on the chain ({name} call)"
    elif owner is not None and (
        (name == "commit" and "subtensor" in ast.unparse(owner).lower() and (node.args or node.keywords))
        or (name == "commitments" and call_name(owner) == "subnets")
        or (name in {"commitment", "revealed_commitment"} and call_name(owner) == "identity")
    ):
        yield _CHAIN, node.lineno, f"commitment on the chain ({name} call)"
    elif name in _ADDED or (
        name in _ROUTES and owner is not None and call_name(owner) == "web" and len(node.args) > 1
    ):
        handlers = [
            *node.args[1:],
            *(k.value for k in node.keywords if k.arg in {"endpoint", "handler", "view_func"}),
        ]
        if not any(_is_health(name, node, call_name(handler)) for handler in handlers or [node.func]):
            yield _ROUTE, node.lineno, f"HTTP route ({name} call)"
    elif name == "serve" and owner is not None and call_name(owner) == "websockets":
        yield _ROUTE, node.lineno, "WebSocket server"
    elif name.startswith("add_") and name.endswith("Servicer_to_server"):
        yield _ROUTE, node.lineno, "gRPC service"


def _btauth(node: ast.AST) -> int | None:
    """The line where the node names btauth."""
    names: list[str] = []
    if isinstance(node, (ast.ClassDef, *FUNCTIONS)):
        names = [node.name]
    elif isinstance(node, (ast.Import, ast.ImportFrom)):
        names = [*(alias.name for alias in node.names), getattr(node, "module", None) or ""]
    elif isinstance(node, ast.Name):
        names = [node.id]
    elif isinstance(node, ast.Attribute):
        names = [node.attr]
    return node.lineno if any("btauth" in name.lower() for name in names) else None


# --- requests signed with the hotkey ----------------------------------------------------------------


def _signed(text: str, nodes: tuple[ast.AST, ...]) -> Iterator[Hit]:
    """``bittensor.http_auth`` (btauth/1), and clients and servers that sign with the hotkey themselves.

    A signature counts where the same dict names it and the hotkey, or where the
    file also names both in its requests. Names or a signing call alone do not.
    """
    modules = {"http_auth"}
    for node in nodes:
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "bittensor.http_auth":
                    modules.add(alias.asname or "http_auth")
                    yield _SIGNED, node.lineno, "btauth/1 signed request (imports bittensor.http_auth)"
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if (node.module or "").split(".")[0] == "bittensor" and alias.name == "http_auth":
                    modules.add(alias.asname or alias.name)
                    yield _SIGNED, node.lineno, "btauth/1 signed request (imports bittensor.http_auth)"
                elif node.module == "bittensor.http_auth" and alias.name in {"sign", "verify"}:
                    yield _SIGNED, node.lineno, f"btauth/1 signed request (imports http_auth.{alias.name})"
    signing: list[ast.Call] = []
    for node in nodes:
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if node.func.attr in {"sign", "verify"} and call_name(node.func.value) in modules:
                yield _SIGNED, node.lineno, f"btauth/1 signed request (http_auth.{node.func.attr})"
            elif node.func.attr == "sign":
                signing.append(node)
    headers = False
    for function in nodes:
        if not isinstance(function, FUNCTIONS) or stub_function(function):
            continue
        end = function.end_lineno or function.lineno
        if any(function.lineno <= call.lineno <= end for call in signing):
            for node in ast.walk(function):
                if isinstance(node, ast.Dict) and _names_both(node):
                    headers = True
                    yield _SIGNED, node.lineno, f"hotkey-signed request headers in {function.name}"
                    break
    if not headers and _TALKS.search(text):
        own = [call for call in signing if _SIGNER.search(call_name(call.func.value))]
        if own and _names_signature(nodes) and re.search(r"(?i)hotkey|ss58", text):
            yield _SIGNED, own[0].lineno, "request signed with the hotkey"


def _names_both(node: ast.Dict) -> bool:
    keys = [key.value for key in node.keys if isinstance(key, ast.Constant) and isinstance(key.value, str)]
    return any(_SIGNATURE.search(key) for key in keys) and any(
        re.search(r"(?i)hotkey|signed[-_]by", key) for key in keys
    )


def _names_signature(nodes: tuple[ast.AST, ...]) -> bool:
    """Whether a field, a header or an argument is called a signature."""
    for node in nodes:
        if isinstance(node, ast.Dict):
            named = [key.value for key in node.keys if isinstance(key, ast.Constant)]
        elif isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant):
            named = [node.slice.value]
        elif isinstance(node, ast.keyword):
            named = [node.arg]
        else:
            continue
        if any(isinstance(name, str) and _SIGNATURE.search(name) for name in named):
            return True
    return False


# --- files that describe an interface ---------------------------------------------------------------


def _schema(repo: Repo, rel: Path) -> Hit | None:
    suffix, name = rel.suffix.lower(), rel.name.lower()
    if suffix not in {".yaml", ".yml", ".json", ".proto"} or is_test_path(rel) or vendored(rel):
        return None
    text = None
    if suffix == ".proto":
        text = repo.text(rel) or ""
        match = re.search(r"(?m)^\s*service\s+(\w+)\s*\{", text)
        return (_ROUTE, text.count("\n", 0, match.start(1)) + 1, "gRPC service") if match else None
    if any(word in name for word in ("openapi", "swagger", "schema", "btauth")):
        text = repo.text(rel) or ""
        if re.search(r"(?i)openapi|swagger|btauth|\"paths\"|^paths:", text):
            return _SCHEMA, 1, "API schema file"
    return None
