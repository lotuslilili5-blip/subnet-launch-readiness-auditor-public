"""A repository's bittensor 10 Synapse protocol, found statically.

bittensor 11.3 has no Synapse, axon or dendrite. To scaffold their 11.3
replacement this module finds, without importing anything:

- every ``Synapse`` subclass (through any alias, and through in-repository base
  classes), its pydantic fields flattened base-first, its ``model_config`` and
  its methods;
- the ``axon.attach(...)`` calls and the forward, blacklist, priority and
  verify functions they name, matched by name and by the Synapse class their
  first parameter is annotated with;
- the dendrite calls that send each Synapse, with their timeout;
- for each field, the evidence of which side fills it: the miner (its forward
  function assigns it, ``deserialize`` reads it) or the validator (it is
  required or frozen, a constructor call outside the forward function passes
  it, or the forward function only reads it).

Code under test directories gives no evidence; Synapse classes defined there
are marked ``in_tests``. A file that takes them from the adapter (``adapted.py``)
needs no replacement, so its calls are left out.
"""

from __future__ import annotations

import ast
import posixpath
import warnings
from dataclasses import dataclass, field
from pathlib import Path

from auditor.files import Repo, posix
from auditor.secrets import safe_snippet

from .adapted import ADAPTER
from .logsetup import _relative_base, _resolve
from .scan import Sdk, _in_tests

SYNAPSE_QUALNAMES = {
    "bittensor.core.synapse.Synapse": False,
    "bittensor.core.stream.StreamingSynapse": True,
}
# bittensor 10's own Synapse fields: transport metadata, not protocol fields
OWN_FIELDS = frozenset(
    {"name", "timeout", "total_size", "header_size", "dendrite", "axon", "computed_body_hash", "required_hash_fields"}
)
HANDLER_KINDS = ("forward", "blacklist", "priority", "verify")
_MUTATORS = frozenset({"append", "extend", "update", "insert", "add", "setdefault", "pop", "clear", "remove"})
_MAX_DEPTH = 10


@dataclass(frozen=True)
class FieldInfo:
    name: str
    annotation: str
    default: str | None
    line: int
    owner: str
    path: str  # the file of the class that declares it
    required: bool
    frozen: bool


@dataclass(frozen=True)
class Handler:
    kind: str  # forward | blacklist | priority | verify
    name: str
    path: str
    line: int


@dataclass(frozen=True)
class CallSite:
    path: str
    line: int
    timeout: str | None
    deserialize: bool


@dataclass(frozen=True)
class SynapseInfo:
    name: str
    path: str
    line: int
    streaming: bool
    is_base: bool
    in_tests: bool
    fields: tuple[FieldInfo, ...]
    config: tuple[str, str, int] | None  # (source, path, line) of the most-derived model_config
    methods: tuple[tuple[str, str, int], ...]  # (name, path, line)
    hash_fields: bool
    handlers: tuple[Handler, ...]
    call_sites: tuple[CallSite, ...]
    sides: dict[str, frozenset[str]]
    attached: bool
    dropped: tuple[tuple[str, int, str], ...] = ()  # (path, line, what): bases and inner classes not carried over


@dataclass(frozen=True)
class Protocol:
    synapses: tuple[SynapseInfo, ...]
    attach_found: bool
    unresolved: tuple[tuple[str, int, str], ...]  # (path, line, source text)


def find_protocol(repo: Repo, sdk: Sdk) -> Protocol:
    return _Finder(repo, sdk).run()


# --------------------------------------------------------------------------
# modules and name resolution
# --------------------------------------------------------------------------


@dataclass
class _Module:
    path: str
    text: str
    tree: ast.Module
    classes: dict[str, ast.ClassDef]
    # local name -> ("module", file or dotted) | ("from", module spec, name)
    bindings: dict[str, tuple]


Key = tuple[str, str]  # (path, class name)


@dataclass
class _Raw:
    key: Key
    node: ast.ClassDef
    module: _Module
    bases: list[Key] = field(default_factory=list)
    streaming: bool = False
    others: list[tuple[int, str]] = field(default_factory=list)  # (line, source) of bases that are not Synapses


