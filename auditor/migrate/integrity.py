"""Check that scaffold routes verify first and scaffold clients sign what they send.

``migrate apply --scaffold`` writes files marked ``# slra-scaffold/2 <kind> from
<path>``. A route in a server file is safe only while nothing touches the request
before ``bittensor.http_auth.verify`` has accepted its raw body, and a client
only works with such a route while it signs exactly the bytes it sends, bound to
the receiving hotkey. An edit by hand or by an AI tool can quietly break either.

A server file is pinned to what the generator writes: ``create_router`` and
``create_app`` must be the generated code (compared as syntax trees, so comments,
docstrings and line breaks may change), with only the route names and request
models read from the file. Its top level may hold imports, the ``Handlers``
stubs and functions without decorators, and the names the routes use must be
their imports or definitions. ``check_caller``'s body is the part meant to be
edited; ``publish_endpoint``'s and any helper's bodies are free too.

Every scaffold file, models included, may not reach around that: no star
imports, no ``setattr``, ``globals()``, ``exec``, ``__dict__`` and the like, no
assignment to another module's or object's attributes. A client is checked by
rule: it posts the bytes ``bittensor.http_auth.sign`` signed, bound to the
receiver.

A file is checked by what it holds, whatever kind its marker claims, and a file
named like a scaffold server or client (``*_v11_server.py``,
``*_v11_client.py``) is checked even without its marker. Files are read as
Python reads them (a BOM is allowed, a coding declaration must be UTF-8).
Static: nothing is imported or run. This is a tripwire for edits that hollow the
generated code, not a sandbox: code outside the scaffold files, or code written
to hide from a reader, is beyond it.
"""

from __future__ import annotations

import ast
import copy
import keyword
import re
from collections import Counter
from dataclasses import dataclass

from auditor.secrets import safe_snippet

MARKER_RE = re.compile(r"^# slra-scaffold/([12]) (models|server|client) from ")
NAMED_KINDS = (("_v11_server.py", "server"), ("_v11_client.py", "client"))
VERIFY = "bittensor.http_auth.verify"
SIGN = "bittensor.http_auth.sign"
REQUEST_TYPES = frozenset({"fastapi.Request", "fastapi.requests.Request", "starlette.requests.Request"})
ROUTE_DECORATORS = frozenset(
    {"get", "post", "put", "patch", "delete", "head", "options", "trace", "api_route", "route", "websocket"}
)
ROUTE_REGISTRARS = frozenset({"add_api_route", "add_route", "add_websocket_route", "add_api_websocket_route"})
MIDDLEWARE = frozenset({"add_middleware", "middleware"})
SENDS = frozenset({"post", "put", "patch", "request", "stream"})
_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)

# names a route body or create_router reads after the routes are defined: a
# route function with one of these names would shadow it
ROUTER_NAMES = frozenset({
    "bittensor", "pydantic", "check_caller", "create_router", "create_app", "publish_endpoint",
    "handlers", "store", "router", "nonce_store", "get_metagraph", "hotkey_ss58", "require_validator_permit",
    "schemes", "sender_crypto_types",
})
# what the names the generated routes and create_app use must be
PINNED_IMPORTS = {
    "bittensor": frozenset({"bittensor"}),
    "pydantic": frozenset({"pydantic"}),
    "APIRouter": frozenset({"fastapi.APIRouter", "fastapi.routing.APIRouter"}),
    "FastAPI": frozenset({"fastapi.FastAPI", "fastapi.applications.FastAPI"}),
    "Request": REQUEST_TYPES,
    "Response": frozenset({"fastapi.Response", "fastapi.responses.Response", "starlette.responses.Response"}),
    "JSONResponse": frozenset({"fastapi.responses.JSONResponse", "starlette.responses.JSONResponse"}),
}
PINNED_DEFS = ("check_caller", "create_router", "create_app")
PINNED_BUILTINS = ("str",)

_COOKIE_RE = re.compile(rb"^[ \t\f]*#.*?coding[:=][ \t]*([-\w.]+)")
BANNED_MODULES = frozenset({"importlib", "ctypes", "builtins", "gc"})
BANNED_NAMES = frozenset({
    "setattr", "delattr", "globals", "vars", "locals", "exec", "eval", "compile", "__import__", "breakpoint",
})
BANNED_ATTRIBUTES = frozenset({
    "__dict__", "__globals__", "__builtins__", "__setattr__", "__delattr__", "__getattribute__", "__code__",
    "__closure__", "__subclasses__", "__import__", "__loader__", "__spec__", "f_globals", "f_locals",
    "f_builtins", "f_back", "_getframe",
})
_ROUTE_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")

