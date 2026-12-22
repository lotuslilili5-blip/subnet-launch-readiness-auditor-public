"""Find Bittensor-10-only usage in a repository, tiered against the rule catalogue.

Target files are parsed with ``ast``; nothing in them is imported or run. Any
Python file can be listed as unparseable, but only files that import bittensor
(or the bittensor_wallet package it replaces) are analysed. Inside them the
scanner resolves bittensor aliases, tracks Subtensor and Metagraph objects, and
checks each reference against the pinned 11.1.0 index.
"""

from __future__ import annotations

import ast
import re
import warnings
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

from ..files import Repo, load_repo, posix
from ..model import Evidence, evidence
from ..secrets import safe_snippet
from .deps import V10, V11, DependencyPin, LockedVersion, admits, find_locks, find_pins
from .rules import (
    CHANGED_MEMBERS,
    LOG_LEVEL_MERGE,
    LOG_METHODS,
    LOG_STD_KWARGS,
    METAGRAPH_ATTRS,
    METAGRAPH_CTORS,
    METAGRAPH_REFS,
    MOVED_SYMBOLS,
    MethodMap,
    NEURON_TARGETS,
    REMOVED_RULES,
    RULES,
    SUBTENSOR_CTORS,
    SUBTENSOR_METHODS,
    SUPERSEDED_PACKAGES,
    WALLET_PACKAGE,
    WALLET_SYMBOLS,
    module_advice,
    wallet_entry,
)
from .sdkindex import Param, SdkIndex, Symbol

PACKAGE = "bittensor"

_LINE_BREAK = re.compile(r"\r\n|\r|\n")  # the line breaks Python's tokenizer counts
_TEST_DIRS = frozenset({"tests", "test", "testing"})
_OLD_PACKAGES = frozenset({"core", "utils"})
_ASYNC_CTORS = frozenset(path for path in SUBTENSOR_CTORS if "async" in path.lower())
_OBJECT_NAMES = frozenset({"subtensor", "metagraph"})
# bittensor's argparse integration on classes that still exist in 11.1.0
_CONFIG_MEMBERS = frozenset({"add_args", "add_defaults", "check_config", "config", "help"})
# a `subtensor` or `metagraph` reached through one of these is a settings namespace
_CONFIG_NAMES = frozenset(
    {"args", "cfg", "conf", "config", "defaults", "hparams", "namespace", "options", "opts",
     "params", "parser", "settings"}
)
_DYNAMIC_ATTRS = frozenset({"getattr", "hasattr", "setattr", "delattr"})
_DYNAMIC_IMPORTS = frozenset({"import_module", "__import__"})
_SIGNATURE_KINDS = frozenset({"class", "function"})
_MEMBER_CALL_KINDS = frozenset({"class", "function", "method"})
_LOG_IMPORT = "import logging; logger = logging.getLogger(__name__)"
# 11.1 only: bittensor 11.3 changed http_auth.verify, which then refuses every request
# the generated 11.1 server checks unless the server configures each sender's scheme.
DEP_SPEC = ">=11.1,<11.2"
DEP_TARGET = f"bittensor{DEP_SPEC}"


@dataclass(frozen=True)
class Finding:
    """One place in the target to change for bittensor 11.1.0.

    ``line``/``end_line`` are 1-based and ``col``/``end_col`` are the UTF-8 byte
    offsets ``ast`` reports. The span is the whole call when the reference is
    called, the imported name for an import, the requirement line for a
    dependency pin, and the reference itself otherwise. ``code`` is the redacted
    source line where the span starts. ``v11_ref`` is the dotted 11.1.0 name the
    change points at (it resolves in the 11.1.0 index), when there is one.
    """

    rule: str
    tier: str
    path: str
    line: int
    col: int
    end_line: int
    end_col: int
    code: str
    message: str
    suggestion: str
    confidence: str  # "certain", or "name" when the object is known only by its name
    in_tests: bool
    v11_ref: str | None = None


@dataclass(frozen=True)
class ScanResult:
    target: str
    sdk_from: str
    sdk_to: str
    files_scanned: int
    findings: tuple[Finding, ...]
    unparseable: tuple[Evidence, ...]
    skipped: tuple[str, ...]
    dependencies: tuple[DependencyPin, ...]
    # references that resolve into a native extension, whose members cannot be checked
    unchecked: tuple[Evidence, ...] = ()

    def count(self, tier: str) -> int:
        return sum(1 for finding in self.findings if finding.tier == tier)

    def files_with_findings(self) -> int:
        return len({finding.path for finding in self.findings})

    @property
    def exit_code(self) -> int:
        return 1 if self.findings else 0


@dataclass(frozen=True)
class SourceScan:
    """One file's findings, why it could not be analysed, whether it imports bittensor,
    and its references into native code that cannot be checked."""

    findings: tuple[Finding, ...]
    problem: Evidence | None
    imports_sdk: bool
    unchecked: tuple[Evidence, ...] = ()


def load_sdk(v10: SdkIndex | None = None, v11: SdkIndex | None = None) -> Sdk:
    return Sdk(v10 or SdkIndex.load(V10), v11 or SdkIndex.load(V11))


def scan_source(sdk: Sdk, rel: str, text: str) -> SourceScan:
    """Scan one file's text; findings are deduplicated by position and sorted."""
    found, problem, imports, native = _scan_file(sdk, rel, text)
    unique: dict[tuple[str, int, int], Finding] = {}
    for finding in found:
        unique.setdefault((finding.rule, finding.line, finding.col), finding)
    ordered = sorted(unique.values(), key=lambda f: (f.line, f.col, f.rule))
    unchecked = sorted(set(native), key=lambda item: (item.line, item.message))
    return SourceScan(tuple(ordered), problem, imports, tuple(unchecked))


def scan_repo(
    path: Path, *, v10: SdkIndex | None = None, v11: SdkIndex | None = None
) -> ScanResult:
    sdk = load_sdk(v10, v11)
    loaded = load_repo(path)
    vendored = _vendored_copies(loaded)
    repo = Repo(
        root=loaded.root,
        files=tuple(rel for rel in loaded.files if not any(d in rel.parents for d in vendored)),
    )
    findings: list[Finding] = []
    unparseable: list[Evidence] = []
    unchecked: list[Evidence] = []
    scanned = 0
    imports_sdk = False
    for rel in repo.py_files():
        text = repo.text(rel)
        if text is None:
            unparseable.append(evidence(posix(rel), 0, "not read: over 1 MB, binary or unreadable"))
            continue
        scanned += 1
        scanned_file = scan_source(sdk, posix(rel), text)
        findings.extend(scanned_file.findings)
        unchecked.extend(scanned_file.unchecked)
        imports_sdk = imports_sdk or scanned_file.imports_sdk
        if scanned_file.problem is not None:
            unparseable.append(scanned_file.problem)
    pins = find_pins(repo)
    uses_sdk = imports_sdk or bool(pins)
    if not uses_sdk:  # bittensor-wallet without bittensor: nothing moves to 11
        findings = [finding for finding in findings if finding.rule != "B-WALLET"]
    findings.extend(_dependency_findings(repo, pins, code_findings=bool(findings)))
    if uses_sdk:
        findings.extend(_superseded_findings(repo))
        findings.extend(_lock_findings(repo, vendored))
    unique: dict[tuple[str, str, int, int], Finding] = {}
    for finding in findings:
        unique.setdefault((finding.rule, finding.path, finding.line, finding.col), finding)
    ordered = sorted(unique.values(), key=lambda f: (f.path, f.line, f.col, f.rule))
    return ScanResult(
        target=str(path),
        sdk_from=sdk.v10.version,
        sdk_to=sdk.v11.version,
        files_scanned=scanned,
        findings=tuple(ordered),
        unparseable=tuple(unparseable),
        skipped=tuple(posix(directory) for directory in vendored),
        dependencies=pins,
        unchecked=tuple(unchecked),
    )