class _Finder:
    def __init__(self, repo: Repo, sdk: Sdk) -> None:
        self.repo = repo
        self.sdk = sdk
        self.known = {posix(rel) for rel in repo.py_files()}
        self.modules: dict[str, _Module | None] = {}
        self.cache: dict[str, str | None] = {}
        self.synapse_memo: dict[Key, bool | None] = {}
        self.raw: dict[Key, _Raw] = {}
        self.unresolved: list[tuple[str, int, str]] = []

    # ---- parsing -------------------------------------------------------

    def module(self, path: str) -> _Module | None:
        if path not in self.modules:
            self.modules[path] = self._parse(path)
        return self.modules[path]

    def _parse(self, path: str) -> _Module | None:
        text = self.repo.text(Path(path))
        if text is None:
            return None
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                tree = ast.parse(text.lstrip("\ufeff"))
        except (SyntaxError, ValueError, RecursionError, MemoryError):
            return None
        text = text.lstrip("\ufeff")
        classes = {node.name: node for node in tree.body if isinstance(node, ast.ClassDef)}
        return _Module(path, text, tree, classes, _bindings(tree, path))

    # ---- resolution ----------------------------------------------------

    def module_file(self, spec: str | tuple, importer: str) -> str | None:
        """The repository file of an import spec: dotted name or ("rel", base path)."""
        if isinstance(spec, tuple):
            base = spec[1]
            for candidate in ([f"{base}.py", f"{base}/__init__.py"] if base else ["__init__.py"]):
                if candidate in self.known:
                    return candidate
            return None
        if spec == "bittensor" or spec.startswith("bittensor."):
            return None
        return _resolve(spec, posixpath.dirname(importer), self.known, self.cache)

    def resolve(self, path: str, node: ast.AST, depth: int = 0) -> tuple | None:
        """What a class reference in ``path`` stands for: ("repo", key) or ("sdk", qualname)."""
        if depth > _MAX_DEPTH:
            return None
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            try:
                node = ast.parse(node.value, mode="eval").body
            except SyntaxError:
                return None
        parts = _parts(node)
        if not parts:
            return None
        module = self.module(path)
        if module is None:
            return None
        return self._lookup(module, parts, depth)

    def _lookup(self, module: _Module, parts: list[str], depth: int) -> tuple | None:
        if depth > _MAX_DEPTH:
            return None
        head, rest = parts[0], parts[1:]
        if head in module.classes and not rest:
            return ("repo", (module.path, head))
        binding = module.bindings.get(head)
        if binding is None:
            return None
        if binding[0] == "module":
            spec = binding[1]
            if isinstance(spec, str) and (spec == "bittensor" or spec.startswith("bittensor.")):
                return self._sdk(".".join([spec, *rest]))
            if isinstance(spec, str):
                return self._in_package(spec, rest, module.path, depth)
            target = self.module_file(spec, module.path)
            return self._in_file(target, rest, depth)
        _, spec, name = binding
        if isinstance(spec, str) and (spec == "bittensor" or spec.startswith("bittensor.")):
            return self._sdk(".".join([spec, name, *rest]))
        # ``from pkg import sub`` may bind a submodule
        if isinstance(spec, str):
            sub = self.module_file(f"{spec}.{name}", module.path) if spec else None
        else:
            sub = self.module_file(("rel", f"{spec[1]}/{name}" if spec[1] else name), module.path)
        if sub is not None and sub != module.path:
            return self._in_file(sub, rest, depth)
        target = self.module_file(spec, module.path)
        return self._in_file(target, [name, *rest], depth)

    def _in_package(self, dotted: str, rest: list[str], importer: str, depth: int) -> tuple | None:
        """``import a`` then ``a.b.C``: the longest prefix that is a repository module."""
        parts = dotted.split(".") + rest
        for count in range(len(parts) - 1, 0, -1):
            target = self.module_file(".".join(parts[:count]), importer)
            if target is not None:
                return self._in_file(target, parts[count:], depth)
        return None

    def _in_file(self, target: str | None, rest: list[str], depth: int) -> tuple | None:
        if target is None or not rest:
            return None
        module = self.module(target)
        return None if module is None else self._lookup(module, rest, depth + 1)

    def _sdk(self, dotted: str) -> tuple | None:
        symbol = self.sdk.r10(dotted)
        return None if symbol is None else ("sdk", symbol.qualname)

    # ---- Synapse classes ------------------------------------------------

    def is_synapse(self, key: Key, depth: int = 0) -> bool:
        if key in self.synapse_memo:
            return bool(self.synapse_memo[key])
        self.synapse_memo[key] = None  # cycle guard
        module = self.module(key[0])
        node = module.classes.get(key[1]) if module else None
        found = False
        if node is not None and depth <= _MAX_DEPTH:
            raw = _Raw(key, node, module)
            for base in node.bases:
                target = self.resolve(module.path, base)
                if target is not None and target[0] == "sdk" and target[1] in SYNAPSE_QUALNAMES:
                    found = True
                    raw.streaming = raw.streaming or SYNAPSE_QUALNAMES[target[1]]
                elif target is not None and target[0] == "repo" and self.is_synapse(target[1], depth + 1):
                    found = True
                    raw.bases.append(target[1])
                    raw.streaming = raw.streaming or self.raw[target[1]].streaming
                else:
                    raw.others.append((base.lineno, ast.get_source_segment(module.text, base) or "?"))
            if found:
                self.raw[key] = raw
        self.synapse_memo[key] = found
        return found

    def discover(self) -> None:
        candidates = [path for path in sorted(self.known) if "Synapse" in (self.repo.text(Path(path)) or "")]
        checked: set[str] = set()
        while candidates:
            for path in candidates:
                checked.add(path)
                module = self.module(path)
                for name in module.classes if module else ():
                    self.is_synapse((path, name))
            names = {key[1] for key in self.raw}
            candidates = [
                path for path in sorted(self.known - checked)
                if any(name in (self.repo.text(Path(path)) or "") for name in names)
            ]

    # ---- the whole pass -------------------------------------------------

    def run(self) -> Protocol:
        self.discover()
        if not self.raw and any(ADAPTER in (self.repo.text(rel) or "") for rel in self.repo.py_files()):
            return Protocol((), False, ())  # its Synapses, axons and dendrites are the adapter's
        attach = self._attach_calls()
        handlers = self._handlers(attach)
        sites = self._call_sites()
        bases = {base for raw in self.raw.values() for base in raw.bases}
        synapses = []
        for key in sorted(self.raw):
            raw = self.raw[key]
            fields, config, methods, hash_fields, dropped = self._flatten(key)
            own = handlers.get(key, [])
            forwards = [h for h in own if h.kind == "forward"]
            sides = self._sides(key, fields, forwards, methods)
            synapses.append(
                SynapseInfo(
                    name=key[1], path=key[0], line=raw.node.lineno, streaming=raw.streaming,
                    is_base=key in bases, in_tests=_in_tests(key[0]), fields=tuple(fields), config=config,
                    methods=tuple(methods), hash_fields=hash_fields,
                    handlers=tuple(sorted(own, key=lambda h: (h.path, h.line, h.kind))),
                    call_sites=tuple(sorted(sites.get(key, []), key=lambda s: (s.path, s.line))),
                    sides=sides, attached=bool(forwards),
                    dropped=tuple(sorted(set(dropped))),
                )
            )
        return Protocol(tuple(synapses), bool(attach), tuple(sorted(set(self.unresolved))))

    # ---- fields ---------------------------------------------------------

    def _flatten(self, key: Key, depth: int = 0):
        raw = self.raw[key]
        fields: list[FieldInfo] = []
        config: tuple[str, str, int] | None = None
        methods: dict[str, tuple[str, str, int]] = {}
        hash_fields = False
        dropped = [(key[0], line, f"Base class {safe_snippet(text, limit=60)}") for line, text in raw.others]
        for base in raw.bases if depth <= _MAX_DEPTH else ():
            base_fields, base_config, base_methods, base_hash, base_dropped = self._flatten(base, depth + 1)
            dropped += base_dropped
            for item in base_fields:
                _merge(fields, item)
            config = config or base_config
            for method in base_methods:
                methods.setdefault(method[0], method)
            hash_fields = hash_fields or base_hash
        text = raw.module.text
        own_config = None
        for stmt in raw.node.body:
            if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
                name = stmt.target.id
                if name == "model_config":
                    own_config = (ast.get_source_segment(text, stmt) or "", key[0], stmt.lineno)
                elif name == "required_hash_fields":
                    hash_fields = True
                elif name not in OWN_FIELDS and not _is_classvar(stmt.annotation):
                    _merge(fields, _field(text, stmt, key))
            elif isinstance(stmt, ast.Assign):
                names = [t.id for t in stmt.targets if isinstance(t, ast.Name)]
                if "model_config" in names:
                    own_config = (ast.get_source_segment(text, stmt) or "", key[0], stmt.lineno)
                if "required_hash_fields" in names:
                    hash_fields = True
            elif isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                methods[stmt.name] = (stmt.name, key[0], stmt.lineno)
            elif isinstance(stmt, ast.ClassDef):
                dropped.append((key[0], stmt.lineno, f"Inner class {stmt.name} (`class {stmt.name}`)"))
        methods_sorted = sorted(methods.values(), key=lambda m: (m[1], m[2]))
        return fields, own_config or config, methods_sorted, hash_fields, dropped

    # ---- attach calls and handlers ---------------------------------------

    def _attach_calls(self) -> list[tuple[str, int, dict[str, str]]]:
        """Each ``axon.attach(...)``: (path, line, {kind: function name}); the adapter's own axon needs no route."""
        found = []
        for path in sorted(self.known):
            if _in_tests(path):
                continue
            text = self.repo.text(Path(path)) or ""
            if ".attach(" not in text or "bittensor" not in text or ADAPTER in text:
                continue
            module = self.module(path)
            if module is None:
                continue
            for node in ast.walk(module.tree):
                if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "attach"):
                    continue
                arguments = dict(zip(HANDLER_KINDS, node.args))
                for keyword in node.keywords:
                    if keyword.arg and keyword.arg.endswith("_fn") and keyword.arg[:-3] in HANDLER_KINDS:
                        arguments[keyword.arg[:-3]] = keyword.value
                if "forward" not in arguments:
                    continue
                names: dict[str, str] = {}
                for kind, value in arguments.items():
                    if _is_none(value):
                        continue
                    parts = _parts(value)
                    if parts:
                        names[kind] = parts[-1]
                    else:
                        self.unresolved.append((path, node.lineno, _snippet(module.text, value, kind)))
                found.append((path, node.lineno, names))
        return found

    def _handlers(self, attach: list[tuple[str, int, dict[str, str]]]) -> dict[Key, list[Handler]]:
        wanted: dict[str, set[str]] = {}
        for _path, _line, names in attach:
            for kind, name in names.items():
                wanted.setdefault(name, set()).add(kind)
        found: dict[Key, list[Handler]] = {}
        matched: set[str] = set()
        for path in sorted(self.known):
            if _in_tests(path):
                continue
            text = self.repo.text(Path(path)) or ""
            if not any(f"def {name}" in text for name in wanted):
                continue
            module = self.module(path)
            for func, is_method in _functions(module.tree) if module else ():
                if func.name not in wanted:
                    continue
                key = self._first_param_synapse(path, func, is_method)
                if key is None:
                    continue
                matched.add(func.name)
                for kind in sorted(wanted[func.name]):
                    found.setdefault(key, []).append(Handler(kind, func.name, path, func.lineno))
        for path, line, names in attach:
            for kind, name in names.items():
                if name not in matched:
                    self.unresolved.append((path, line, f"{kind}_fn={name}"))
        return found

    def _first_param_synapse(self, path: str, func: ast.AST, is_method: bool) -> Key | None:
        params = [*func.args.posonlyargs, *func.args.args]
        if is_method and params:
            params = params[1:]
        if not params or params[0].annotation is None:
            return None
        target = self.resolve(path, params[0].annotation)
        if target and target[0] == "repo" and target[1] in self.raw:
            return target[1]
        return None

    # ---- dendrite call sites -------------------------------------------

    def _call_sites(self) -> dict[Key, list[CallSite]]:
        found: dict[Key, list[CallSite]] = {}
        for path in sorted(self.known):
            if _in_tests(path):
                continue
            text = self.repo.text(Path(path)) or ""
            if "synapse" not in text or ADAPTER in text:
                continue
            module = self.module(path)
            if module is None:
                continue
            for call, scope in _calls_with_scope(module.tree):
                keywords = {k.arg: k.value for k in call.keywords if k.arg}
                if "synapse" not in keywords:
                    continue
                func_text = (ast.get_source_segment(module.text, call.func) or "").lower()
                if "dendrite" not in func_text and not ({"axons", "target_axon"} & keywords.keys()):
                    continue
                key = self._synapse_of(path, keywords["synapse"], scope, call.lineno)
                if key is None:
                    self.unresolved.append((path, call.lineno, _snippet(module.text, keywords["synapse"], "synapse")))
                    continue
                timeout = keywords.get("timeout")
                deserialize = keywords.get("deserialize")
                found.setdefault(key, []).append(
                    CallSite(
                        path, call.lineno,
                        ast.get_source_segment(module.text, timeout) if timeout is not None else None,
                        isinstance(deserialize, ast.Constant) and deserialize.value is True,
                    )
                )
        return found

    def _synapse_of(self, path: str, value: ast.AST, scope: ast.AST, line: int) -> Key | None:
        if isinstance(value, ast.Name):
            last = None
            for node in ast.walk(scope):
                if (
                    isinstance(node, ast.Assign) and node.lineno < line
                    and any(isinstance(t, ast.Name) and t.id == value.id for t in node.targets)
                    and (last is None or node.lineno > last.lineno)
                ):
                    last = node
            value = last.value if last is not None else value
        if isinstance(value, ast.Call):
            target = self.resolve(path, value.func)
            if target and target[0] == "repo" and target[1] in self.raw:
                return target[1]
        return None

    # ---- which side fills each field ------------------------------------

    def _sides(self, key: Key, fields: list[FieldInfo], forwards: list[Handler], methods) -> dict[str, frozenset[str]]:
        names = {f.name for f in fields}
        sides: dict[str, set[str]] = {f.name: set() for f in fields}
        for item in fields:
            if item.required or item.frozen:
                sides[item.name].add("request")
        forward_nodes = []
        for handler in forwards:
            module = self.module(handler.path)
            for func, is_method in _functions(module.tree) if module else ():
                if func.name == handler.name and func.lineno == handler.line:
                    forward_nodes.append(func)
                    params = [*func.args.posonlyargs, *func.args.args][1 if is_method else 0:]
                    if params:
                        assigned, read = _uses(func, params[0].arg, names)
                        for name in assigned:
                            sides[name].add("response")
                        for name in read - assigned:
                            sides[name].add("request")
        for name, path, line in methods:
            if name != "deserialize":
                continue
            module = self.module(path)
            for func, _is_method in _functions(module.tree) if module else ():
                if func.name == name and func.lineno == line:
                    assigned, read = _uses(func, "self", names)
                    for item in assigned | read:
                        sides[item].add("response")
        for path in sorted(self.known):
            if _in_tests(path) or key[1] not in (self.repo.text(Path(path)) or ""):
                continue
            module = self.module(path)
            if module is None:
                continue
            skip = {id(node) for func in forward_nodes for node in ast.walk(func)}
            for node in ast.walk(module.tree):
                if not isinstance(node, ast.Call) or id(node) in skip:
                    continue
                target = self.resolve(path, node.func)
                if target and target[0] == "repo" and target[1] == key:
                    for keyword in node.keywords:
                        if keyword.arg in names:
                            sides[keyword.arg].add("request")
        return {name: frozenset(found) for name, found in sides.items()}


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------


