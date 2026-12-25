"""Pinned, import-free symbol index of the bittensor SDK.

The migration scanner checks every v10 and v11 name it mentions against an
index of the real SDK. The index is built from a wheel with ``zipfile`` and
``ast`` only (nothing in the wheel is imported or executed) and only from
the wheels whose SHA-256 hashes are pinned in ``PINNED``. Regenerate a
committed index with::

    python3 -m auditor.migrate.sdkindex WHEEL --version V --out FILE

Members and parameters are stored as lists, never as ``{name: value}`` maps,
so SDK parameter names such as ``private_key`` cannot look like secrets to
the auditor's own key detector.
"""

from __future__ import annotations

import argparse
import ast
import functools
import hashlib
import io
import json
import sys
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

PACKAGE = "bittensor"
FORMAT = "slra-sdk-index/2"
DATA_DIR = Path(__file__).resolve().parent / "data"

PINNED: dict[str, tuple[str, str]] = {
    "10.5.0": (
        "0003daae373f821436be256061690f6ded1dd5f0c32539c71c0916dea61c8dbb",
        "MIT",
    ),
    "11.3.16": (
        "ffe1c4a16a50b1b1621228801eb555c729af4428146b4803b9b85197e8ab43ac",
        "Apache-2.0",
    ),
}

# Calls to these classes wrap another object; the attribute they create
# behaves like that object (``SyncClient.subnets`` wraps ``Client.subnets``).
_PROXY_CLASSES = frozenset({"bittensor.sync._SyncNamespace"})
# Modules that add names with globals().update(...) at import time, which reading
# the source cannot follow. Each maps to the class decorator whose classes the
# update exports under their class names; any other globals() write is refused.
# 11.3's bittensor/__init__.py: {cls.__name__: cls for every @register intent}.
_GLOBALS_EXPORTS = {"bittensor": "bittensor.intents.registry.register"}
_PROPERTY_DECORATORS = frozenset({"property", "cached_property", "abstractproperty"})
_BARE_BASES = frozenset({"object", "ABC", "Generic", "Protocol"})  # they give a class no public member
_KIND_CODES = {
    "positional_only": "po",
    "positional_or_keyword": "pk",
    "var_positional": "vp",
    "keyword_only": "ko",
    "var_keyword": "vk",
}
_CODE_KINDS = {code: kind for kind, code in _KIND_CODES.items()}


class SdkIndexError(Exception):
    """The wheel cannot be indexed, or an index file is unusable."""


@dataclass(frozen=True)
class Param:
    name: str
    kind: str
    has_default: bool


@dataclass(frozen=True)
class Symbol:
    qualname: str
    kind: str
    params: tuple[Param, ...] | None = None
    target: str | None = None


# --------------------------------------------------------------------------
# Query side
# --------------------------------------------------------------------------