# --------------------------------------------------------------------------
# the generated server, shared with the generator (scaffold.server_module)
# --------------------------------------------------------------------------

ROUTER_SIGNATURE = (
    "def create_router(\n"
    "    *,\n"
    "    hotkey_ss58: str,\n"
    "    get_metagraph: Callable[[], Optional[bittensor.Metagraph]],\n"
    "    handlers: Handlers,\n"
    "    nonce_store: Optional[bittensor.http_auth.NonceStore] = None,\n"
    "    require_validator_permit: bool = True,\n"
    "    sender_crypto_types: Optional[Mapping[str, int]] = None,\n"
    ") -> APIRouter:\n"
)
ROUTER_SETUP = (
    "    store = nonce_store if nonce_store is not None else bittensor.http_auth.InMemoryNonceStore()\n"
    "    schemes = sender_crypto_types if sender_crypto_types is not None else {}\n"
    "    router = APIRouter()\n"
)
ROUTER_RETURN = "    return router\n"
CREATE_APP = (
    "def create_app(**kwargs) -> FastAPI:\n"
    '    """A FastAPI app serving ``create_router(**kwargs)``."""\n'
    "    app = FastAPI()\n"
    "    app.include_router(create_router(**kwargs))\n"
    "    return app\n"
)


def route_function(route: str) -> str:
    """The function name of route ``/<route>`` (``<route>_route`` where ``<route>`` would shadow a name)."""
    return f"{route}_route" if route in ROUTER_NAMES else route


def route_source(route: str, model: str) -> str:
    """Route ``/<route>``, parsing ``<model>``, as create_router holds it (indented one level)."""
    return (
        f'    @router.post("/{route}")\n'
        f"    async def {route_function(route)}(request: Request) -> Response:\n"
        "        raw = await request.body()\n"
        "        headers = {name.lower(): value for name, value in request.headers.items()}\n"
        "        try:\n"
        "            caller = bittensor.http_auth.verify(\n"
        "                headers,\n"
        "                raw,\n"
        '                method="POST",\n'
        f'                path="/{route}",\n'
        "                self_hotkey_ss58=hotkey_ss58,\n"
        "                expected_crypto_type=schemes.get(\n"
        '                    headers.get("x-bittensor-hotkey", ""), bittensor.CRYPTO_SR25519\n'
        "                ),\n"
        "                nonce_store=store,\n"
        "            )\n"
        "        except bittensor.http_auth.AuthError as error:\n"
        '            return JSONResponse({"error": str(error)}, status_code=401)\n'
        "        refusal = check_caller(get_metagraph(), caller.hotkey_ss58, "
        "require_validator_permit=require_validator_permit)\n"
        "        if refusal is not None:\n"
        '            return JSONResponse({"error": refusal}, status_code=403)\n'
        "        try:\n"
        f"            payload = {model}.model_validate_json(raw)\n"
        "        except pydantic.ValidationError as error:\n"
        '            return JSONResponse({"error": str(error)}, status_code=422)\n'
        f"        result = await handlers.{route}(payload, caller)\n"
        '        return Response(result.model_dump_json(), media_type="application/json")\n'
    )


@dataclass(frozen=True)
class IntegrityProblem:
    path: str
    line: int
    message: str


def scaffold_kind(text: str) -> str | None:
    """``models``, ``server`` or ``client`` from a marker among the first three lines."""
    for line in text.lstrip("\ufeff").splitlines()[:3]:
        match = MARKER_RE.match(line)
        if match:
            return match.group(2)
    return None


def _made_for_11_1(text: str) -> bool:
    """A server marked ``slra-scaffold/1``: its routes name no signature scheme."""
    matches = (MARKER_RE.match(line) for line in text.lstrip("\ufeff").splitlines()[:3])
    return any(match and match.groups() == ("1", "server") for match in matches)