def _bindings(tree: ast.Module, path: str) -> dict[str, tuple]:
    """Top-level import bindings: name -> ("module", spec) or ("from", spec, name).

    A spec is a dotted module name, or ("rel", base path) for a relative import.
    """
    folder = posixpath.dirname(path)
    found: dict[str, tuple] = {}
    for node in tree.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname:
                    found[alias.asname] = ("module", alias.name)
                else:
                    head = alias.name.split(".")[0]
                    found[head] = ("module", head)
        elif isinstance(node, ast.ImportFrom):
            spec: str | tuple = node.module or ""
            if node.level:
                base = _relative_base(folder, node.level, node.module)
                if base is None:
                    continue  # beyond the repository root
                spec = ("rel", base)
            for alias in node.names:
                if alias.name != "*":
                    found[alias.asname or alias.name] = ("from", spec, alias.name)
    return found


def _parts(node: ast.AST) -> list[str] | None:
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return None
    parts.append(node.id)
    return list(reversed(parts))


def _is_none(node: ast.AST) -> bool:
    return isinstance(node, ast.Constant) and node.value is None


def _is_classvar(annotation: ast.AST) -> bool:
    node = annotation.value if isinstance(annotation, ast.Subscript) else annotation
    parts = _parts(node)
    return bool(parts) and parts[-1] == "ClassVar"