# --------------------------------------------------------------------------
# repository level
# --------------------------------------------------------------------------


def _vendored_copies(repo: Repo) -> tuple[Path, ...]:
    """Directories holding a checked-in copy of the bittensor package."""
    found = {rel.parent for rel in repo.files if rel.name == "__init__.py" and rel.parent.name == PACKAGE}
    outermost = [d for d in found if not any(other in d.parents for other in found)]
    return tuple(sorted(outermost, key=posix))


def _dependency_findings(
    repo: Repo, pins: tuple[DependencyPin, ...], *, code_findings: bool
) -> list[Finding]:
    found: list[Finding] = []
    for pin in pins:
        requirement = f"bittensor{pin.spec}" if pin.spec else "An unpinned bittensor requirement"
        if pin.admits_v11 is False:
            rule = "A-DEP-PIN"
            message = f"{requirement} excludes bittensor {V11}."
            suggestion = DEP_TARGET
        elif pin.admits_v11 is True and pin.admits_v10 is not False and code_findings:
            # a pin that already excludes 10 has chosen 11: its findings are breakages
            rule = "B-DEP-OPEN"
            message = (
                f"{requirement} admits bittensor {V11}, but the code still uses "
                "bittensor-10-only API."
            )
            suggestion = RULES[rule].suggestion
        else:
            continue
        found.append(_requirement_finding(repo, pin, rule, message, suggestion))
    return found



def _lock_findings(repo: Repo, skipped: tuple[Path, ...]) -> list[Finding]:
    """One finding per lock file that locks bittensor outside the target range."""
    stale: dict[str, list[LockedVersion]] = {}
    for lock in find_locks(repo):
        if not any(directory in Path(lock.path).parents for directory in skipped):
            if admits(DEP_SPEC, lock.version) is False:
                stale.setdefault(lock.path, []).append(lock)
    found: list[Finding] = []
    for path, locks in stale.items():
        first = locks[0]
        versions = ", ".join(dict.fromkeys(lock.version for lock in locks))
        found.append(
            Finding(
                rule="B-DEP-LOCK",
                tier=RULES["B-DEP-LOCK"].tier,
                path=path,
                line=first.line,
                col=0,
                end_line=first.line,
                end_col=len(first.raw.encode("utf-8")),
                code=safe_snippet(first.raw.strip()),
                message=_redact(f"This lock file locks bittensor {versions}; installs that use it keep that version."),
                suggestion=f"Regenerate it once the bittensor pin is {DEP_TARGET}: {first.regenerate}.",
                confidence="certain",
                in_tests=_in_tests(path),
            )
        )
    return found

def _superseded_findings(repo: Repo) -> list[Finding]:
    """Requirements on packages that bittensor 11 supersedes (bittensor-wallet, bittensor-cli)."""
    rule = "B-DEP-SUPERSEDED"
    return [
        _requirement_finding(repo, pin, rule, f"{pin.raw} is superseded: {why}", RULES[rule].suggestion)
        for package, why in SUPERSEDED_PACKAGES.items()
        for pin in find_pins(repo, name=package)
    ]


def _requirement_finding(
    repo: Repo, pin: DependencyPin, rule: str, message: str, suggestion: str
) -> Finding:
    lines = _LINE_BREAK.split((repo.text(Path(pin.path)) or "").lstrip("\ufeff"))
    source = lines[pin.line - 1] if 0 < pin.line <= len(lines) else ""
    return Finding(
        rule=rule,
        tier=RULES[rule].tier,
        path=pin.path,
        line=pin.line,
        col=0,
        end_line=pin.line,
        end_col=len(source.encode("utf-8")),
        code=pin.raw,
        message=_redact(message),
        suggestion=suggestion,
        confidence="certain",
        in_tests=_in_tests(pin.path),
    )


def _scan_file(
    sdk: Sdk, rel: str, text: str
) -> tuple[list[Finding], Evidence | None, bool, list[Evidence]]:
    """The file's findings, why it could not be analysed, whether it imports bittensor,
    and its unchecked native references."""
    if text.startswith("\ufeff"):
        text = text[1:]
    try:
        with warnings.catch_warnings():
            # invalid escapes and the like in the target are not ours to report
            warnings.simplefilter("ignore")
            tree = ast.parse(text, filename=rel)
    except SyntaxError as exc:
        return [], evidence(rel, exc.lineno or 0, f"cannot parse: {safe_snippet(str(exc.msg))}"), False, []
    except (ValueError, RecursionError, MemoryError) as exc:
        return [], evidence(rel, 0, f"cannot parse: {type(exc).__name__}"), False, []
    scan = _FileScan(sdk, rel, text, tree)
    try:
        return scan.run(), None, scan.imports_bittensor, scan.unchecked
    except RecursionError:
        return [], evidence(rel, 0, "too deeply nested to analyse"), scan.imports_bittensor, []


# --------------------------------------------------------------------------
# SDK questions, cached per scan
# --------------------------------------------------------------------------


class Sdk:
    def __init__(self, v10: SdkIndex, v11: SdkIndex) -> None:
        self.v10 = v10
        self.v11 = v11
        self.removed = v11.removed_v10()
        self._removed_ids: dict[str, str] = {}
        for name in sorted(self.removed):
            symbol = v10.resolve(f"{PACKAGE}.{name}")
            if symbol is not None:
                self._removed_ids.setdefault(_identity(symbol), name)
        self._moved_ids: dict[str, str] = {}
        for key in MOVED_SYMBOLS:
            symbol = v10.resolve(key)
            if symbol is not None:
                self._moved_ids.setdefault(_identity(symbol), key)
        self._cache: dict[tuple[int, str], Symbol | None] = {}

    def r10(self, dotted: str) -> Symbol | None:
        return self._resolve(10, dotted)

    def r11(self, dotted: str) -> Symbol | None:
        return self._resolve(11, dotted)

    def _resolve(self, version: int, dotted: str) -> Symbol | None:
        key = (version, dotted)
        if key not in self._cache:
            index = self.v10 if version == 10 else self.v11
            self._cache[key] = index.resolve(dotted)
        return self._cache[key]

    def removed_head(self, parts: list[str]) -> tuple[str, int] | None:
        """The removed v10 name a path starts with, and how many parts name it."""
        if len(parts) < 2:
            return None
        head = parts[1]
        if head in self.removed and self.r11(f"{PACKAGE}.{head}") is None:
            return head, 2
        if head in _OLD_PACKAGES:
            for size in range(len(parts), 2, -1):
                symbol = self.r10(".".join(parts[:size]))
                if symbol is not None and _identity(symbol) in self._removed_ids:
                    return self._removed_ids[_identity(symbol)], size
        return None

    def moved_head(self, parts: list[str]) -> tuple[str, int] | None:
        """The ``MOVED_SYMBOLS`` key a path starts with, and how many parts name it."""
        for size in range(len(parts), 2, -1):
            prefix = ".".join(parts[:size])
            if prefix in MOVED_SYMBOLS:
                return prefix, size
            symbol = self.r10(prefix)
            if symbol is not None and _identity(symbol) in self._moved_ids:
                return self._moved_ids[_identity(symbol)], size
        return None

    def failure_point(self, parts: list[str]) -> tuple[Symbol | None, str, str] | None:
        """For a path 11.1.0 lacks: the deepest symbol it has, its path, the missing part."""
        for size in range(2, len(parts) + 1):
            if self.r11(".".join(parts[:size])) is None:
                parent = ".".join(parts[: size - 1])
                return self.r11(parent), parent, parts[size - 1]
        return None

    def v10_is_module(self, dotted: str) -> bool:
        symbol = self.r10(dotted)
        return symbol is not None and symbol.kind == "module"

    def v10_module(self, parts: list[str]) -> str:
        for size in range(len(parts), 1, -1):
            symbol = self.r10(".".join(parts[:size]))
            if symbol is not None and symbol.kind == "module":
                return ".".join(parts[:size])
        return ".".join(parts[:2])