def named_kind(path: str) -> str | None:
    """``server`` or ``client`` for a file named like one ``apply --scaffold`` generates."""
    return next((kind for suffix, kind in NAMED_KINDS if path.endswith(suffix)), None)


def check_scaffold(path: str, data: bytes | str, *, kind: str | None = None) -> list[IntegrityProblem]:
    """The integrity problems of one scaffold file: marked, named like a server or client, or of ``kind``.

    ``data`` is the file's bytes (text is encoded as UTF-8). Routes are held to
    the server rules and sends to the client rules whatever the marker says; a
    file whose marker, name or ``kind`` says server must be the whole generated
    server, and one that says client must send something.
    """
    if isinstance(data, str):
        data = data.encode("utf-8")
    head = data[:4096].decode("utf-8", errors="replace")
    kind = kind or scaffold_kind(head) or named_kind(path)
    if kind is None:
        return []
    if _made_for_11_1(head):
        return [IntegrityProblem(path, 1, (
            "was generated for bittensor 11.1: bittensor 11.3 refuses every request its routes check, because they "
            "do not say which signature scheme the server trusts. Keep your own changes (check_caller, handlers), "
            "delete the file and generate it again with `migrate apply --scaffold`"))]
    cookie = _coding(data)
    if cookie is not None:
        line, name = cookie
        return [IntegrityProblem(path, line, f"declares coding {safe_snippet(name)}: a scaffold file must be "
                                             "UTF-8, or Python runs other code than this check reads")]
    try:
        tree = ast.parse(data)
    except (SyntaxError, ValueError) as error:
        if kind not in ("server", "client"):
            return []  # Python cannot run it either; verify's compile check reports it
        line = getattr(error, "lineno", None) or 0
        message = safe_snippet(str(getattr(error, "msg", error)))
        return [IntegrityProblem(path, line, f"does not parse: {message}")]
    names = _Names(tree)
    found = _file_rules(tree, names)
    if kind == "server" or _has_route(tree):
        found += _check_server(tree, names)
    if kind == "client" or _has_send(tree):
        found += _check_client(tree, names, require_send=kind == "client")
    problems = {IntegrityProblem(path, line, message) for line, message in found}
    return sorted(problems, key=lambda p: (p.line, p.message))


def server_routes(data: bytes | str) -> set[str] | None:
    """The route paths (``dummy`` for ``/dummy``) create_router registers, or None if it cannot be read."""
    try:
        tree = ast.parse(data.encode("utf-8") if isinstance(data, str) else data)
    except (SyntaxError, ValueError):
        return None
    router = next((stmt for stmt in tree.body if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef))
                   and stmt.name == "create_router"), None)
    if router is None:
        return set()
    return {route for route, _, _ in _routes(router)}