class SdkIndex:
    """Answers "does this dotted name exist in that SDK, and what is it?"."""

    def __init__(
        self,
        *,
        package: str,
        version: str,
        sha256: str,
        license: str,
        modules: dict[str, dict[str, Symbol]],
        classes: dict[str, tuple[tuple[str, ...], dict[str, Symbol]]],
        removed: dict[str, str],
        open_modules: frozenset[str] = frozenset(),
        open_classes: frozenset[str] = frozenset(),
    ) -> None:
        self.package = package
        self.version = version
        self.sha256 = sha256
        self.license = license
        self._modules = modules
        self._classes = classes
        self._removed = removed
        # modules left out of the index, or whose __getattr__ can return a value: any name may exist
        self._open = open_modules
        self._open_classes = open_classes
        self._member_cache: dict[str, dict[str, Symbol]] = {}

    @classmethod
    def load(cls, version: str) -> SdkIndex:
        """The committed index of a pinned SDK version, checked against ``PINNED``."""
        return _load_pinned(version)

    @classmethod
    def from_dict(cls, data: dict) -> SdkIndex:
        try:
            if data["format"] != FORMAT:
                raise SdkIndexError(f"unsupported SDK index format {data['format']!r}")
            modules = {
                module["name"]: {entry["name"]: _symbol(entry, module["name"]) for entry in module["names"]}
                for module in data["modules"]
            }
            classes = {
                item["qualname"]: (
                    tuple(item["mro"]),
                    {entry["name"]: _symbol(entry, item["qualname"]) for entry in item["members"]},
                )
                for item in data["classes"]
            }
            removed = {item["name"]: item["hint"] for item in data["removed_v10"]}
            open_modules = frozenset(module["name"] for module in data["modules"] if module.get("open"))
            open_classes = frozenset(item["qualname"] for item in data["classes"] if item.get("open"))
            return cls(
                package=str(data["package"]),
                version=str(data["version"]),
                sha256=str(data["sha256"]),
                license=str(data["license"]),
                modules=modules,
                classes=classes,
                removed=removed,
                open_modules=open_modules,
                open_classes=open_classes,
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise SdkIndexError(f"malformed SDK index: {exc!r}") from exc

    def resolve(self, dotted: str) -> Symbol | None:
        """The symbol a dotted path names, or ``None`` if it does not exist, or is private to a module.

        Paths resolve by attribute access. Where a package attribute hides a submodule
        of the same name (11.3 binds ``wallet = Wallet`` after importing ``.wallet``),
        the path through the submodule, which an import statement takes, resolves too.
        """
        return self._resolve(dotted, submodules_first=False) or self._resolve(
            dotted, submodules_first=True
        )

    def _resolve(self, dotted: str, *, submodules_first: bool) -> Symbol | None:
        parts = dotted.split(".")
        if parts[0] != self.package or not all(parts):
            return None
        current = Symbol(self.package, "module")
        for index, part in enumerate(parts[1:], start=1):
            current = self._step(current, part, submodules_first)
            if current is None:
                return None
            if current.kind == "external":
                rest = parts[index + 1 :]
                return Symbol(dotted, "external", None, ".".join([current.target or "", *rest]))
            if current.kind == "dynamic":
                return Symbol(dotted, "dynamic")
        if current.kind == "class":
            return Symbol(current.qualname, "class", self._init_params(current.qualname))
        return current

    def members(self, class_qualname: str) -> dict[str, Symbol]:
        """The members of a class, inherited and private ones included."""
        return dict(self._members(class_qualname))

    def names(self, module: str) -> tuple[str, ...]:
        """The public names that an import of ``module`` finds in it."""
        return tuple(sorted(filter(_public, self._modules.get(module, ()))))

    def places(self, name: str) -> tuple[str, ...]:
        """The paths of a module, class, function or value that is called ``name``; first where it is defined."""
        found = [module for module in self._modules if module.rpartition(".")[2] == name]
        if _public(name):
            found += [
                f"{module}.{name}" for module, names in self._modules.items()
                if name in names and names[name].kind not in ("external", "module")
            ]
        public = [path for path in found if all(map(_public, path.split(".")))]
        return tuple(sorted(public, key=lambda path: (self.resolve(path).qualname != path, path.count("."), path)))

    def inherits_unknown(self, class_qualname: str) -> bool:
        """Whether a class has a base from outside the package, whose members the index does not know."""
        return class_qualname in self._open_classes

    def is_module(self, dotted: str) -> bool:
        found = self.resolve(dotted)
        return found is not None and found.kind == "module"

    def removed_v10(self) -> dict[str, str]:
        """Names the package marks as removed v10 API, with the SDK's own hint."""
        return dict(self._removed)

    def _step(self, current: Symbol, part: str, submodules_first: bool) -> Symbol | None:
        if current.kind == "module":
            if not _public(part):
                return None
            sub = f"{current.qualname}.{part}"
            if submodules_first and sub in self._modules:
                return Symbol(sub, "module")
            found = self._modules.get(current.qualname, {}).get(part)
            if found is not None:
                return found
            if sub in self._modules:
                return Symbol(sub, "module")
            return Symbol(sub, "dynamic") if current.qualname in self._open else None
        if current.kind == "class":
            owner = current.qualname
        elif current.kind == "attribute":
            owner = current.target
        else:
            owner = None
        if owner is None:
            return None
        return self._members(owner).get(part)

    def _members(self, class_qualname: str) -> dict[str, Symbol]:
        cached = self._member_cache.get(class_qualname)
        if cached is not None:
            return cached
        found: dict[str, Symbol] = {}
        record = self._classes.get(class_qualname)
        if record is not None:
            for qualname in (class_qualname, *record[0]):
                owner = self._classes.get(qualname)
                if owner is None:
                    continue
                for name, symbol in owner[1].items():
                    found.setdefault(name, symbol)
        self._member_cache[class_qualname] = found
        return found

    def _init_params(self, class_qualname: str) -> tuple[Param, ...] | None:
        init = self._members(class_qualname).get("__init__")
        if init is None or init.kind != "method":
            return None
        return init.params


@functools.lru_cache(maxsize=None)
def _load_pinned(version: str) -> SdkIndex:
    pinned = PINNED.get(version)
    if pinned is None:
        raise SdkIndexError(f"bittensor {version} is not a pinned SDK version")
    path = DATA_DIR / f"bittensor-{version}.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SdkIndexError(f"cannot read the bittensor {version} index: {exc}") from exc
    index = SdkIndex.from_dict(data)
    if (index.package, index.version, index.sha256, index.license) != (PACKAGE, version, *pinned):
        raise SdkIndexError(f"{path.name} does not match the pinned bittensor {version} wheel")
    return index


def _symbol(entry: dict, owner: str) -> Symbol:
    kind = entry["kind"]
    ref = entry.get("ref") or f"{owner}.{entry['name']}"
    if kind == "external":
        return Symbol(ref, "external", None, ref)
    params = entry.get("params")
    return Symbol(
        ref,
        kind,
        None
        if params is None
        else tuple(Param(name, _CODE_KINDS[code], bool(default)) for name, code, default in params),
        entry.get("target"),
    )


def _public(name: str) -> bool:
    return not name.startswith("_") or is_dunder(name)


def is_dunder(name: str) -> bool:
    return len(name) > 4 and name.startswith("__") and name.endswith("__")


# --------------------------------------------------------------------------
# Build side
# --------------------------------------------------------------------------


@dataclass
class _Def:
    kind: str  # function | method | property
    params: tuple[Param, ...]


@dataclass
class _Class:
    qualname: str
    module: str
    bases: list[ast.expr]
    members: dict[str, object] = field(default_factory=dict)
    decorators: list[ast.expr] = field(default_factory=list)
    annotated: list[ast.AnnAssign] = field(default_factory=list)  # the fields, where it is a dataclass


@dataclass
class _Import:
    source: str  # absolute module path
    name: str | None  # None: the module itself


@dataclass
class _Value:
    expr: ast.expr | None
    module: str
    owner: str | None = None  # class qualname for class-level and self.x attributes
    alias_ok: bool = True  # False for self.x = <local name>, which is not a module name


@dataclass
class _Module:
    name: str
    is_package: bool
    names: dict[str, object] = field(default_factory=dict)
    stars: list[str] = field(default_factory=list)
    open: bool = False  # left out of the index, or with a __getattr__ that can return a value
    globals_writes: list[int] = field(default_factory=list)  # lines of globals() updates


def build_index(
    wheel: Path,
    *,
    expected_sha256: str,
    license: str,
    exclude: tuple[str, ...] = ("bittensor/cli/",),
) -> dict:
    """Index a pinned bittensor wheel without importing anything from it."""
    payload = Path(wheel).read_bytes()
    digest = hashlib.sha256(payload).hexdigest()
    if digest != expected_sha256:
        raise SdkIndexError(f"{Path(wheel).name} has sha256 {digest}, expected {expected_sha256}")
    try:
        archive = zipfile.ZipFile(io.BytesIO(payload))
    except zipfile.BadZipFile as exc:
        raise SdkIndexError(f"{Path(wheel).name} is not a wheel: {exc}") from exc
    with archive:
        version = _wheel_version(archive)
        modules = _read_modules(archive, exclude)
    if PACKAGE not in modules:
        raise SdkIndexError(f"{Path(wheel).name} has no {PACKAGE}/__init__.py")
    builder = _Builder(modules)
    builder.export_registered_classes()
    return builder.emit(
        version=version,
        sha256=digest,
        license=license,
        removed=_removed_hints(modules[PACKAGE]),
    )


def index_modules(package: str, texts: dict[str, str]) -> SdkIndex:
    """An index of single modules, from their sources; ``package`` names the one that paths start at.

    Names that only a module's ``__getattr__`` knows are absent.
    """
    modules = {}
    for name, text in texts.items():
        module = modules[name] = _Module(name, is_package=False)
        _scan_body(_parse(text, name), module, module.names)
        module.open = False
    data = _Builder(modules).emit(version="", sha256="", license="", removed={})
    return SdkIndex.from_dict({**data, "package": package})


def _wheel_version(archive: zipfile.ZipFile) -> str:
    for name in archive.namelist():
        if name.endswith(".dist-info/METADATA") and name.count("/") == 1:
            text = archive.read(name).decode("utf-8", "replace")
            for line in text.splitlines():
                if not line.strip():
                    break
                if line.startswith("Version:"):
                    return line.split(":", 1)[1].strip()
    raise SdkIndexError("the wheel has no dist-info METADATA with a Version")


def _read_modules(archive: zipfile.ZipFile, exclude: tuple[str, ...]) -> dict[str, _Module]:
    sources: dict[str, dict[str, str]] = {}
    packages: set[str] = set()
    for name in sorted(archive.namelist()):
        if not name.startswith(PACKAGE + "/") or name.startswith(exclude):
            continue
        if name.endswith(".pyi"):
            suffix = ".pyi"
        elif name.endswith(".py"):
            suffix = ".py"
        else:
            continue
        parts = name[: -len(suffix)].split("/")
        is_package = parts[-1] == "__init__"
        if is_package:
            parts = parts[:-1]
        if not all(part.isidentifier() for part in parts):
            continue
        dotted = ".".join(parts)
        if is_package:
            packages.add(dotted)
        sources.setdefault(dotted, {})[suffix] = archive.read(name).decode("utf-8")
        # Directories without __init__.py are namespace packages.
        for end in range(1, len(parts)):
            packages.add(".".join(parts[:end]))
            sources.setdefault(".".join(parts[:end]), {})
    modules: dict[str, _Module] = {}
    for dotted, texts in sources.items():
        module = _Module(dotted, dotted in packages)
        if ".py" in texts:
            _scan_body(_parse(texts[".py"], dotted), module, module.names)
        if ".pyi" in texts:
            stub: dict[str, object] = {}
            _scan_body(_parse(texts[".pyi"], dotted), module, stub)
            _merge_stub(module.names, stub)
        modules[dotted] = module
    for prefix in exclude:
        if any(name.startswith(prefix) for name in archive.namelist()):
            dotted = prefix.strip("/").replace("/", ".")
            modules[dotted] = _Module(dotted, is_package=True, open=True)
    return modules


def _parse(text: str, dotted: str) -> list[ast.stmt]:
    try:
        return ast.parse(text, filename=dotted).body
    except SyntaxError as exc:
        raise SdkIndexError(f"cannot parse {dotted}: {exc}") from exc


def _merge_stub(names: dict[str, object], stub: dict[str, object]) -> None:
    """``.pyi`` signatures override the ``.py``; names from both are kept."""
    for key, binding in stub.items():
        current = names.get(key)
        if isinstance(binding, _Class) and isinstance(current, _Class):
            for member_key, member in binding.members.items():
                if isinstance(member, _Def) or member_key not in current.members:
                    current.members[member_key] = member
            if binding.bases:
                current.bases = binding.bases
        elif isinstance(binding, (_Def, _Class)) or key not in names:
            names[key] = binding


def _scan_body(body: list[ast.stmt], module: _Module, names: dict[str, object]) -> None:
    for stmt in body:
        if _writes_globals(stmt):
            module.globals_writes.append(stmt.lineno)
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            names[stmt.name] = _Def("function", _params(stmt.args, drop_first=False))
            if stmt.name == "__getattr__" and _returns_value(stmt):
                module.open = True
        elif isinstance(stmt, ast.ClassDef):
            names[stmt.name] = _parse_class(stmt, module.name)
        elif isinstance(stmt, ast.Import):
            for alias in stmt.names:
                if alias.asname:
                    names[alias.asname] = _Import(alias.name, None)
                else:
                    head = alias.name.split(".")[0]
                    names[head] = _Import(head, None)
        elif isinstance(stmt, ast.ImportFrom):
            source = _absolute(module, stmt.module, stmt.level)
            for alias in stmt.names:
                if alias.name == "*":
                    module.stars.append(source)
                else:
                    names[alias.asname or alias.name] = _Import(source, alias.name)
        elif isinstance(stmt, ast.Assign):
            for target, value in (pair for whole in stmt.targets for pair in unpacked(whole, stmt.value)):
                if isinstance(target, ast.Name):
                    names[target.id] = _Value(value, module.name)
        elif isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
            names[stmt.target.id] = _Value(stmt.value, module.name)
        elif isinstance(stmt, ast.If):
            # Either branch may run; the main branch wins a conflict.
            _scan_body(stmt.orelse, module, names)
            _scan_body(stmt.body, module, names)
        elif isinstance(stmt, (ast.Try, ast.TryStar)):
            # Fallbacks first, so the import that succeeds wins a conflict.
            for handler in stmt.handlers:
                _scan_body(handler.body, module, names)
            _scan_body(stmt.body, module, names)
            _scan_body(stmt.orelse, module, names)
            _scan_body(stmt.finalbody, module, names)


def _writes_globals(stmt: ast.stmt) -> bool:
    """``globals().update(...)`` or ``globals()[...] = ...`` at module level."""

    def is_globals(node: ast.AST) -> bool:
        return isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "globals"

    if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
        func = stmt.value.func
        return isinstance(func, ast.Attribute) and func.attr == "update" and is_globals(func.value)
    if isinstance(stmt, (ast.Assign, ast.AugAssign)):
        targets = stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]
        return any(isinstance(t, ast.Subscript) and is_globals(t.value) for t in targets)
    return False