def _identity(symbol: Symbol) -> str:
    if symbol.kind == "external" and symbol.target:
        return symbol.target
    return symbol.qualname


# --------------------------------------------------------------------------
# one file
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class _Obj:
    kind: str  # "subtensor" or "metagraph"
    confidence: str  # "certain" or "name"
    is_async: bool = False


@dataclass
class _Class:
    attrs: dict[str, _Obj] = field(default_factory=dict)


@dataclass
class _Scope:
    parent: _Scope | None
    cls: _Class | None = None
    self_name: str | None = None
    names: dict[str, dict[int, _Obj | None]] = field(default_factory=dict)

    def lookup(self, name: str, line: int) -> _Obj | None:
        scope: _Scope | None = self
        while scope is not None:
            entries = scope.names.get(name)
            if entries:
                return _at_line(entries, line)
            scope = scope.parent
        return None


class _FileScan:
    def __init__(self, sdk: Sdk, rel: str, text: str, tree: ast.Module) -> None:
        self.sdk = sdk
        self.rel = rel
        self.tree = tree
        self.lines = _LINE_BREAK.split(text)
        self.in_tests = _in_tests(rel)
        self.findings: list[Finding] = []
        self.unchecked: list[Evidence] = []
        self.parents: dict[ast.AST, ast.AST] = {}
        self.scopes: dict[ast.AST, _Scope] = {}
        self.classes: dict[ast.AST, _Class] = {}
        # name -> {line: bittensor path, or None for a non-bittensor import}
        self.bindings: dict[str, dict[int, str | None]] = {}
        # the same for bittensor_wallet paths; kept apart so they never pass for bittensor
        self.wallet_bindings: dict[str, dict[int, str | None]] = {}
        self.assignments: list[tuple[ast.AST, _Scope]] = []
        self.params: list[tuple[ast.arg, _Scope]] = []
        self.local_names: dict[ast.AST, frozenset[str]] = {}
        self.module = _Scope(None)
        self.imports_bittensor = False
        self.imports_wallet = False

    def run(self) -> list[Finding]:
        self._index()
        if self.imports_bittensor:
            self._collect_aliases()
            for _ in range(2):  # a second round sees attributes assigned later in the file
                self._collect_objects()
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Call):
                self._check_dynamic(node)
            if self.imports_wallet:
                self._check_wallet(node)
            if not self.imports_bittensor:
                continue
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                self._check_import(node)
            elif isinstance(node, (ast.Name, ast.Attribute)):
                if self._is_chain_top(node):
                    self._check_chain(node)
                if isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load):
                    self._check_member(node)
        return self.findings

    # -- indexing -----------------------------------------------------------

    def _index(self) -> None:
        stack: list[tuple[ast.AST, _Scope]] = [(self.tree, self.module)]
        while stack:
            node, scope = stack.pop()
            for child in ast.iter_child_nodes(node):
                self.parents[child] = node
                self.scopes[child] = scope
                inner = scope
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                    inner = self._function_scope(child, node, scope)
                elif isinstance(child, ast.ClassDef):
                    self.classes[child] = _Class()
                elif isinstance(child, (ast.Import, ast.ImportFrom)):
                    self._record_import(child)
                elif isinstance(
                    child, (ast.Assign, ast.AnnAssign, ast.NamedExpr, ast.With, ast.AsyncWith)
                ):
                    self.assignments.append((child, scope))
                stack.append((child, inner))
        self.assignments.sort(key=lambda item: (item[0].lineno, item[0].col_offset))

    def _function_scope(self, func: ast.AST, parent: ast.AST, outer: _Scope) -> _Scope:
        if isinstance(parent, ast.ClassDef) and isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
            positional = [*func.args.posonlyargs, *func.args.args]
            static = any(_decorator_name(d) == "staticmethod" for d in func.decorator_list)
            self_name = positional[0].arg if positional and not static else None
            scope = _Scope(outer, self.classes[parent], self_name)
        else:
            scope = _Scope(outer, outer.cls, outer.self_name)
        args: ast.arguments = func.args  # type: ignore[attr-defined]
        for arg in (*args.posonlyargs, *args.args, *args.kwonlyargs, args.vararg, args.kwarg):
            if arg is not None:
                self.params.append((arg, scope))
        return scope

    def _record_import(self, node: ast.Import | ast.ImportFrom) -> None:
        if isinstance(node, ast.Import):
            for alias in node.names:
                self.imports_bittensor = self.imports_bittensor or _is_bittensor(alias.name)
                self.imports_wallet = self.imports_wallet or _is_wallet(alias.name)
                if alias.asname:
                    self._bind(alias.asname, node.lineno, alias.name)
                else:
                    top = alias.name.split(".")[0]
                    self._bind(top, node.lineno, top)
            return
        module = node.module if node.level == 0 else None
        if module is not None:
            self.imports_bittensor = self.imports_bittensor or _is_bittensor(module)
            self.imports_wallet = self.imports_wallet or _is_wallet(module)
        for alias in node.names:
            if alias.name == "*":
                continue
            path = f"{module}.{alias.name}" if module is not None else None
            self._bind(alias.asname or alias.name, node.lineno, path)

    def _bind(self, name: str, line: int, path: str | None) -> None:
        """Record what ``name`` names from ``line`` on: a bittensor or bittensor_wallet path, or neither."""
        self.bindings.setdefault(name, {})[line] = path if path and _is_bittensor(path) else None
        self.wallet_bindings.setdefault(name, {})[line] = path if path and _is_wallet(path) else None

    def _collect_aliases(self) -> None:
        """``logger = bt.logging`` makes ``logger`` another name for ``bittensor.logging``."""
        for node, _scope in self.assignments:
            if not isinstance(node, (ast.Assign, ast.AnnAssign)):
                continue
            if not isinstance(node.value, (ast.Name, ast.Attribute)):
                continue
            path = self._chain_path(node.value)
            if path is None:
                continue
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                if isinstance(target, ast.Name):
                    self._bind(target.id, target.lineno, path)

    def _collect_objects(self) -> None:
        for arg, scope in self.params:
            found = self._annotation_object(arg.annotation) if arg.annotation is not None else None
            scope.names.setdefault(arg.arg, {})[arg.lineno] = found
        for node, scope in self.assignments:
            for target, value, annotation in _assigned(node):
                found = self._object(value, scope) if value is not None else None
                if found is not None and isinstance(node, ast.AsyncWith):
                    found = _entered_async(found)
                if found is None and annotation is not None:
                    found = self._annotation_object(annotation)
                self._store(target, found, scope)

    def _store(self, target: ast.AST, found: _Obj | None, scope: _Scope) -> None:
        if isinstance(target, ast.Name):
            scope.names.setdefault(target.id, {})[target.lineno] = found
            return
        if (
            found is not None
            and isinstance(target, ast.Attribute)
            and isinstance(target.value, ast.Name)
            and scope.cls is not None
            and target.value.id == scope.self_name
        ):
            current = scope.cls.attrs.get(target.attr)
            if current is None or (current.confidence == "name" and found.confidence == "certain"):
                scope.cls.attrs[target.attr] = found

    # -- names and objects --------------------------------------------------

    def _chain(
        self, node: ast.AST, bindings: dict[str, dict[int, str | None]] | None = None
    ) -> tuple[str, list[str]] | None:
        """``(bittensor path of the root name, attribute names)`` for ``bt.a.b``.

        ``bindings`` defaults to the bittensor ones; pass ``wallet_bindings`` for
        bittensor_wallet paths.
        """
        if bindings is None:
            bindings = self.bindings
        rest: list[str] = []
        while isinstance(node, ast.Attribute):
            rest.append(node.attr)
            node = node.value
        if not isinstance(node, ast.Name) or node.id not in bindings or self._shadowed(node):
            return None
        base = _at_line(bindings[node.id], node.lineno)
        if base is None:
            return None
        rest.reverse()
        return base, rest

    def _shadowed(self, name: ast.Name) -> bool:
        """A parameter or local variable of an enclosing function hides the file's import."""
        child: ast.AST = name
        parent = self.parents.get(child)
        while parent is not None:
            if isinstance(parent, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                body = parent.body if isinstance(parent.body, list) else [parent.body]
                # defaults, annotations and decorators belong to the enclosing scope
                if any(child is item for item in body) and name.id in self._locals(parent):
                    return True
            child, parent = parent, self.parents.get(parent)
        return False

    def _locals(self, func: ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda) -> frozenset[str]:
        """Names a function binds itself; imports and SDK aliases (``sdk = bittensor``) excluded."""
        cached = self.local_names.get(func)
        if cached is not None:
            return cached
        args = func.args
        names = {
            arg.arg
            for arg in (*args.posonlyargs, *args.args, *args.kwonlyargs, args.vararg, args.kwarg)
            if arg is not None
        }
        declared: set[str] = set()
        stack: list[ast.AST] = list(func.body) if isinstance(func.body, list) else [func.body]
        while stack:
            node = stack.pop()
            if isinstance(node, (ast.Global, ast.Nonlocal)):
                declared.update(node.names)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                names.add(node.name)  # its body is another scope
            elif isinstance(node, ast.ExceptHandler):
                if node.name:
                    names.add(node.name)
                stack.extend(ast.iter_child_nodes(node))
            elif isinstance(node, (ast.Assign, ast.AnnAssign)) and self._spells_sdk(node.value):
                stack.append(node.value)  # an alias of an SDK path is tracked as a binding
            elif isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
                names.add(node.id)
            elif not isinstance(
                node,
                (ast.Import, ast.ImportFrom, ast.Lambda,
                 ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp),
            ):
                stack.extend(ast.iter_child_nodes(node))
        found = frozenset(names - declared)
        self.local_names[func] = found
        return found

    def _spells_sdk(self, node: ast.AST | None) -> bool:
        """Whether ``node`` is ``bt``, ``bt.x.y`` for an SDK import, ignoring scopes."""
        while isinstance(node, ast.Attribute):
            node = node.value
        return (
            isinstance(node, ast.Name)
            and node.id in self.bindings
            and _at_line(self.bindings[node.id], node.lineno) is not None
        )

    def _chain_path(self, node: ast.AST) -> str | None:
        chain = self._chain(node)
        return None if chain is None else ".".join([chain[0], *chain[1]])

    def _object(self, node: ast.AST, scope: _Scope) -> _Obj | None:
        if isinstance(node, ast.Await):
            found = self._object(node.value, scope)
            return None if found is None else _entered_async(found)
        if isinstance(node, ast.Call):
            return self._object_from_call(node, scope)
        if isinstance(node, ast.Name):
            if node.id in self.bindings and not self._shadowed(node):
                return None
            found = scope.lookup(node.id, node.lineno)
            if found is not None:
                return found
            return _Obj(node.id, "name") if node.id in _OBJECT_NAMES else None
        if isinstance(node, ast.Attribute):
            if self._chain(node) is not None:
                return None  # an SDK reference such as bt.subtensor, not an object
            base = node.value
            if isinstance(base, ast.Name) and scope.cls is not None and base.id == scope.self_name:
                found = scope.cls.attrs.get(node.attr)
                if found is not None:
                    return found
            if (
                node.attr in _OBJECT_NAMES
                and _settings_free(base)
                and self._object(base, scope) is None
            ):
                return _Obj(node.attr, "name")
        return None

    def _object_from_call(self, call: ast.Call, scope: _Scope) -> _Obj | None:
        path = self._chain_path(call.func)
        if path in SUBTENSOR_CTORS:
            return _Obj("subtensor", "certain", path in _ASYNC_CTORS)
        if path in METAGRAPH_CTORS:
            return _Obj("metagraph", "certain")
        func = call.func
        if isinstance(func, ast.Attribute) and func.attr == "metagraph":
            owner = func.value
            if isinstance(owner, ast.Attribute) and owner.attr == "subnets":
                owner = owner.value
            client = self._object(owner, scope)
            if client is not None and client.kind == "subtensor":
                return _Obj("metagraph", client.confidence)
        return None

    def _annotation_object(self, node: ast.AST) -> _Obj | None:
        if isinstance(node, ast.Subscript):
            return self._annotation_object(node.slice)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
            return self._annotation_object(node.left) or self._annotation_object(node.right)
        if isinstance(node, ast.Tuple):
            for element in node.elts:
                found = self._annotation_object(element)
                if found is not None:
                    return found
            return None
        path = self._chain_path(node)
        if path in SUBTENSOR_CTORS:
            return _Obj("subtensor", "certain", path in _ASYNC_CTORS)
        if path in METAGRAPH_CTORS:
            return _Obj("metagraph", "certain")
        return None

    # -- checks -------------------------------------------------------------

    def _is_chain_top(self, node: ast.AST) -> bool:
        if isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Load):
            return False
        parent = self.parents.get(node)
        return not (isinstance(parent, ast.Attribute) and parent.value is node)

    def _check_import(self, node: ast.Import | ast.ImportFrom) -> None:
        if isinstance(node, ast.Import):
            for alias in node.names:
                if _is_bittensor(alias.name):
                    self._import_reference(alias, alias.name, alias.asname)
            return
        if node.level or not node.module or not _is_bittensor(node.module):
            return
        for alias in node.names:
            if alias.name != "*":
                # the local name, so a renamed target is imported under the name the file uses
                self._import_reference(alias, f"{node.module}.{alias.name}", alias.asname or alias.name)
            elif node.module == PACKAGE:
                self._emit(
                    "U-DYNAMIC", alias,
                    "A star import hides which bittensor names this file uses.",
                    "Import the names you use explicitly so they can be checked.",
                )
            else:
                self._import_reference(alias, node.module, None, star=True)

    def _import_reference(
        self, alias: ast.alias, path: str, asname: str | None, *, star: bool = False
    ) -> None:
        parts = path.split(".")
        removed = self.sdk.removed_head(parts)
        if removed is not None:
            name, used = removed
            message = self._removed_message(".".join(parts[:used]), name)
            if name == "logging":
                self._emit("A-LOG-IMPORT", alias, message, _LOG_IMPORT)
                return
            rule = REMOVED_RULES[name]
            if rule == "B-MOVED":
                target, _note = MOVED_SYMBOLS[f"{PACKAGE}.{name}"]
                self._emit(rule, alias, message, _import_line(target, asname, parts[used:]), v11_ref=target)
            else:
                self._emit(rule, alias, message, RULES[rule].suggestion, v11_ref=_removed_ref(name))
            return
        if len(parts) > 1 and parts[1] in _OLD_PACKAGES:
            moved = None if star else self.sdk.moved_head(parts)
            if moved is None:
                self._module_use(alias, parts)
                return
            key, used = moved
            target, _note = MOVED_SYMBOLS[key]
            self._emit(
                "B-MOVED", alias, self._moved_message(".".join(parts[:used]), key),
                _import_line(target, asname, parts[used:]), v11_ref=target,
            )
            return
        symbol = self.sdk.r11(path)
        if symbol is None:
            self._unknown(alias, parts)
        elif symbol.kind == "external":
            self._unchecked(alias, path)

    def _check_chain(self, node: ast.Name | ast.Attribute) -> None:
        chain = self._chain(node)
        if chain is None:
            return
        base, rest = chain
        base_len = len(base.split("."))
        parts = [*base.split("."), *rest]
        path = ".".join(parts)
        call = self._call_of(node)
        span: ast.AST = call if call is not None else node
        removed = self.sdk.removed_head(parts)
        if removed is not None:
            name, used = removed
            if name == "logging":
                self._logging_use(node, call, parts[:used], parts[used:])
            else:
                self._removed_use(span, name, parts, used, base_len)
            return
        if call is not None and path in METAGRAPH_CTORS:
            self._metagraph_constructor(call, path)
            return
        if len(parts) > 1 and parts[1] in _OLD_PACKAGES:
            moved = self.sdk.moved_head(parts)
            if moved is not None:
                key, used = moved
                if used > base_len:  # otherwise the import or alias already carries it
                    target, _note = MOVED_SYMBOLS[key]
                    self._emit(
                        "B-MOVED", span, self._moved_message(".".join(parts[:used]), key),
                        ".".join([target, *parts[used:]]), v11_ref=target,
                    )
            elif rest and self.sdk.v10_is_module(base):
                # a helper reached through an imported module; a name imported from a
                # dead module (SelectiveMetagraphIndex.Hotkeys) is reported at its import
                self._module_use(span, parts)
            return
        symbol = self.sdk.r11(path)
        if symbol is None:
            self._unknown(span, parts)
        elif symbol.kind == "external":
            self._unchecked(span, path)
        elif call is not None:
            self._check_call(call, symbol, path)

    def _logging_use(
        self, node: ast.AST, call: ast.Call | None, written: list[str], rest: list[str]
    ) -> None:
        message = self._removed_message(".".join(written), "logging")
        if call is not None and len(rest) == 1:
            method = rest[0]
            level = LOG_LEVEL_MERGE.get(method, method)
            if level in LOG_METHODS:
                if not _simple_log_call(call):
                    self._emit(
                        "B-LOG-ARGS", call,
                        f"{message} This call does not pass exactly one message, or passes "
                        "bt.logging-only arguments such as prefix or suffix.",
                        RULES["B-LOG-ARGS"].suggestion,
                    )
                elif method in LOG_LEVEL_MERGE:
                    self._emit(
                        "A-LOG-LEVEL", call,
                        f"{message} The standard library has no {method}() level; it becomes {level}().",
                        self._replace_func(call, f"logger.{level}"),
                    )
                else:
                    self._emit("A-LOG-CALL", call, message, self._replace_func(call, f"logger.{level}"))
                return
        self._emit("B-LOG-CONFIG", call if call is not None else node, message, RULES["B-LOG-CONFIG"].suggestion)

    def _removed_use(
        self, span: ast.AST, name: str, parts: list[str], used: int, base_len: int
    ) -> None:
        rule = REMOVED_RULES[name]
        message = self._removed_message(".".join(parts[:used]), name)
        if rule != "B-MOVED":
            self._emit(rule, span, message, RULES[rule].suggestion, v11_ref=_removed_ref(name))
        elif used > base_len:  # otherwise the import or alias already carries it
            target, _note = MOVED_SYMBOLS[f"{PACKAGE}.{name}"]
            self._emit(rule, span, message, ".".join([target, *parts[used:]]), v11_ref=target)

    def _metagraph_constructor(self, call: ast.Call, path: str) -> None:
        netuid = _argument(call, 0, "netuid")
        target = f"subtensor.subnets.metagraph({self._source(netuid) if netuid is not None else 'netuid'})"
        symbol = self.sdk.r11(path)
        if symbol is not None and symbol.kind == "module":
            message = f"{path} is a module in 11.1.0, not a metagraph constructor."
        else:
            message = f"In 11.1.0 metagraphs are not built with {path}(...)."
        self._emit(
            "B-METAGRAPH", call,
            f"{message} Fetch one with subtensor.subnets.metagraph(netuid).", target,
            v11_ref="bittensor.Subtensor.subnets.metagraph",
        )

    def _module_use(self, span: ast.AST, parts: list[str]) -> None:
        module = self.sdk.v10_module(parts)
        self._emit(
            "B-MODULE", span,
            f"{module} does not exist in 11.1.0, which has no bittensor.core or bittensor.utils "
            "packages.",
            module_advice(module) or RULES["B-MODULE"].suggestion,
        )

    def _unknown(self, span: ast.AST, parts: list[str]) -> None:
        failure = self.sdk.failure_point(parts)
        if failure is None:
            return
        parent, parent_path, missing = failure
        if parent is None or not _is_container(parent) or not _public(missing):
            return
        if missing in _CONFIG_MEMBERS and parent.kind == "class":
            self._emit(
                "C-CONFIG", span,
                f"{parent_path}.{missing} is bittensor's argparse integration, which 11.1.0 removed.",
                RULES["C-CONFIG"].suggestion,
            )
            return
        self._emit(
            "B-UNKNOWN", span, f"{parent_path}.{missing} is not in bittensor 11.1.0.",
            RULES["B-UNKNOWN"].suggestion,
        )

    def _check_call(self, call: ast.Call, symbol: Symbol, path: str) -> None:
        if symbol.kind == "module":
            if path == f"{PACKAGE}.config":
                hint = self.sdk.removed.get("Config", "")
                self._emit(
                    "C-CONFIG", call,
                    f"bittensor.config is a module in 11.1.0 and cannot build an argparse config; "
                    f'the SDK says of Config: "{hint}".',
                    RULES["C-CONFIG"].suggestion,
                )
            else:
                self._emit(
                    "B-SIGNATURE", call, f"{path} is a module in 11.1.0 and cannot be called.",
                    RULES["B-SIGNATURE"].suggestion,
                )
            return
        if symbol.kind not in _SIGNATURE_KINDS or symbol.params is None:
            return
        self._signature(call, symbol.params, path, _signature_problem(symbol.params, call))

    def _signature(
        self,
        call: ast.Call,
        params: tuple[Param, ...],
        path: str,
        problem: str | None,
        confidence: str = "certain",
    ) -> None:
        if problem is not None:
            signature = f"{path}({_signature_text(params)})"
            self._emit(
                "B-SIGNATURE", call, f"In 11.1.0 {signature} {problem}.", signature, confidence, v11_ref=path,
            )

    def _check_member(self, node: ast.Attribute) -> None:
        if node.attr.startswith("_"):
            return
        found = self._object(node.value, self.scopes.get(node, self.module))
        if found is None:
            return
        if found.kind == "subtensor":
            self._subtensor_member(node, found)
        else:
            self._metagraph_member(node, found)

    def _subtensor_member(self, node: ast.Attribute, client: _Obj) -> None:
        member = node.attr
        v11_class = "bittensor.Client" if client.is_async else "bittensor.Subtensor"
        current = self.sdk.r11(f"{v11_class}.{member}")
        if current is not None:
            if not self._changed_member(node, client, current):
                self._v11_member(node, client, current, f"{v11_class}.{member}")
            return
        mapped = SUBTENSOR_METHODS.get(member)
        v10_class = "bittensor.AsyncSubtensor" if client.is_async else "bittensor.Subtensor"
        if client.confidence == "name" and mapped is None and self.sdk.r10(f"{v10_class}.{member}") is None:
            return  # an object we know only by its name, and a member 10.x did not have either
        call = self._call_of(node)
        awaited = client.is_async or (call is not None and isinstance(self.parents.get(call), ast.Await))
        owner = self._source(node.value)
        if member == "get_current_block" and call is not None and not call.args and not call.keywords:
            if awaited:
                self._emit(
                    "B-SUBTENSOR", call,
                    "get_current_block() is not in 11.1.0; on the async client the current block "
                    "comes from await client.block().",
                    f"{owner}.block()", client.confidence, v11_ref="bittensor.Client.block",
                )
            else:
                self._emit(
                    "A-BLOCK", call,
                    "Subtensor.get_current_block() is not in 11.1.0; the current block is the "
                    "property Subtensor.block.",
                    f"{owner}.block", client.confidence, v11_ref="bittensor.Subtensor.block",
                )
            return
        message = f"Subtensor.{member} is not in bittensor 11.1.0."
        span: ast.AST = call if call is not None else node
        if mapped is None:
            self._emit("B-SUBTENSOR", span, message, RULES["B-SUBTENSOR"].suggestion, client.confidence)
            return
        suggestion, why = self._method_suggestion(mapped, call, owner, awaited)
        self._emit(
            "B-SUBTENSOR", span, f"{message} {mapped.note}{why}", suggestion, client.confidence,
            v11_ref=mapped.v11_ref,
        )

    def _changed_member(self, node: ast.Attribute, client: _Obj, current: Symbol) -> bool:
        """A member 11.1.0 still has under the same name, reported where the call is
        written for its 10.x meaning. Whether it was reported."""
        mapped = CHANGED_MEMBERS.get(node.attr)
        call = self._call_of(node)
        if mapped is None or call is None or not _called_as_in_10(current, call):
            return False
        awaited = client.is_async or isinstance(self.parents.get(call), ast.Await)
        suggestion, why = self._method_suggestion(mapped, call, self._source(node.value), awaited)
        self._emit(
            "B-SUBTENSOR", call,
            f"Subtensor.{node.attr} changed in bittensor 11.1.0: {mapped.note}{why}",
            suggestion, client.confidence, v11_ref=mapped.v11_ref,
        )
        return True

    def _v11_member(self, node: ast.Attribute, client: _Obj, current: Symbol, path: str) -> None:
        """A client member 11.1.0 has, used as 11.1.0 code: a call is checked against its
        signature, and a namespace (``subnets``) one level further, so an invented or
        misspelt method is reported."""
        call = self._call_of(node)
        if call is not None:
            self._member_call(call, current, path, client.confidence)
            return
        outer = self.parents.get(node)
        if (
            not isinstance(outer, ast.Attribute)
            or outer.value is not node
            or not isinstance(outer.ctx, ast.Load)
            or not _is_container(current)
        ):
            return
        deeper_path = f"{path}.{outer.attr}"
        deeper = self.sdk.r11(deeper_path)
        outer_call = self._call_of(outer)
        if deeper is None:
            if _public(outer.attr):
                self._emit(
                    "B-UNKNOWN", outer_call if outer_call is not None else outer,
                    f"{deeper_path} is not in bittensor 11.1.0.", RULES["B-UNKNOWN"].suggestion,
                    client.confidence,
                )
        elif outer_call is not None:
            self._member_call(outer_call, deeper, deeper_path, client.confidence)

    def _member_call(self, call: ast.Call, symbol: Symbol, path: str, confidence: str) -> None:
        """A call of a client method (bound, so its parameters are the ones to fill)."""
        if symbol.kind in _MEMBER_CALL_KINDS and symbol.params is not None:
            self._signature(call, symbol.params, path, _fit_problem(symbol.params, call), confidence)

    def _method_suggestion(
        self, mapped: MethodMap, call: ast.Call | None, owner: str, awaited: bool
    ) -> tuple[str, str]:
        """The suggestion, and for a template the call does not fit, why (else "")."""
        why = ""
        if mapped.v11 is not None and not awaited:
            problem = self._template_problem(mapped, call)
            if problem is None:
                arguments = self._arguments(call) if call is not None else ""
                return mapped.v11.replace("{obj}", owner).replace("{args}", arguments), ""
            why = f" {problem}" if problem else ""
        if mapped.v11_ref is not None:
            return f"use {mapped.v11_ref}", why
        if mapped.suggestion is not None:
            return mapped.suggestion, why
        return RULES["B-SUBTENSOR"].suggestion, why  # no single replacement: the note names the calls

    def _template_problem(self, mapped: MethodMap, call: ast.Call | None) -> str | None:
        """None when the call's own arguments, copied into the template, call the 11.1.0
        target correctly (the template passes {args} to mapped.v11_ref); otherwise why not,
        or "" when the reference alone is no call."""
        if "{args}" not in mapped.v11:
            return None
        if call is None:
            return ""
        target = self.sdk.r11(mapped.v11_ref) if mapped.v11_ref else None
        if target is None or target.params is None:
            return None
        problem = _fit_problem(target.params, call)
        if problem is None:
            return None
        return f"In 11.1.0 {mapped.v11_ref}({_signature_text(target.params)}) {problem}."

    def _metagraph_member(self, node: ast.Attribute, graph: _Obj) -> None:
        member = node.attr
        if self.sdk.r11(f"bittensor.Metagraph.{member}") is not None:
            parent = self.parents.get(node)
            if member == "block" and isinstance(parent, ast.Attribute) and parent.attr == "item":
                call = self._call_of(parent)
                if call is not None:
                    self._emit(
                        "B-METAGRAPH", call,
                        "Metagraph.block is a plain int in 11.1.0, so .item() fails.",
                        self._source(node), graph.confidence, v11_ref="bittensor.Metagraph.block",
                    )
            return
        mapped = METAGRAPH_ATTRS.get(member)
        if graph.confidence == "name" and mapped is None and self.sdk.r10(f"bittensor.Metagraph.{member}") is None:
            return
        call = self._call_of(node)
        suggestion = (
            mapped.replace("{obj}", self._source(node.value))
            if mapped is not None
            else RULES["B-METAGRAPH"].suggestion
        )
        self._emit(
            "B-METAGRAPH", call if call is not None else node,
            f"Metagraph.{member} is not in bittensor 11.1.0.", suggestion, graph.confidence,
            v11_ref=METAGRAPH_REFS.get(member),
        )

    def _check_wallet(self, node: ast.AST) -> None:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            self._check_wallet_import(node)
        elif isinstance(node, (ast.Name, ast.Attribute)) and self._is_chain_top(node):
            self._check_wallet_chain(node)

    def _check_wallet_import(self, node: ast.Import | ast.ImportFrom) -> None:
        if isinstance(node, ast.Import):
            for alias in node.names:
                if _is_wallet(alias.name):
                    self._wallet_import(alias, alias.name, alias.asname)
            return
        if node.level or not node.module or not _is_wallet(node.module):
            return
        for alias in node.names:
            if alias.name == "*":
                self._emit(
                    "B-WALLET", alias, _wallet_import_message(node.module),
                    RULES["B-WALLET"].suggestion,
                )
            else:
                self._wallet_import(alias, f"{node.module}.{alias.name}", alias.asname or alias.name)

    def _wallet_import(self, alias: ast.alias, path: str, local: str | None) -> None:
        parts = path.split(".")
        message = _wallet_import_message(path)
        if len(parts) == 1:  # the package itself; each use names its own 11.1.0 path
            self._emit("B-WALLET", alias, message, f"import {PACKAGE}")
            return
        entry = wallet_entry(parts)
        if entry is None:
            self._emit("B-WALLET", alias, message, RULES["B-WALLET"].suggestion)
            return
        key, used = entry
        target, note = WALLET_SYMBOLS[key]
        suggestion = (
            RULES["B-WALLET"].suggestion if target is None else _import_line(target, local, parts[used:])
        )
        self._emit("B-WALLET", alias, f"{message} {note}".strip(), suggestion)

    def _check_wallet_chain(self, node: ast.Name | ast.Attribute) -> None:
        chain = self._chain(node, self.wallet_bindings)
        if chain is None or not chain[1]:
            return  # not the package, or a bare name whose import is reported
        base, rest = chain
        base_len = len(base.split("."))
        parts = [*base.split("."), *rest]
        call = self._call_of(node)
        span: ast.AST = call if call is not None else node
        entry = wallet_entry(parts)
        if entry is None:
            if base_len == 1:  # bittensor_wallet.<a name with no entry>
                self._emit(
                    "B-WALLET", span, _wallet_use_message(".".join(parts[:2]), ""),
                    RULES["B-WALLET"].suggestion,
                )
            return
        key, used = entry
        if used <= base_len:
            return  # the import or alias already carries it
        target, note = WALLET_SYMBOLS[key]
        suggestion = RULES["B-WALLET"].suggestion if target is None else ".".join([target, *parts[used:]])
        self._emit("B-WALLET", span, _wallet_use_message(key, note), suggestion)

    def _check_dynamic(self, call: ast.Call) -> None:
        if not call.args:
            return
        func = call.func
        first = call.args[0]
        if isinstance(func, ast.Name) and func.id in _DYNAMIC_ATTRS:
            if self._chain(first) is not None:
                self._emit(
                    "U-DYNAMIC", call, f"{func.id}() on bittensor: the name is chosen at run time.",
                    RULES["U-DYNAMIC"].suggestion,
                )
            return
        name = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else None
        if (
            name in _DYNAMIC_IMPORTS
            and isinstance(first, ast.Constant)
            and isinstance(first.value, str)
            and _is_bittensor(first.value)
        ):
            self._emit(
                "U-DYNAMIC", call, f"{name}({first.value!r}) imports bittensor at run time.",
                RULES["U-DYNAMIC"].suggestion,
            )

    # -- output -------------------------------------------------------------

    def _unchecked(self, node: ast.AST, path: str) -> None:
        self.unchecked.append(evidence(self.rel, node.lineno, _redact(path)))  # type: ignore[attr-defined]

    def _removed_message(self, written: str, name: str) -> str:
        return f'{written} is not in 11.1.0; the SDK says: "{self.sdk.removed[name]}".'

    def _moved_message(self, written: str, key: str) -> str:
        target, note = MOVED_SYMBOLS[key]
        return f"{written} moved to {target} in 11.1.0." + (f" {note}" if note else "")

    def _emit(
        self, rule: str, node: ast.AST, message: str, suggestion: str, confidence: str = "certain",
        *, v11_ref: str | None = None,
    ) -> None:
        line = node.lineno  # type: ignore[attr-defined]
        col = node.col_offset  # type: ignore[attr-defined]
        end_line = getattr(node, "end_lineno", None) or line
        end_col = getattr(node, "end_col_offset", None)
        source = self.lines[line - 1] if 0 < line <= len(self.lines) else ""
        self.findings.append(
            Finding(
                rule=rule,
                tier=RULES[rule].tier,
                path=self.rel,
                line=line,
                col=col,
                end_line=end_line,
                end_col=col if end_col is None else end_col,
                code=safe_snippet(source),
                message=_redact(message),
                suggestion=_redact(_one_line(suggestion)),
                confidence=confidence,
                in_tests=self.in_tests,
                v11_ref=v11_ref,
            )
        )

    def _call_of(self, node: ast.AST) -> ast.Call | None:
        parent = self.parents.get(node)
        return parent if isinstance(parent, ast.Call) and parent.func is node else None

    def _source(self, node: ast.AST) -> str:
        return _segment(self.lines, node)

    def _replace_func(self, call: ast.Call, func: str) -> str:
        whole = self._source(call)
        head = self._source(call.func)
        if head and whole.startswith(head):
            return func + whole[len(head) :]
        return f"{func}(…)"

    def _arguments(self, call: ast.Call) -> str:
        tail = self._source(call)[len(self._source(call.func)) :].strip()
        if tail.startswith("(") and tail.endswith(")"):
            return tail[1:-1].strip()
        return ", ".join(self._source(item) for item in (*call.args, *call.keywords))


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------