def patches_http_auth(text: str) -> list[tuple[int, str]]:
    """(line, message) for each assignment to, or setattr on, ``bittensor.http_auth`` in any Python file."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return []
    names = _Names(tree)
    found = []
    for node in ast.walk(tree):
        target = None
        if isinstance(node, ast.Attribute) and not isinstance(node.ctx, ast.Load):
            target = names.qualname(node)
        elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("setattr", "delattr")
              and node.args):
            target = names.qualname(node.args[0])
        if target and (target == "bittensor.http_auth" or target.startswith("bittensor.http_auth.")):
            found.append((node.lineno, f"replaces {target}: every scaffold route relies on bittensor's own "
                                       "http_auth, and this changes it for the whole process"))
    return found


def _coding(data: bytes) -> tuple[int, str] | None:
    """(line, name) of a coding declaration in the first two lines that is not UTF-8."""
    for number, line in enumerate(data.removeprefix(b"\xef\xbb\xbf").splitlines()[:2], start=1):
        match = _COOKIE_RE.match(line)
        if match:
            name = match.group(1).decode("ascii", errors="replace").lower().replace("_", "-")
            if name in ("utf-8", "utf8") or name.startswith("utf-8-"):
                return None
            return number, name
    return None


def _has_route(tree: ast.Module) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and any(
            isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute) and d.func.attr in ROUTE_DECORATORS
            for d in node.decorator_list
        ):
            return True
        if isinstance(node, ast.Call) and _last(node.func) in (ROUTE_REGISTRARS | MIDDLEWARE):
            return True
    return False


def _decorators(tree: ast.Module) -> set[int]:
    """The ids of every decorator call (``@router.post(...)`` registers a route; it sends nothing)."""
    return {id(d) for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
            for d in node.decorator_list}


def _is_send(node: ast.AST, decorators: set[int]) -> bool:
    return (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in SENDS
            and id(node) not in decorators)


def _has_send(tree: ast.Module) -> bool:
    decorators = _decorators(tree)
    return any(_is_send(node, decorators) for node in ast.walk(tree))


# --------------------------------------------------------------------------
# names
# --------------------------------------------------------------------------


class _Names:
    """What the file's top-level imports bind, every name it binds any other way, and how often."""

    def __init__(self, tree: ast.Module) -> None:
        self.imports: dict[str, str] = {}
        self.bindings: Counter[str] = Counter()
        self.lines: dict[str, int] = {}
        top: set[int] = set()
        for stmt in tree.body:
            if isinstance(stmt, ast.Import):
                for alias in stmt.names:
                    if alias.asname:
                        self.imports[alias.asname] = alias.name
                    else:
                        head = alias.name.split(".")[0]
                        self.imports[head] = head
                    top.add(id(alias))
                    self._bind(alias.asname or alias.name.split(".")[0], stmt.lineno)
            elif isinstance(stmt, ast.ImportFrom):
                module = "." * stmt.level + (stmt.module or "")
                for alias in stmt.names:
                    if alias.name != "*":
                        self.imports[alias.asname or alias.name] = f"{module}.{alias.name}"
                        top.add(id(alias))
                        self._bind(alias.asname or alias.name, stmt.lineno)
        self.rebound: set[str] = set()
        for node in ast.walk(tree):
            bound: list[str] = []
            if isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Load):
                bound = [node.id]
            elif isinstance(node, ast.arg):
                bound = [node.arg]
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                bound = [node.name]
            elif isinstance(node, ast.alias) and id(node) not in top:
                bound = [node.asname or node.name.split(".")[0]]
            elif isinstance(node, ast.ExceptHandler) and node.name:
                bound = [node.name]
            elif isinstance(node, (ast.Global, ast.Nonlocal)):
                bound = list(node.names)
            elif isinstance(node, (ast.MatchAs, ast.MatchStar)) and node.name:
                bound = [node.name]
            elif isinstance(node, ast.MatchMapping) and node.rest:
                bound = [node.rest]
            for name in bound:
                self.rebound.add(name)
                self._bind(name, getattr(node, "lineno", 0))
        self.tree = tree

    def _bind(self, name: str, line: int) -> None:
        self.bindings[name] += 1
        self.lines.setdefault(name, line)

    def qualname(self, node: ast.AST | None) -> str | None:
        """``bittensor.http_auth.verify`` for ``http_auth.verify`` after ``from bittensor import http_auth``."""
        parts: list[str] = []
        while isinstance(node, ast.Attribute):
            parts.append(node.attr)
            node = node.value
        if not isinstance(node, ast.Name) or node.id in self.rebound or node.id not in self.imports:
            return None
        return ".".join([self.imports[node.id], *reversed(parts)])


def _last(node: ast.AST) -> str:
    if isinstance(node, ast.Attribute):
        return node.attr
    return node.id if isinstance(node, ast.Name) else ""


def _keyword(call: ast.Call, name: str) -> ast.keyword | None:
    return next((k for k in call.keywords if k.arg == name), None)


def _splat(call: ast.Call) -> bool:
    return any(k.arg is None for k in call.keywords) or any(isinstance(a, ast.Starred) for a in call.args)


def _code(node: ast.AST) -> str:
    try:
        text = ast.unparse(node)
    except Exception:  # an AST unparse cannot print: say what kind of statement it is
        text = type(node).__name__
    return safe_snippet(text.splitlines()[0] if text else text, limit=80)


def _root(node: ast.AST) -> ast.AST:
    while isinstance(node, (ast.Attribute, ast.Subscript, ast.Call, ast.Starred)):
        node = node.func if isinstance(node, ast.Call) else node.value
    return node


# --------------------------------------------------------------------------
# every scaffold file
# --------------------------------------------------------------------------