def _field(text: str, stmt: ast.AnnAssign, owner: Key) -> FieldInfo:
    value = stmt.value
    required = value is None or _field_call_required(value)
    frozen = (
        isinstance(value, ast.Call)
        and (_parts(value.func) or [""])[-1] == "Field"
        and any(k.arg == "frozen" and isinstance(k.value, ast.Constant) and k.value.value is True for k in value.keywords)
    )
    return FieldInfo(
        name=stmt.target.id,
        annotation=ast.get_source_segment(text, stmt.annotation) or "",
        default=None if value is None else ast.get_source_segment(text, value),
        line=stmt.lineno,
        owner=owner[1],
        path=owner[0],
        required=required,
        frozen=frozen,
    )


def _field_call_required(value: ast.AST) -> bool:
    if not (isinstance(value, ast.Call) and (_parts(value.func) or [""])[-1] == "Field"):
        return False
    if value.args and isinstance(value.args[0], ast.Constant) and value.args[0].value is Ellipsis:
        return True
    keywords = {k.arg: k.value for k in value.keywords if k.arg}
    if "default_factory" in keywords:
        return False
    default = keywords.get("default")
    if default is None:
        return not value.args
    return isinstance(default, ast.Constant) and default.value is Ellipsis


def _merge(fields: list[FieldInfo], item: FieldInfo) -> None:
    for index, existing in enumerate(fields):
        if existing.name == item.name:
            fields[index] = item
            return
    fields.append(item)