def _assigned(node: ast.AST) -> Iterator[tuple[ast.AST, ast.AST | None, ast.AST | None]]:
    """``(target, value, annotation)`` for each name an assignment-like node binds."""
    if isinstance(node, ast.Assign):
        for target in node.targets:
            yield target, node.value, None
    elif isinstance(node, ast.AnnAssign):
        yield node.target, node.value, node.annotation
    elif isinstance(node, ast.NamedExpr):
        yield node.target, node.value, None
    elif isinstance(node, (ast.With, ast.AsyncWith)):
        for item in node.items:
            if item.optional_vars is not None:
                yield item.optional_vars, item.context_expr, None


def _at_line(entries: dict[int, object], line: int):  # type: ignore[no-untyped-def]
    """The binding in force at ``line``: the last one before it, else the first."""
    lines = sorted(entries)
    chosen = lines[0]
    for candidate in lines:
        if candidate > line:
            break
        chosen = candidate
    return entries[chosen]


def _entered_async(found: _Obj) -> _Obj:
    """What ``await client`` and ``async with client as c`` give: in 11.1.0 the async
    ``Client`` (``Subtensor.__await__`` and ``__aenter__`` return one)."""
    if found.kind != "subtensor" or found.is_async:
        return found
    return _Obj(found.kind, found.confidence, True)