def _file_rules(tree: ast.Module, names: _Names) -> list[tuple[int, str]]:
    """Star imports, reflection, and assignments to other objects' attributes."""
    problems: list[tuple[int, str]] = []
    modules: dict[str, str] = {}  # every name any import binds -> the module it names
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                modules[alias.asname or alias.name.split(".")[0]] = alias.name if alias.asname else alias.name.split(".")[0]
                if alias.name.split(".")[0] in BANNED_MODULES:
                    problems.append((node.lineno, f"imports {alias.name}, which can replace code at run time"))
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if module.split(".")[0] in BANNED_MODULES and node.level == 0:
                problems.append((node.lineno, f"imports from {module}, which can replace code at run time"))
            for alias in node.names:
                if alias.name == "*":
                    problems.append((node.lineno, f"imports * from {'.' * node.level}{module}: it can rebind any "
                                                  "name the routes use"))
                elif alias.name in BANNED_NAMES or (module == "sys" and alias.name == "modules"):
                    problems.append((node.lineno, f"imports {alias.name}, which can replace code at run time"))
                else:
                    modules[alias.asname or alias.name] = f"{'.' * node.level}{module}.{alias.name}"
    own = _own_attribute_stores(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id in BANNED_NAMES:
            problems.append((node.lineno, f"uses {node.id}, which can replace code or names at run time"))
        elif isinstance(node, ast.Attribute):
            if node.attr in BANNED_ATTRIBUTES:
                problems.append((node.lineno, f"uses .{node.attr}, which can replace code or names at run time"))
            elif node.attr == "modules" and isinstance(node.value, ast.Name) and modules.get(node.value.id) == "sys":
                problems.append((node.lineno, "uses sys.modules, which can replace a whole module at run time"))
            if not isinstance(node.ctx, ast.Load) and id(node) not in own:
                target = names.qualname(node)
                if target and target.split(".")[0] == "bittensor":
                    problems.append((node.lineno, f"replaces {target}: the scaffold's security calls must stay "
                                                  "bittensor's own"))
                else:
                    problems.append((node.lineno, f"assigns `{_code(node)}`: a scaffold file changes attributes "
                                                  "only of self or cls, inside their methods"))
        elif isinstance(node, ast.Subscript) and not isinstance(node.ctx, ast.Load):
            root = _root(node.value)
            if isinstance(root, ast.Name) and root.id in modules:
                problems.append((node.lineno, f"assigns `{_code(node)}`, an item of an imported object"))
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "getattr":
            name = node.args[1] if len(node.args) > 1 else None
            if not (isinstance(name, ast.Constant) and isinstance(name.value, str)) or (
                    name.value in BANNED_ATTRIBUTES or name.value == "modules"):
                problems.append((node.lineno, f"calls `{_code(node)}`: getattr may only read a named, "
                                              "ordinary attribute"))
    return problems


def _own_attribute_stores(tree: ast.Module) -> set[int]:
    """The ids of ``self.x = ...`` / ``cls.x = ...`` targets inside methods that never rebind self or cls."""
    allowed: set[int] = set()
    for function in ast.walk(tree):
        if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        params = [*function.args.posonlyargs, *function.args.args]
        if not params or params[0].arg not in ("self", "cls"):
            continue
        first = params[0].arg
        nodes = list(_own_nodes(function))
        if any(isinstance(n, ast.Name) and n.id == first and not isinstance(n.ctx, ast.Load) for n in nodes):
            continue
        for node in nodes:
            if (isinstance(node, ast.Attribute) and not isinstance(node.ctx, ast.Load)
                    and isinstance(node.value, ast.Name) and node.value.id == first):
                allowed.add(id(node))
    return allowed


# --------------------------------------------------------------------------
# server files
# --------------------------------------------------------------------------


def _is_docstring(stmt: ast.stmt) -> bool:
    return isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant) and isinstance(stmt.value.value, str)


def _body(statements: list[ast.stmt]) -> list[ast.stmt]:
    return statements[1:] if statements and _is_docstring(statements[0]) else list(statements)


def _dump(node: ast.AST) -> str:
    return ast.dump(node, include_attributes=False)


def _header(function: ast.AST) -> str:
    """The function or class without its body: decorators, parameters, return annotation, kind."""
    bare = copy.copy(function)
    bare.body = []
    return _dump(bare)