def _functions(tree: ast.Module):
    """Module-level functions and class methods: (node, is_method)."""
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            yield node, False
        elif isinstance(node, ast.ClassDef):
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    decorators = {(_parts(d) or [""])[-1] for d in item.decorator_list}
                    yield item, "staticmethod" not in decorators


def _calls_with_scope(tree: ast.Module):
    """Every call with the innermost function (or the module) around it."""
    stack: list[tuple[ast.AST, ast.AST]] = [(tree, tree)]
    while stack:
        node, scope = stack.pop()
        for child in ast.iter_child_nodes(node):
            inner = child if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)) else scope
            if isinstance(child, ast.Call):
                yield child, scope
            stack.append((child, inner))


def _uses(func: ast.AST, param: str, names: set[str]) -> tuple[set[str], set[str]]:
    """Fields of ``param`` that ``func`` assigns (or mutates) and that it reads."""
    assigned: set[str] = set()
    read: set[str] = set()
    owned: set[int] = set()

    def field_of(node: ast.AST) -> str | None:
        if (
            isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
            and node.value.id == param and node.attr in names
        ):
            return node.attr
        return None

    for node in ast.walk(func):
        targets: list[ast.AST] = []
        if isinstance(node, ast.Assign):
            targets = list(node.targets)
        elif isinstance(node, (ast.AugAssign, ast.AnnAssign)):
            targets = [node.target]
        for target in targets:
            for part in ast.walk(target):
                if isinstance(part, ast.Subscript):
                    name = field_of(part.value)
                    if name:
                        assigned.add(name)
                        owned.add(id(part.value))
                name = field_of(part)
                if name and isinstance(part.ctx, ast.Store):
                    assigned.add(name)
                    owned.add(id(part))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in _MUTATORS:
            name = field_of(node.func.value)
            if name:
                assigned.add(name)
                owned.add(id(node.func.value))
    for node in ast.walk(func):
        name = field_of(node)
        if name and isinstance(node.ctx, ast.Load) and id(node) not in owned:
            read.add(name)
    return assigned, read


def _snippet(text: str, node: ast.AST, kind: str) -> str:
    source = (ast.get_source_segment(text, node) or "").replace("\n", " ")
    return f"{kind}={source[:80]}"