def _settings_free(node: ast.AST) -> bool:
    while isinstance(node, ast.Attribute):
        if node.attr.lower() in _CONFIG_NAMES:
            return False
        node = node.value
    return isinstance(node, ast.Name) and node.id.lower() not in _CONFIG_NAMES


def _decorator_name(node: ast.AST) -> str | None:
    if isinstance(node, ast.Call):
        node = node.func
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


def _is_container(symbol: Symbol) -> bool:
    if symbol.kind in ("module", "class"):
        return True
    return symbol.kind == "attribute" and symbol.target is not None


def _public(name: str) -> bool:
    return not name.startswith("_") or (len(name) > 4 and name.startswith("__") and name.endswith("__"))


def _is_bittensor(name: str) -> bool:
    return name == PACKAGE or name.startswith(f"{PACKAGE}.")


def _is_wallet(name: str) -> bool:
    return name == WALLET_PACKAGE or name.startswith(f"{WALLET_PACKAGE}.")


def _wallet_import_message(path: str) -> str:
    if path == WALLET_PACKAGE:
        replaced = (
            "bittensor 11.1.0 replaces the bittensor_wallet package (bittensor-wallet) with "
            "bittensor.wallet and no longer installs it"
        )
    else:
        replaced = (
            f"{path} comes from bittensor-wallet, which bittensor 11.1.0 replaces with "
            "bittensor.wallet and no longer installs"
        )
    return f"{replaced}, so this import fails unless the project installs bittensor-wallet itself."