def _check_server(tree: ast.Module, names: _Names) -> list[tuple[int, str]]:
    problems: list[tuple[int, str]] = []
    defs: dict[str, list[ast.stmt]] = {}
    for index, stmt in enumerate(tree.body):
        if index == 0 and _is_docstring(stmt) or isinstance(stmt, (ast.Import, ast.ImportFrom)):
            continue
        if isinstance(stmt, ast.ClassDef) and stmt.name == "Handlers":
            problems += _check_handlers(stmt)
        elif isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)) and not stmt.decorator_list:
            defs.setdefault(stmt.name, []).append(stmt)
        else:
            problems.append((stmt.lineno, f"has `{_code(stmt)}` at the top level, which the generated server does "
                                          "not: it holds only imports, the Handlers stubs and functions without "
                                          "decorators (put other code in another module)"))
    if "create_router" not in defs:
        problems.append((1, "has no create_router: a scaffold server file serves its Synapses through the routes "
                            "create_router defines, each verifying the request first"))
        return problems
    for name in PINNED_DEFS:
        if names.bindings[name] != 1 or len(defs.get(name, ())) != 1:
            problems.append((names.lines.get(name, 1), f"must define {name} once, as generated, and bind the name "
                                                       "nowhere else"))
    router = defs["create_router"][-1]
    routes = _routes(router)
    problems += _check_router(router, routes)
    if "create_app" in defs:
        problems += _compare("create_app", defs["create_app"][-1], ast.parse(CREATE_APP).body[0],
                             "it serves create_router's routes and nothing else")
    for name, allowed in PINNED_IMPORTS.items():
        if names.qualname(ast.Name(id=name, ctx=ast.Load())) not in allowed:
            expected = " or ".join(sorted(allowed))
            problems.append((names.lines.get(name, 1), f"`{name}` must be {expected}, imported at the top level "
                                                       "and bound nowhere else"))
    for model in sorted({model for _, model, _ in routes}):
        if names.bindings[model] != 1 or model not in names.imports:
            problems.append((names.lines.get(model, 1), f"`{model}` must be imported once at the top level (from "
                                                        "the generated models module) and bound nowhere else"))
    for name in PINNED_BUILTINS:
        if names.bindings[name] or name in names.imports:
            problems.append((names.lines.get(name, 1), f"rebinds the builtin `{name}`, which every route calls"))
    return problems


def _check_handlers(handlers: ast.ClassDef) -> list[tuple[int, str]]:
    stub = "Handlers holds only method stubs (`...`): implement them in your own class"
    if handlers.decorator_list or handlers.keywords or len(handlers.bases) != 1 \
            or not isinstance(handlers.bases[0], ast.Name):
        return [(handlers.lineno, f"{stub}; the class itself is `class Handlers(Protocol)`")]
    problems = []
    for item in _body(handlers.body):
        body = _body(item.body) if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) else None
        if (body is None or item.decorator_list or item.args.defaults or any(item.args.kw_defaults)
                or len(body) > 1 or (body and not (isinstance(body[0], ast.Pass) or (
                    isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant)
                    and body[0].value.value is Ellipsis)))):
            problems.append((item.lineno, f"{stub} (`{_code(item)}`)"))
    return problems


def _routes(router: ast.FunctionDef | ast.AsyncFunctionDef) -> list[tuple[str, str, ast.stmt]]:
    """(route, request model, definition) for each function or class create_router defines."""
    found = []
    for stmt in _body(router.body):
        if not isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        route = None
        decorator = stmt.decorator_list[0] if stmt.decorator_list else None
        if (isinstance(decorator, ast.Call) and decorator.args and isinstance(decorator.args[0], ast.Constant)
                and isinstance(decorator.args[0].value, str) and decorator.args[0].value.startswith("/")):
            route = decorator.args[0].value[1:]
        if route is None:
            route = stmt.name[:-len("_route")] if stmt.name.endswith("_route") else stmt.name
        model = next((node.func.value.id for node in ast.walk(stmt)
                      if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                      and node.func.attr == "model_validate_json" and isinstance(node.func.value, ast.Name)),
                     "MissingRequest")
        found.append((route, model, stmt))
    return found