def _returns_value(func: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """Whether a function can return a value, not counting nested functions."""
    stack: list[ast.AST] = list(func.body)
    while stack:
        node = stack.pop()
        if isinstance(node, ast.Return) and node.value is not None:
            return True
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            continue
        stack.extend(ast.iter_child_nodes(node))
    return False


def _absolute(module: _Module, name: str | None, level: int) -> str:
    if level == 0:
        return name or ""
    parts = module.name.split(".")
    if not module.is_package:
        parts = parts[:-1]
    if level > 1:
        parts = parts[: len(parts) - (level - 1)]
    base = ".".join(parts)
    return f"{base}.{name}" if name else base


def _parse_class(node: ast.ClassDef, module: str) -> _Class:
    cls = _Class(f"{module}.{node.name}", module, list(node.bases), decorators=list(node.decorator_list))
    for stmt in node.body:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            decorators = [_dotted(d.func if isinstance(d, ast.Call) else d) for d in stmt.decorator_list]
            names = {d for d in decorators if d}
            if any(d.endswith((".setter", ".deleter")) for d in names):
                continue
            last = {d.rsplit(".", 1)[-1] for d in names}
            if last & _PROPERTY_DECORATORS:
                cls.members[stmt.name] = _Def("property", ())
            else:
                cls.members[stmt.name] = _Def(
                    "method", _params(stmt.args, drop_first="staticmethod" not in last)
                )
            if stmt.name == "__init__":
                _collect_self_attributes(stmt, cls)
        elif isinstance(stmt, ast.Assign):
            for target, value in (pair for whole in stmt.targets for pair in unpacked(whole, stmt.value)):
                if isinstance(target, ast.Name):
                    cls.members[target.id] = _Value(value, module, cls.qualname)
        elif isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
            cls.members[stmt.target.id] = _Value(stmt.value, module, cls.qualname)
            cls.annotated.append(stmt)
    return cls


def _flags(decorator: ast.expr) -> dict[str, bool]:
    """The arguments of ``@dataclass(...)`` or ``field(...)`` that are written as True or False."""
    keywords = decorator.keywords if isinstance(decorator, ast.Call) else []
    return {
        keyword.arg: keyword.value.value
        for keyword in keywords
        if keyword.arg and isinstance(keyword.value, ast.Constant) and isinstance(keyword.value.value, bool)
    }


def _collect_self_attributes(init: ast.FunctionDef | ast.AsyncFunctionDef, cls: _Class) -> None:
    positional = init.args.posonlyargs + init.args.args
    if not positional:
        return
    self_name = positional[0].arg
    for node in ast.walk(init):
        if isinstance(node, ast.Assign):
            targets, value = node.targets, node.value
        elif isinstance(node, ast.AnnAssign):
            targets, value = [node.target], node.value
        else:
            continue
        for target, value in (pair for whole in targets for pair in unpacked(whole, value)):
            if not (
                isinstance(target, ast.Attribute)
                and isinstance(target.value, ast.Name)
                and target.value.id == self_name
            ):
                continue
            current = cls.members.get(target.attr)
            if isinstance(current, _Def):
                continue
            if (
                isinstance(current, _Value)
                and isinstance(current.expr, ast.Call)
                and not isinstance(value, ast.Call)
            ):
                continue
            cls.members[target.attr] = _Value(value, cls.module, cls.qualname, alias_ok=False)


def unpacked(target: ast.expr, value: ast.expr | None) -> Iterator[tuple[ast.expr, ast.expr | None]]:
    """``self.a, (self.b, *self.c) = ...`` assigns a, b and c; pair values where the shapes match."""
    if isinstance(target, ast.Starred):
        yield from unpacked(target.value, None)
    elif isinstance(target, (ast.Tuple, ast.List)):
        values: list[ast.expr | None] = [None] * len(target.elts)
        if (
            isinstance(value, (ast.Tuple, ast.List))
            and len(value.elts) == len(target.elts)
            and not any(isinstance(item, ast.Starred) for item in (*target.elts, *value.elts))
        ):
            values = list(value.elts)
        for item, item_value in zip(target.elts, values):
            yield from unpacked(item, item_value)
    else:
        yield target, value


def _params(args: ast.arguments, *, drop_first: bool) -> tuple[Param, ...]:
    positional = [(arg, "positional_only") for arg in args.posonlyargs]
    positional += [(arg, "positional_or_keyword") for arg in args.args]
    first_default = len(positional) - len(args.defaults)
    found = [
        Param(arg.arg, kind, index >= first_default)
        for index, (arg, kind) in enumerate(positional)
    ]
    if args.vararg is not None:
        found.append(Param(args.vararg.arg, "var_positional", False))
    for arg, default in zip(args.kwonlyargs, args.kw_defaults):
        found.append(Param(arg.arg, "keyword_only", default is not None))
    if args.kwarg is not None:
        found.append(Param(args.kwarg.arg, "var_keyword", False))
    if drop_first and positional:
        found = found[1:]
    return tuple(found)


def _dotted(node: ast.expr) -> str | None:
    parts = _dotted_parts(node)
    return ".".join(parts) if parts else None


def _dotted_parts(node: ast.expr) -> list[str] | None:
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return None
    parts.append(node.id)
    return parts[::-1]


def class_of(symbol: Symbol | None) -> str | None:
    """The class that a symbol's members come from."""
    if symbol is None:
        return None
    if symbol.kind == "class":
        return symbol.qualname
    if symbol.kind == "attribute":
        return symbol.target
    return None


class _Builder:
    def __init__(self, modules: dict[str, _Module]) -> None:
        self.modules = modules
        self.classes: dict[str, _Class] = {}
        for module in modules.values():
            for binding in module.names.values():
                if isinstance(binding, _Class):
                    self.classes[binding.qualname] = binding
        self._mro_cache: dict[str, tuple[str, ...]] = {}
        self._expanded: set[str] = set()
        for name in sorted(modules):
            self._expand_stars(name, set())
        for qualname, cls in self.classes.items():
            if "__init__" not in cls.members and (self._dataclass(cls) or {}).get("init", False):
                cls.members["__init__"] = _Def("method", self._constructor(qualname))

    # dataclasses --------------------------------------------------------

    def _dataclass(self, cls: _Class) -> dict[str, bool] | None:
        """How ``@dataclass`` is told to treat the class, or None where it does not stand there."""
        for decorator in cls.decorators:
            if self._names(decorator, cls.module) == "dataclasses.dataclass":
                return {"init": True, "kw_only": False, **_flags(decorator)}
        return None

    def _constructor(self, qualname: str) -> tuple[Param, ...]:
        """The parameters of the ``__init__`` that Python makes for a dataclass."""
        fields: dict[str, Param | None] = {}
        for owner in reversed(self.mro(qualname)):
            fields.update(self._fields(self.classes[owner]))
        params = [param for param in fields.values() if param is not None]
        return tuple(sorted(params, key=lambda param: param.kind == "keyword_only"))

    def _fields(self, cls: _Class) -> dict[str, Param | None]:
        """What the constructor takes for each field that a dataclass declares; None: nothing."""
        options = self._dataclass(cls)
        if options is None:
            return {}
        fields: dict[str, Param | None] = {}
        named = options["kw_only"]
        for stmt in cls.annotated:
            annotation = stmt.annotation.value if isinstance(stmt.annotation, ast.Subscript) else stmt.annotation
            kind = (_dotted_parts(annotation) or [""])[-1]
            if kind == "KW_ONLY":
                named = True
                continue
            value, how, has_default = stmt.value, {"init": True, "kw_only": named}, stmt.value is not None
            if isinstance(value, ast.Call) and (_dotted_parts(value.func) or [""])[-1] == "field":
                how.update(_flags(value))
                has_default = any(keyword.arg in ("default", "default_factory") for keyword in value.keywords)
            taken = Param(stmt.target.id, "keyword_only" if how["kw_only"] else "positional_or_keyword", has_default)
            fields[stmt.target.id] = taken if how["init"] and kind != "ClassVar" else None
        return fields

    # star imports -------------------------------------------------------

    def _expand_stars(self, name: str, active: set[str]) -> None:
        module = self.modules.get(name)
        if module is None or name in self._expanded or name in active:
            return
        active.add(name)
        for source in module.stars:
            self._expand_stars(source, active)
            for exported in self._exports(source):
                module.names.setdefault(exported, _Import(source, exported))
        active.discard(name)
        self._expanded.add(name)

    def _exports(self, name: str) -> list[str]:
        module = self.modules.get(name)
        if module is None:
            return []
        declared = module.names.get("__all__")
        if isinstance(declared, _Value) and isinstance(declared.expr, (ast.List, ast.Tuple)):
            return [
                item.value
                for item in declared.expr.elts
                if isinstance(item, ast.Constant) and isinstance(item.value, str)
            ]
        return [key for key in module.names if not key.startswith("_")]

    def export_registered_classes(self) -> None:
        """Model each module's globals() writes, or refuse to index the wheel."""
        for name in sorted(self.modules):
            module = self.modules[name]
            if not module.globals_writes:
                continue
            decorator = _GLOBALS_EXPORTS.get(name)
            if decorator is None:
                raise SdkIndexError(
                    f"{name} writes to globals() at line {module.globals_writes[0]}; "
                    "the index cannot see those names (add a rule to _GLOBALS_EXPORTS)"
                )
            for qualname in sorted(self.classes):
                cls = self.classes[qualname]
                if any(self._names(d, cls.module) == decorator for d in cls.decorators):
                    module.names.setdefault(qualname.rsplit(".", 1)[1], cls)

    def _names(self, decorator: ast.expr, module: str) -> str | None:
        node = decorator.func if isinstance(decorator, ast.Call) else decorator
        found = self.expr(node, module, None, frozenset())
        return None if found is None else found.qualname

    # resolution ---------------------------------------------------------

    def binding(self, module: str, name: str, seen: frozenset) -> Symbol | None:
        key = ("binding", module, name)
        if key in seen:
            return None
        found = self.modules[module].names.get(name) if module in self.modules else None
        if found is None:
            sub = f"{module}.{name}"
            return Symbol(sub, "module") if sub in self.modules else None
        return self.ref(found, module, name, None, seen | {key})

    def member(self, class_qualname: str, name: str, seen: frozenset) -> Symbol | None:
        for qualname in self.mro(class_qualname):
            cls = self.classes[qualname]
            found = cls.members.get(name)
            if found is None:
                continue
            key = ("member", qualname, name)
            if key in seen:
                return None
            return self.ref(found, cls.module, name, qualname, seen | {key})
        return None

    def ref(
        self, binding: object, module: str, name: str, owner: str | None, seen: frozenset
    ) -> Symbol | None:
        qualname = f"{owner or module}.{name}"
        if isinstance(binding, _Def):
            return Symbol(qualname, binding.kind, None if binding.kind == "property" else binding.params)
        if isinstance(binding, _Class):
            return Symbol(binding.qualname, "class")
        if isinstance(binding, _Import):
            dotted = binding.source if binding.name is None else f"{binding.source}.{binding.name}"
            if binding.source not in self.modules and not f"{binding.source}.".startswith(PACKAGE + "."):
                return Symbol(dotted, "external", None, dotted)
            if binding.name is None:
                return Symbol(binding.source, "module") if binding.source in self.modules else None
            # ``from . import tools`` inside the package binds the submodule:
            # the package's own name for it is this very import.
            sub = f"{binding.source}.{binding.name}"
            source = self.modules.get(binding.source)
            bound = source.names.get(binding.name) if source is not None else None
            if sub in self.modules and (bound is None or bound is binding):
                return Symbol(sub, "module")
            return self.binding(binding.source, binding.name, seen)
        if isinstance(binding, _Value):
            return self.value(binding, qualname, seen)
        return None

    def value(self, value: _Value, qualname: str, seen: frozenset) -> Symbol:
        expr = value.expr
        if value.alias_ok and isinstance(expr, (ast.Name, ast.Attribute)):
            aliased = self.expr(expr, value.module, value.owner, seen)
            if aliased is not None:
                return aliased
        target = None
        if isinstance(expr, ast.Call):
            callee = self.expr(expr.func, value.module, value.owner, seen)
            if callee is not None and callee.kind == "class":
                target = callee.qualname
                if target in _PROXY_CLASSES:
                    inner = self.expr(expr.args[0], value.module, value.owner, seen) if expr.args else None
                    target = class_of(inner)
        return Symbol(qualname, "attribute", None, target)

    def expr(self, node: ast.expr, module: str, owner: str | None, seen: frozenset) -> Symbol | None:
        parts = _dotted_parts(node)
        if not parts:
            return None
        if owner is not None and parts[0] in ("self", "cls"):
            current: Symbol | None = Symbol(owner, "class")
        else:
            current = self.binding(module, parts[0], seen)
        for part in parts[1:]:
            if current is None:
                return None
            current = self.step(current, part, seen)
        return current

    def step(self, current: Symbol, part: str, seen: frozenset) -> Symbol | None:
        if current.kind == "module":
            return self.binding(current.qualname, part, seen)
        if current.kind == "external":
            return Symbol(f"{current.qualname}.{part}", "external", None, f"{current.target}.{part}")
        owner = class_of(current)
        return None if owner is None else self.member(owner, part, seen)

    def mro(self, qualname: str) -> tuple[str, ...]:
        cached = self._mro_cache.get(qualname)
        if cached is not None:
            return cached
        cls = self.classes.get(qualname)
        if cls is None:
            return ()
        self._mro_cache[qualname] = (qualname,)  # cycle guard while bases resolve
        order = [qualname]
        for _base, found in self.bases(cls):
            if found is not None and found.kind == "class":
                order.extend(q for q in self.mro(found.qualname) if q not in order)
        self._mro_cache[qualname] = tuple(order)
        return self._mro_cache[qualname]

    def bases(self, cls: _Class) -> list[tuple[ast.expr, Symbol | None]]:
        """Each base as written, without its ``[...]``, and what it is."""
        bases = [base.value if isinstance(base, ast.Subscript) else base for base in cls.bases]
        return [(base, self.expr(base, cls.module, None, frozenset())) for base in bases]

    def inherits_unknown(self, qualname: str) -> bool:
        return any(
            (found is None or found.kind != "class") and (_dotted_parts(base) or [""])[-1] not in _BARE_BASES
            for owner in self.mro(qualname)
            for base, found in self.bases(self.classes[owner])
        )

    # output -------------------------------------------------------------

    def emit(self, *, version: str, sha256: str, license: str, removed: dict[str, str]) -> dict:
        modules = []
        for name in sorted(self.modules):
            entries = [
                _entry(key, self.binding(name, key, frozenset()), f"{name}.{key}")
                for key in sorted(self.modules[name].names)
                if _public(key)
            ]
            record: dict = {"name": name, "names": entries}
            if self.modules[name].open:
                record["open"] = True
            modules.append(record)
        classes = []
        for qualname in sorted(self.classes):
            cls = self.classes[qualname]
            members = [
                _entry(
                    key,
                    self.ref(cls.members[key], cls.module, key, qualname, frozenset()),
                    f"{qualname}.{key}",
                )
                for key in sorted(cls.members)
            ]
            record = {"qualname": qualname, "mro": list(self.mro(qualname)[1:]), "members": members}
            if self.inherits_unknown(qualname):
                record["open"] = True
            classes.append(record)
        return {
            "format": FORMAT,
            "package": PACKAGE,
            "version": version,
            "sha256": sha256,
            "license": license,
            "modules": modules,
            "classes": classes,
            "removed_v10": [{"name": key, "hint": hint} for key, hint in removed.items()],
        }


def _entry(name: str, symbol: Symbol | None, path: str) -> dict:
    # A name bound to something the index cannot follow (an excluded module,
    # a runtime-built object) still exists: keep it as a plain attribute.
    if symbol is None:
        symbol = Symbol(path, "attribute")
    entry: dict = {"name": name, "kind": symbol.kind}
    ref = symbol.target if symbol.kind == "external" else symbol.qualname
    if ref != path:  # it comes from elsewhere
        entry["ref"] = ref
    if symbol.kind in ("function", "method") and symbol.params is not None:
        entry["params"] = [
            [param.name, _KIND_CODES[param.kind], int(param.has_default)] for param in symbol.params
        ]
    if symbol.kind == "attribute" and symbol.target is not None:
        entry["target"] = symbol.target
    return entry


def _removed_hints(package: _Module) -> dict[str, str]:
    binding = package.names.get("_REMOVED_V10_HINTS")
    if binding is None:
        return {}
    if not isinstance(binding, _Value) or not isinstance(binding.expr, ast.Dict):
        raise SdkIndexError("_REMOVED_V10_HINTS is not a dict literal")
    hints: dict[str, str] = {}
    for key, value in zip(binding.expr.keys, binding.expr.values):
        if not (isinstance(key, ast.Constant) and isinstance(key.value, str)):
            raise SdkIndexError("_REMOVED_V10_HINTS has a key that is not a string")
        hints[key.value] = _string_constant(package, value)
    return hints


def _string_constant(module: _Module, node: ast.expr) -> str:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Name):
        bound = module.names.get(node.id)
        if (
            isinstance(bound, _Value)
            and isinstance(bound.expr, ast.Constant)
            and isinstance(bound.expr.value, str)
        ):
            return bound.expr.value
    raise SdkIndexError(f"cannot read a removed-API hint at line {getattr(node, 'lineno', '?')}")