def _wallet_use_message(path: str, note: str) -> str:
    return f"{path} comes from bittensor-wallet, which bittensor 11.1.0 replaces. {note}".strip()


def _in_tests(rel: str) -> bool:
    parts = rel.split("/")
    name = parts[-1]
    if any(part.lower() in _TEST_DIRS for part in parts[:-1]):
        return True
    return name == "conftest.py" or (name.startswith("test_") and name.endswith(".py")) or name.endswith("_test.py")


def _simple_log_call(call: ast.Call) -> bool:
    return (
        len(call.args) == 1
        and not isinstance(call.args[0], ast.Starred)
        and all(keyword.arg in LOG_STD_KWARGS for keyword in call.keywords)
    )


def _argument(call: ast.Call, position: int, name: str) -> ast.AST | None:
    if len(call.args) > position and not any(isinstance(a, ast.Starred) for a in call.args[: position + 1]):
        return call.args[position]
    for keyword in call.keywords:
        if keyword.arg == name:
            return keyword.value
    return None


def _signature_problem(params: tuple[Param, ...], call: ast.Call) -> str | None:
    if any(isinstance(arg, ast.Starred) for arg in call.args) or any(k.arg is None for k in call.keywords):
        return None
    positional = [p for p in params if p.kind in ("positional_only", "positional_or_keyword")]
    if len(call.args) > len(positional) and not any(p.kind == "var_positional" for p in params):
        return f"takes at most {len(positional)} positional argument(s); this call passes {len(call.args)}"
    if any(p.kind == "var_keyword" for p in params):
        return None
    accepted = {p.name for p in params if p.kind in ("positional_or_keyword", "keyword_only")}
    unknown = [keyword.arg for keyword in call.keywords if keyword.arg not in accepted]
    if unknown:
        return "does not accept " + ", ".join(f"{name}=" for name in unknown)
    return None