def _check_router(router: ast.FunctionDef | ast.AsyncFunctionDef, routes) -> list[tuple[int, str]]:
    bad = [(stmt.lineno, f"registers route path `/{safe_snippet(route, limit=40)}`: a scaffold route path is "
                         "`/<name>`, as generated") for route, _, stmt in routes
           if not _ROUTE_RE.fullmatch(route) or keyword.iskeyword(route)]
    if bad:
        return bad
    text = ROUTER_SIGNATURE + ROUTER_SETUP + "".join(route_source(route, model) for route, model, _ in routes)
    canonical = ast.parse(text + ROUTER_RETURN).body[0]
    if _header(router) != _header(canonical):
        return [(router.lineno, "create_router's signature differs from the generated one")]
    problems = []
    expected_body = _body(canonical.body)
    actual_body = _body(router.body)
    by_id = {id(stmt): route for route, _, stmt in routes}
    for actual, expected in zip(actual_body, expected_body):
        if id(actual) in by_id and isinstance(expected, ast.AsyncFunctionDef):
            problems += _compare(f"route /{by_id[id(actual)]}", actual, expected,
                                 "a scaffold route reads the raw body, verifies it, checks the caller, and only "
                                 "then parses it, exactly as generated")
        elif _dump(actual) != _dump(expected):
            problems.append(_differs("create_router", actual, "it builds the router and the generated routes only"))
            return problems
    if len(actual_body) != len(expected_body):
        extra = actual_body[len(expected_body)] if len(actual_body) > len(expected_body) else actual_body[-1]
        problems.append(_differs("create_router", extra, "it builds the router and the generated routes only"))
    return problems


def _compare(what: str, actual: ast.AST, expected: ast.AST, why: str) -> list[tuple[int, str]]:
    """No problem if ``actual`` is ``expected`` (docstrings aside), else one at the first difference."""
    if type(actual) is not type(expected) or _header(actual) != _header(expected):
        shown = _signature(actual)
        return [(actual.lineno, f"{what} at line {actual.lineno} has other decorators or another signature than "
                                f"generated (`{shown}`): FastAPI runs those before the signature is checked")]
    node = _first_difference(_body(actual.body), _body(expected.body), actual)
    return [] if node is None else [_differs(what, node, why)]


def _differs(what: str, node: ast.AST, why: str) -> tuple[int, str]:
    return (node.lineno, f"{what} differs from the generated code at line {node.lineno} (`{_code(node)}`): {why}")


def _signature(node: ast.AST) -> str:
    decorators = "".join(f"@{ast.unparse(d)} " for d in getattr(node, "decorator_list", []))
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        prefix = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
        returns = f" -> {ast.unparse(node.returns)}" if node.returns is not None else ""
        return safe_snippet(f"{decorators}{prefix} {node.name}({ast.unparse(node.args)}){returns}", limit=120)
    return safe_snippet(f"{decorators}{_code(node)}", limit=120)


_NESTED = ("body", "orelse", "finalbody", "handlers")


def _first_difference(actual: list[ast.AST], expected: list[ast.AST], parent: ast.AST) -> ast.AST | None:
    """The innermost statement (or except clause) of ``actual`` that differs from ``expected``."""
    for a, e in zip(actual, expected):
        if _dump(a) == _dump(e):
            continue
        if type(a) is type(e):
            shell_a, shell_e = copy.copy(a), copy.copy(e)
            for field in _NESTED:
                if hasattr(shell_a, field):
                    setattr(shell_a, field, [])
                    setattr(shell_e, field, [])
            if _dump(shell_a) == _dump(shell_e):
                for field in _NESTED:
                    if hasattr(a, field):
                        inner = _first_difference(getattr(a, field), getattr(e, field), a)
                        if inner is not None:
                            return inner
        return a
    if len(actual) > len(expected):
        return actual[len(expected)]
    if len(actual) < len(expected):
        return actual[-1] if actual else parent
    return None


# --------------------------------------------------------------------------
# client files
# --------------------------------------------------------------------------


def _own_nodes(scope: ast.AST):
    """The nodes of one scope, not descending into nested functions, lambdas or classes."""
    stack = list(ast.iter_child_nodes(scope))
    while stack:
        node = stack.pop()
        yield node
        if not isinstance(node, _SCOPES):
            stack.extend(ast.iter_child_nodes(node))


def _bound_names(target: ast.AST | None) -> list[str]:
    """Names an assignment target rebinds (``x[k] = v`` and ``x.a = v`` rebind nothing)."""
    if isinstance(target, ast.Name):
        return [target.id]
    if isinstance(target, (ast.Tuple, ast.List)):
        return [name for item in target.elts for name in _bound_names(item)]
    if isinstance(target, ast.Starred):
        return _bound_names(target.value)
    return []