# --------------------------------------------------------------------------
# Command line
# --------------------------------------------------------------------------


def dumps(data: dict) -> str:
    """One record per line: under the auditor's 1 MB file limit, still diffable."""
    lists = ("modules", "classes", "removed_v10")
    lines = ["{"]
    for key, value in data.items():
        if key not in lists:
            lines.append(f" {json.dumps(key)}: {json.dumps(value)},")
    for position, key in enumerate(lists):
        items = data[key]
        lines.append(f" {json.dumps(key)}: [")
        for index, item in enumerate(items):
            comma = "," if index < len(items) - 1 else ""
            lines.append("  " + json.dumps(item, separators=(",", ":")) + comma)
        lines.append(" ]" + ("," if position < len(lists) - 1 else ""))
    lines.append("}")
    return "\n".join(lines) + "\n"


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:  # type: ignore[override]
        raise SdkIndexError(message)


def main(argv: list[str] | None = None) -> int:
    parser = _Parser(
        prog="python3 -m auditor.migrate.sdkindex",
        description="Index a pinned bittensor wheel (nothing in it is imported or run).",
    )
    parser.add_argument("wheel", type=Path)
    parser.add_argument("--version", required=True, help="pinned SDK version, e.g. 11.3.16")
    parser.add_argument("--out", required=True, type=Path)
    try:
        args = parser.parse_args(argv)
        pinned = PINNED.get(args.version)
        if pinned is None:
            raise SdkIndexError(
                f"bittensor {args.version} is not pinned (pinned: {', '.join(PINNED)})"
            )
        data = build_index(args.wheel, expected_sha256=pinned[0], license=pinned[1])
        if data["version"] != args.version:
            raise SdkIndexError(f"the wheel is bittensor {data['version']}, not {args.version}")
    except (SdkIndexError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 3
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(dumps(data), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