def _called_as_in_10(current: Symbol, call: ast.Call) -> bool:
    """Whether a call of a member 11.1.0 kept by name is written for 10.x: the member is
    no longer callable (a namespace), the arguments do not bind to its 11.1.0 signature,
    or a string comes first where 11.1.0 takes a storage item."""
    if current.kind not in ("class", "function", "method") or current.params is None:
        return True
    if not _binds(current.params, call):
        return True
    first = call.args[0] if call.args else None
    takes_item = bool(current.params) and current.params[0].name == "item"
    return takes_item and isinstance(first, ast.Constant) and isinstance(first.value, str)


def _fit_problem(params: tuple[Param, ...], call: ast.Call) -> str | None:
    """Why the call's arguments do not bind to params (an extra positional argument, an
    unknown keyword or a required parameter left out), or None when they do. Unpacked
    arguments (*a, **k) cannot be checked and count as binding."""
    problem = _signature_problem(params, call)
    if problem is not None:
        return problem
    if any(isinstance(arg, ast.Starred) for arg in call.args) or any(k.arg is None for k in call.keywords):
        return None
    positional = [p for p in params if p.kind in ("positional_only", "positional_or_keyword")]
    given = {p.name for p in positional[: len(call.args)]} | {k.arg for k in call.keywords}
    missing = [
        p.name
        for p in params
        if p.kind in ("positional_only", "positional_or_keyword", "keyword_only")
        and not p.has_default
        and p.name not in given
    ]
    if missing:
        return f"needs {', '.join(missing)}, which this call leaves out"
    return None