def _assignments(scope: ast.AST) -> list[tuple[int, str, ast.AST | None]]:
    """(line, name, value) for every binding of a plain name in the scope (value None when not a plain assignment)."""
    found = []
    for node in _own_nodes(scope):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                for name in _bound_names(target):
                    found.append((node.lineno, name, node.value if isinstance(target, ast.Name) else None))
        elif isinstance(node, (ast.AnnAssign, ast.AugAssign)) and isinstance(node.target, ast.Name):
            value = node.value if isinstance(node, ast.AnnAssign) else None
            found.append((node.lineno, node.target.id, value))
        elif isinstance(node, ast.NamedExpr):
            found.append((node.lineno, node.target.id, None))
        elif isinstance(node, (ast.For, ast.AsyncFor, ast.With, ast.AsyncWith, ast.comprehension)):
            targets = [node.target] if hasattr(node, "target") else [i.optional_vars for i in node.items]
            line = getattr(node, "lineno", None) or getattr(node.target, "lineno", 0)
            for target in targets:
                for name in _bound_names(target):
                    found.append((line, name, None))
        elif isinstance(node, ast.Delete):
            for target in node.targets:
                for name in _bound_names(target):
                    found.append((node.lineno, name, None))
    return found


def _check_client(tree: ast.Module, names: _Names, *, require_send: bool) -> list[tuple[int, str]]:
    problems: list[tuple[int, str]] = []
    sends = 0
    decorators = _decorators(tree)
    scopes = [tree, *(n for n in ast.walk(tree) if isinstance(n, _SCOPES))]
    for scope in scopes:
        assignments = _assignments(scope)
        for node in _own_nodes(scope):
            if _is_send(node, decorators):
                sends += 1
                problems += _check_send(node, assignments, names)
    if not sends and require_send:
        problems.append((1, "sends nothing: a scaffold client file posts each request with the headers "
                            "bittensor.http_auth.sign made for it"))
    return problems


def _check_send(call: ast.Call, assignments, names: _Names) -> list[tuple[int, str]]:
    where = f"{_code(call.func)}(...)"
    line = call.lineno
    for name in ("json", "data", "files", "params"):
        if _keyword(call, name) is not None:
            return [(line, f"{where} sends {name}=: send the signed bytes with content=")]
    if _splat(call):
        return [(line, f"{where} passes *args or **kwargs; pass content= and headers= by name")]
    content = getattr(_keyword(call, "content"), "value", None)
    headers = getattr(_keyword(call, "headers"), "value", None)
    if not isinstance(content, ast.Name) or not isinstance(headers, ast.Name):
        return [(line, f"{where} must send content=<signed bytes> and headers=<signed headers>, both plain names")]
    bindings = [(at, value) for at, name, value in assignments if name == headers.id]
    signs = [(at, value) for at, value in bindings if isinstance(value, ast.Call) and names.qualname(value.func) == SIGN]
    if not signs or len(signs) != len(bindings) or not any(at < line for at, _ in signs):
        return [(line, f"{where} sends headers={headers.id}, which is not set only from {SIGN} in this function")]
    sign_line, sign = max((at, value) for at, value in signs if at < line)
    problems = []
    if _splat(sign):
        problems.append((sign_line, f"{SIGN} gets *args or **kwargs; pass body= and receiver_ss58= by name"))
    body = getattr(_keyword(sign, "body"), "value", None)
    if not (isinstance(body, ast.Name) and body.id == content.id):
        problems.append((sign_line, f"{SIGN} signs a different body than {where} sends (content={content.id})"))
    elif any(name == content.id and sign_line < at <= line for at, name, _ in assignments):
        problems.append((line, f"{content.id} changes between signing and sending: the signed body is not the sent body"))
    receiver = getattr(_keyword(sign, "receiver_ss58"), "value", None)
    if receiver is None or (isinstance(receiver, ast.Constant) and receiver.value is None):
        problems.append((sign_line, f"{SIGN} has no receiver_ss58: the signature must be bound to the receiving "
                                    "miner's hotkey, or another miner could replay it"))
    return problems