def _binds(params: tuple[Param, ...], call: ast.Call) -> bool:
    return _fit_problem(params, call) is None


def _removed_ref(name: str) -> str | None:
    """The 11.1.0 name a removed 10.x name's finding points at, if any."""
    rule = REMOVED_RULES[name]
    if rule == "B-ASYNC":
        return "bittensor.Subtensor"
    if rule == "C-NEURON":
        return NEURON_TARGETS.get(name)
    return None


def _signature_text(params: tuple[Param, ...]) -> str:
    out: list[str] = []
    starred = False
    for param in params:
        if param.kind == "keyword_only" and not starred:
            out.append("*")
            starred = True
        if param.kind == "var_positional":
            out.append(f"*{param.name}")
            starred = True
        elif param.kind == "var_keyword":
            out.append(f"**{param.name}")
        else:
            out.append(param.name)
    return ", ".join(out)


def _import_line(target: str, asname: str | None, rest: list[str]) -> str:
    if rest:
        return ".".join([target, *rest])
    module, _, name = target.rpartition(".")
    line = f"from {module} import {name}"
    return f"{line} as {asname}" if asname and asname != name else line


def _segment(lines: list[str], node: ast.AST) -> str:
    """Source text of ``node``; ``ast`` columns are UTF-8 byte offsets."""
    start = getattr(node, "lineno", 0) - 1
    end = (getattr(node, "end_lineno", None) or start + 1) - 1
    col = getattr(node, "col_offset", 0)
    end_col = getattr(node, "end_col_offset", None)
    if end_col is None or not 0 <= start <= end < len(lines):
        return ""
    if start == end:
        return lines[start].encode("utf-8")[col:end_col].decode("utf-8", "replace")
    first = lines[start].encode("utf-8")[col:].decode("utf-8", "replace")
    last = lines[end].encode("utf-8")[:end_col].decode("utf-8", "replace")
    return "\n".join([first, *lines[start + 1 : end], last])


def _one_line(text: str) -> str:
    lines = text.strip().splitlines()
    if len(lines) <= 1:
        return text.strip()
    return f"{lines[0].rstrip()} … {lines[-1].strip()}"


def _redact(text: str) -> str:
    """``text`` unchanged, or ``<redacted>`` if it holds anything secret-shaped."""
    return "<redacted>" if safe_snippet(text, limit=len(text) + 1) == "<redacted>" else text
