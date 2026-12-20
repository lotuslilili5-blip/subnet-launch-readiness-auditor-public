"""Locate miner/validator entrypoints and check entry evidence with the AST.

Evidence must be reachable from the actual entry (``main``, a ``__main__``
guard, an explicitly named entrypoint, or a ``[project.scripts]`` target):
an empty ``main`` (only pass/docstring/``raise NotImplementedError``) never
passes, and an uncalled helper whose name merely contains ``protocol`` (or
any other token) is not evidence. Tokens (wallet/metagraph/axon/dendrite/
protocol/reward) count only when referenced from reachable code, or from a
local module binding that reachable code actually uses.

Equivalent layouts count: role files (miner.py, miners.py, run_miner.py...),
a package ``__main__``, and shared dispatchers (neuron.py, cli.py, main.py,
app.py) invoked with a role subcommand. A shared dispatcher must prove each
role in reachable code (argparse choice/add_parser, role comparison, or a
Miner/Validator class/handler actually referenced). Literal mappings, match
cases and membership branches need calls to non-empty handlers on the same
selector. A docstring or README command alone does not prove dispatch.
Layouts the filename rules cannot see can be named explicitly with
``--entrypoint`` or via ``pyproject.toml`` ``[project.scripts]``.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field
from pathlib import Path

from auditor.files import Repo, entry_excluded, posix
from auditor.model import Evidence, evidence

try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - Python 3.11+ has tomllib
    tomllib = None  # type: ignore[assignment]

AUTH_TOKENS = ("wallet", "metagraph", "axon", "dendrite", "protocol", "reward")
ROLE_LOCATIONS = ("root", "neurons/", "scripts/", "package", "src/")
_ROLES = ("miner", "validator")


@dataclass(frozen=True)
class EntryResult:
    ok: bool
    summary: str
    evidence: tuple[Evidence, ...]
    # True when the repository is mainly non-Python code with a native main:
    # static Python evidence cannot judge it, so it is not a missing entry.
    unsupported: bool = False


@dataclass
class _Candidate:
    rel: Path
    shared: bool
    entry_func: str | None = None
    source: str = "layout"


@dataclass
class _Facts:
    rel: Path
    has_main: bool
    main_line: int
    main_kind: str
    tokens: list[tuple[str, int]]
    # (module file, wanted attribute/function names or None for whole module)
    imports: list[tuple[Path, frozenset[str] | None]]
    error: str | None
    empty_entry: bool = False
    role_lines: dict[str, int] = field(default_factory=dict)


def evaluate_entry(
    repo: Repo, role: str, explicit: str | Path | None = None,
    role_explicit: tuple[Path, str | None] | None = None,
) -> EntryResult:
    candidates = _candidates(repo, role, explicit, role_explicit)
    if not candidates:
        native = _native_entry(repo, role)
        if native is not None:
            language, count, path, line = native
            return EntryResult(
                ok=False,
                summary=(
                    f"No Python {role} entrypoint. The repository is mainly "
                    f"{language} ({count} source files) with a native main; "
                    "static entrypoint evidence for non-Python code is not "
                    f"supported; verify manually where the {role} starts."
                ),
                evidence=(evidence(path, line, f"{language} main (not analysed)"),),
                unsupported=True,
            )
        return EntryResult(
            ok=False,
            summary=(
                f"No {role} entrypoint evidence found. "
                f"Looked for {role}.py, {role}s.py, run_{role}.py, "
                f"start_{role}.py, a shared neuron.py/cli.py/main.py "
                f"dispatcher taking a {role} subcommand, and "
                "[project.scripts] targets in root, neurons/, scripts/, "
                "a Python package, and src/. Name a nonstandard shared "
                "entrypoint with --entrypoint <path>."
            ),
            evidence=(
                evidence(
                    ".",
                    0,
                    f"no {role} entrypoint in {', '.join(ROLE_LOCATIONS)}",
                ),
            ),
        )
    failures: list[Evidence] = []
    for cand in candidates:
        result = _authenticate(repo, cand, role)
        if result.ok:
            return result
        failures.extend(result.evidence)
    summary = (
        f"No {role} entrypoint evidence found. "
        f"Found {len(candidates)} candidate file(s) without a non-empty "
        f"entry, a reachable {role} role dispatch, or a reachable "
        "reference to wallet, metagraph, axon, dendrite, protocol, "
        "or reward."
    )
    return EntryResult(ok=False, summary=summary, evidence=tuple(failures[:8]))


def _candidates(
    repo: Repo, role: str, explicit: str | Path | None = None,
    role_explicit: tuple[Path, str | None] | None = None,
) -> list[_Candidate]:
    direct = {
        role, f"{role}s", f"run_{role}", f"start_{role}", f"{role}_main",
        f"run_{role}s", f"start_{role}s",
    }
    shared = {
        "neuron", "neurons", "run_neuron", "start_neuron", "neuron_main",
        "cli", "main", "app",
    }
    found: dict[Path, tuple[int, _Candidate]] = {}

    def add(priority: int, cand: _Candidate) -> None:
        old = found.get(cand.rel)
        if old is None or priority < old[0]:
            found[cand.rel] = (priority, cand)
        elif cand.entry_func and not old[1].entry_func:
            old[1].entry_func = cand.entry_func

    if role_explicit is not None:
        rel, func = role_explicit
        add(0, _Candidate(Path(rel), shared=False, entry_func=func,
                          source=f"--{role}-entrypoint"))
    if explicit is not None:
        rel = Path(explicit)
        stem = rel.stem.lower()
        add(0, _Candidate(rel, shared=stem not in direct, source="--entrypoint"))
    for rel, func, script in _project_scripts(repo):
        if role in script.lower():
            add(0, _Candidate(rel, shared=False, entry_func=func,
                              source=f"[project.scripts] {script}"))
        else:
            add(1, _Candidate(rel, shared=True, entry_func=func,
                              source=f"[project.scripts] {script}"))
    # Do not combine roles from independently packaged subprojects.
    project_roots = {p.parent for p in repo.files
                     if p.name == "pyproject.toml" and p.parent != Path(".")}
    for rel in repo.py_files():
        if entry_excluded(rel) or project_roots.intersection(rel.parents):
            continue
        stem = rel.stem.lower()
        parent = rel.parent.name.lower()
        if _role_directory(rel) == role and stem in _ROLE_DIR_ENTRIES:
            priority, is_shared = 0, False
        elif stem in direct or (stem == "__main__" and parent == role):
            priority, is_shared = 0, False
        elif stem in shared or stem == "__main__":
            priority, is_shared = 1, True
        else:
            continue
        if _location_kind(repo, rel) is None:
            continue
        add(priority, _Candidate(rel, shared=is_shared))
    ordered = sorted(found.values(), key=lambda item: (item[0], item[1].rel.as_posix()))
    return [cand for _priority, cand in ordered]


def _project_scripts(repo: Repo) -> list[tuple[Path, str | None, str]]:
    """[project.scripts] targets resolved to files: (rel, func, script name)."""
    text = repo.text(Path("pyproject.toml"))
    if text is None:
        return []
    scripts: dict[str, str] = {}
    if tomllib is not None:
        try:
            data = tomllib.loads(text)
        except Exception:
            data = {}
        raw = data.get("project", {}).get("scripts", {})
        if isinstance(raw, dict):
            scripts = {str(k): str(v) for k, v in raw.items()}
    if not scripts:
        section = re.search(
            r"(?ms)^\[project\.scripts\]\s*$(.*?)(?=^\[|\Z)", text
        )
        if section:
            for name, value in re.findall(
                r"""(?m)^\s*([\w.-]+)\s*=\s*["']([^"']+)["']""", section.group(1)
            ):
                scripts[name] = value
    out: list[tuple[Path, str | None, str]] = []
    for name, value in scripts.items():
        module, _colon, func = value.partition(":")
        rel = _resolve_module(module.strip(), Path("pyproject.toml"), repo.root)
        if rel is not None:
            out.append((rel, func.strip() or None, name))
    return out


_ROLE_DIR_ENTRIES = {"main", "__main__", "run", "app", "asgi", "wsgi", "server"}


def _role_directory(rel: Path) -> str | None:
    """Role of a top-level role directory (miner/, validators/...) holding rel."""
    if len(rel.parts) != 2:
        return None
    top = rel.parts[0].lower()
    for role in _ROLES:
        if top in {role, f"{role}s"}:
            return role
    return None


_NATIVE = {
    ".go": ("Go", re.compile(r"(?m)^func main\(\)")),
    ".rs": ("Rust", re.compile(r"(?m)^\s*(?:pub\s+)?(?:async\s+)?fn main\(")),
    ".java": ("Java", re.compile(r"static\s+void\s+main\s*\(")),
    ".kt": ("Kotlin", re.compile(r"(?m)^\s*fun main\(")),
    ".cs": ("C#", re.compile(r"static\s+(?:async\s+)?\S+\s+Main\s*\(")),
    ".cpp": ("C++", re.compile(r"(?m)^\s*int\s+main\s*\(")),
    ".cc": ("C++", re.compile(r"(?m)^\s*int\s+main\s*\(")),
}


def _native_entry(repo: Repo, role: str) -> tuple[str, int, str, int] | None:
    """(language, file count, main path, line) when native code outweighs Python.

    Only used when no Python candidate exists at all. A Python subnet with a
    few native helpers keeps its hard fail.
    """
    counts: dict[str, int] = {}
    python = 0
    mains: list[tuple[str, str, int]] = []
    for rel in repo.files:
        if entry_excluded(rel) or {p.lower() for p in rel.parts[:-1]} & {"tests", "test", "vendor"}:
            continue
        suffix = rel.suffix.lower()
        if suffix == ".py":
            python += 1
            continue
        spec = _NATIVE.get(suffix)
        if spec is None:
            continue
        language, pattern = spec
        counts[language] = counts.get(language, 0) + 1
        text = repo.text(rel) or ""
        match = pattern.search(text)
        if match:
            mains.append((language, posix(rel), text.count("\n", 0, match.start()) + 1))
    if not counts or not mains:
        return None
    language, count = max(counts.items(), key=lambda item: item[1])
    if count <= python:
        return None
    own = [m for m in mains if m[0] == language]
    if not own:
        return None
    own.sort(key=lambda m: (role not in m[1].lower(), m[1]))
    _lang, path, line = own[0]
    return language, count, path, line


def _location_kind(repo: Repo, rel: Path) -> str | None:
    parts = rel.parts
    if len(parts) == 1:
        return "root"
    if _role_directory(rel) is not None:
        return "role directory"
    top = parts[0].lower()
    if top in {"neurons", "scripts", "src"}:
        return top
    cursor = rel.parent
    while cursor.as_posix() not in {"", "."}:
        if (repo.root / cursor / "__init__.py").is_file():
            return "package"
        if (
            cursor == rel.parent
            and rel.name == "__main__.py"
            and cursor.name.lower() in {"miner", "validator"}
        ):
            return "package"
        parent = cursor.parent
        if parent == cursor:
            break
        cursor = parent
    return None


def _authenticate(repo: Repo, cand: _Candidate, role: str) -> EntryResult:
    rel, shared = cand.rel, cand.shared
    facts = _facts(repo, rel, cand.entry_func, role if shared else None)
    location = _location_kind(repo, rel) or cand.source
    path = posix(rel)
    if facts.error:
        return EntryResult(
            ok=False,
            summary=f"{path} has no usable {role} entrypoint evidence.",
            evidence=(evidence(path, facts.main_line or 1, facts.error),),
        )
    if not facts.has_main:
        return EntryResult(
            ok=False,
            summary=f"{path} has no usable {role} entrypoint evidence.",
            evidence=(
                evidence(path, 1,
                         "file does not define main and has no __main__ guard"),
            ),
        )
    if facts.empty_entry:
        return EntryResult(
            ok=False,
            summary=f"{path} has no usable {role} entrypoint evidence.",
            evidence=(
                evidence(path, facts.main_line,
                         "entry body is empty (only pass/docstring/"
                         "NotImplementedError); an empty main is not "
                         "entrypoint evidence"),
            ),
        )
    role_evidence: Evidence | None = None
    if shared:
        line = facts.role_lines.get(role)
        if not line:
            return EntryResult(
                ok=False,
                summary=f"{path} has no usable {role} entrypoint evidence.",
                evidence=(
                    evidence(
                        path,
                        facts.main_line,
                        f"shared dispatcher has no reachable {role} "
                        "subcommand/choice, role comparison, or "
                        f"{role.capitalize()} handler (docstring/README "
                        "usage alone does not prove dispatch)",
                    ),
                ),
            )
        role_evidence = evidence(
            path, line, f"{role} subcommand/role dispatch in shared entrypoint"
        )
    token_hits = list(facts.tokens)
    token_path = rel
    if not token_hits:
        token_path, token_hits = _tokens_via_imports(repo, facts)
    if not token_hits:
        return EntryResult(
            ok=False,
            summary=f"{path} has no usable {role} entrypoint evidence.",
            evidence=(
                evidence(
                    path,
                    facts.main_line,
                    "entrypoint has a non-empty entry but no reachable "
                    "reference to wallet, metagraph, axon, dendrite, "
                    "protocol, or reward (uncalled helpers do not count)",
                ),
            ),
        )
    names = sorted({name for name, _line in token_hits})
    token_line = min(line for _name, line in token_hits)
    where = posix(token_path)
    items = [
        evidence(path, facts.main_line,
                 f"{role} entrypoint {facts.main_kind} ({location})"),
    ]
    if role_evidence is not None:
        items.append(role_evidence)
    if where == path:
        items.append(evidence(path, token_line,
                              "reachable code references " + ", ".join(names)))
    else:
        items.append(evidence(where, token_line,
                              "used imported module references " + ", ".join(names)))
    return EntryResult(
        ok=True,
        summary=f"Entrypoint evidence found for {role} at {path} ({location}).",
        evidence=tuple(items),
    )


def _tokens_via_imports(
    repo: Repo, facts: _Facts
) -> tuple[Path, list[tuple[str, int]]]:
    seen: set[tuple[Path, frozenset[str] | None]] = {(facts.rel, None)}
    queue: list[tuple[Path, frozenset[str] | None, int]] = [
        (rel, wanted, 1) for rel, wanted in facts.imports
    ]
    while queue:
        rel, wanted, depth = queue.pop(0)
        key = (rel, wanted)
        if key in seen or depth > 2:
            continue
        seen.add(key)
        tokens, nested = _module_reachable(repo, rel, wanted)
        if tokens:
            return rel, tokens
        if depth < 2:
            for child, child_wanted in nested:
                queue.append((child, child_wanted, depth + 1))
    return facts.rel, []


def _parse(repo: Repo, rel: Path) -> ast.Module | None:
    text = repo.text(rel)
    if text is None:
        return None
    try:
        return ast.parse(text)
    except SyntaxError:
        return None


def _definitions(tree: ast.Module) -> dict[str, ast.AST]:
    defs: dict[str, ast.AST] = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            defs[node.name] = node
            if isinstance(node, ast.ClassDef):
                for item in node.body:
                    if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        defs.setdefault(item.name, item)
    return defs


def _strip_docstring(body: list[ast.stmt]) -> list[ast.stmt]:
    if (
        body
        and isinstance(body[0], ast.Expr)
        and isinstance(body[0].value, ast.Constant)
        and isinstance(body[0].value.value, str)
    ):
        return body[1:]
    return body


def _is_trivial_stmt(node: ast.stmt) -> bool:
    if isinstance(node, ast.Pass):
        return True
    if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
        return True  # docstring / Ellipsis / bare constant
    if isinstance(node, ast.Return):
        return node.value is None or isinstance(node.value, ast.Constant)
    if isinstance(node, ast.Raise) and node.exc is not None:
        exc = node.exc
        name = ""
        if isinstance(exc, ast.Call):
            name = _call_name(exc.func)
        elif isinstance(exc, (ast.Name, ast.Attribute)):
            name = _call_name(exc)
        return name == "NotImplementedError"
    return False


def _body_empty(body: list[ast.stmt]) -> bool:
    stmts = _strip_docstring(body)
    return all(_is_trivial_stmt(stmt) for stmt in stmts)


def _call_name(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Call):
        return _call_name(node.func)
    return ""


def _reachable_nodes(
    roots: list[ast.AST], defs: dict[str, ast.AST]
) -> list[ast.AST]:
    """Nodes reachable from entry roots via local calls (bounded, cycle-safe)."""
    out: list[ast.AST] = []
    visited_defs: set[int] = set()
    queue: list[ast.AST] = list(roots)
    while queue:
        node = queue.pop(0)
        for sub in ast.walk(node):
            out.append(sub)
            if isinstance(sub, ast.Call):
                name = _call_name(sub.func)
                target = defs.get(name)
                if target is not None and id(target) not in visited_defs:
                    visited_defs.add(id(target))
                    queue.append(target)
    return out


def _import_bindings(
    tree: ast.Module, rel: Path, root: Path
) -> dict[str, list[tuple[Path, frozenset[str] | None]]]:
    """Local binding name -> [(module file, wanted attrs or None)]."""
    bindings: dict[str, list[tuple[Path, frozenset[str] | None]]] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                target = _resolve_module(alias.name, rel, root)
                if target is None:
                    continue
                if alias.asname:
                    bindings.setdefault(alias.asname, []).append((target, None))
                else:
                    top = alias.name.split(".")[0]
                    top_target = _resolve_module(top, rel, root) or target
                    bindings.setdefault(top, []).append((top_target, None))
        elif isinstance(node, ast.ImportFrom):
            for path in _resolve_from(node, rel, root):
                for alias in node.names:
                    if alias.name == "*":
                        bindings.setdefault("*", []).append((path, None))
                        continue
                    binding = alias.asname or alias.name
                    # `from pkg import sub` may resolve to pkg/sub.py itself;
                    # `from mod import func` resolves to mod.py wanting func.
                    if path.stem == alias.name:
                        bindings.setdefault(binding, []).append((path, None))
                    else:
                        bindings.setdefault(binding, []).append(
                            (path, frozenset({alias.name}))
                        )
    return bindings


def _used_imports(
    nodes: list[ast.AST],
    bindings: dict[str, list[tuple[Path, frozenset[str] | None]]],
) -> list[tuple[Path, frozenset[str] | None]]:
    used_names: set[str] = set()
    attr_wanted: dict[str, set[str]] = {}
    for node in nodes:
        if isinstance(node, ast.Name):
            used_names.add(node.id)
        elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            used_names.add(node.value.id)
            attr_wanted.setdefault(node.value.id, set()).add(node.attr)
    out: list[tuple[Path, frozenset[str] | None]] = []
    seen: set[tuple[Path, frozenset[str] | None]] = set()
    for name in sorted(used_names):
        for path, wanted in bindings.get(name, []):
            if wanted is None and name in attr_wanted:
                wanted = frozenset(attr_wanted[name])
            key = (path, wanted)
            if key not in seen:
                seen.add(key)
                out.append(key)
    for path, wanted in bindings.get("*", []):
        if (path, wanted) not in seen:
            out.append((path, wanted))
    return out


def _tokens_in_nodes(
    nodes: list[ast.AST], placeholders: set[str]
) -> list[tuple[str, int]]:
    hits: list[tuple[str, int]] = []
    for node in nodes:
        name = ""
        if isinstance(node, ast.Name):
            name = node.id
            if name in placeholders:
                continue
        elif isinstance(node, ast.Attribute):
            name = node.attr
        elif isinstance(node, ast.Call):
            name = _call_name(node.func)
        if not name:
            continue
        line = getattr(node, "lineno", 0) or 0
        lowered = name.lower()
        for token in AUTH_TOKENS:
            if token in lowered and line:
                hits.append((token, line))
    return hits


def _role_lines_in_nodes(nodes: list[ast.AST]) -> dict[str, int]:
    """Use parser registrations, comparisons and handlers, not log strings."""
    lines: dict[str, int] = {}

    def note(role: str, line: int) -> None:
        if line and (role not in lines or line < lines[role]):
            lines[role] = line

    covered: set[ast.AST] = set()
    for node in nodes:
        if node in covered:
            continue
        if _role_container(node):
            # These handlers must be checked in their dispatch context.
            covered.update(ast.walk(node))
            continue
        values: list[ast.AST] = []
        if isinstance(node, ast.Compare):
            values = [node.left, *node.comparators]
        elif isinstance(node, ast.Call):
            method = _call_name(node.func)
            if method == "add_parser":
                values = node.args[:1] + [kw.value for kw in node.keywords if kw.arg == "name"]
            elif method == "add_argument":
                for kw in node.keywords:
                    if kw.arg == "choices" and isinstance(kw.value, (ast.List, ast.Tuple, ast.Set)):
                        values.extend(kw.value.elts)
        for value in values:
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                label = value.value.lower()
                if label in _ROLES:
                    note(label, value.lineno)
        if isinstance(node, ast.Attribute):
            for role in _ROLES:
                if node.attr == role.capitalize():
                    note(role, node.lineno)
        if isinstance(node, ast.Name):
            for role in _ROLES:
                if node.id == role.capitalize():
                    note(role, node.lineno)
        if isinstance(node, ast.Call):
            name = _call_name(node.func).lower()
            for role in _ROLES:
                if name in {role, f"run_{role}", f"start_{role}", f"{role}_main"}:
                    note(role, node.lineno)
    return lines


_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
_TRY = (ast.Try, ast.TryStar) if hasattr(ast, "TryStar") else (ast.Try,)
_WITH = (ast.With, ast.AsyncWith)


def _role_container(node):
    """These labels require a call proof, even if a handler has a role name."""
    if isinstance(node, ast.Dict):
        labels = node.keys
    elif isinstance(node, ast.Match):
        labels = [c.pattern.value for c in node.cases if isinstance(c.pattern, ast.MatchValue)]
    elif (isinstance(node, ast.If) and isinstance(node.test, ast.Compare)
          and len(node.test.ops) == 1 and isinstance(node.test.ops[0], ast.In)
          and isinstance(node.test.comparators[0], (ast.Tuple, ast.List, ast.Set))):
        labels = node.test.comparators[0].elts
    else:
        return False
    return any(isinstance(label, ast.Constant) and label.value in _ROLES for label in labels)


def _const_value(node):
    """Fold a plainly constant expression; (False, None) when not provable."""
    if isinstance(node, ast.Constant):
        return True, node.value
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        values = [_const_value(elt) for elt in node.elts]
        if all(ok for ok, _ in values):
            return True, tuple(value for _, value in values)
        return False, None
    if isinstance(node, ast.UnaryOp):
        ok, value = _const_value(node.operand)
        if not ok:
            return False, None
        try:
            if isinstance(node.op, ast.Not):
                return True, not value
            if isinstance(node.op, ast.USub):
                return True, -value
            if isinstance(node.op, ast.UAdd):
                return True, +value
        except TypeError:
            return False, None
        return False, None
    if isinstance(node, ast.BoolOp):
        values = [_const_value(value) for value in node.values]
        if not all(ok for ok, _ in values):
            return False, None
        folded = [value for _, value in values]
        return True, all(folded) if isinstance(node.op, ast.And) else any(folded)
    if isinstance(node, ast.Compare) and len(node.ops) == 1:
        left_ok, left = _const_value(node.left)
        right_ok, right = _const_value(node.comparators[0])
        if not (left_ok and right_ok):
            return False, None
        try:
            op = node.ops[0]
            if isinstance(op, ast.Eq):
                return True, left == right
            if isinstance(op, ast.NotEq):
                return True, left != right
            if isinstance(op, ast.Lt):
                return True, left < right
            if isinstance(op, ast.LtE):
                return True, left <= right
            if isinstance(op, ast.Gt):
                return True, left > right
            if isinstance(op, ast.GtE):
                return True, left >= right
            if isinstance(op, ast.In):
                return True, left in right
            if isinstance(op, ast.NotIn):
                return True, left not in right
        except TypeError:
            return False, None
    return False, None


def _statements(body):
    """Follow straight-line code, excluding plainly dead statements."""
    for stmt in body:
        if isinstance(stmt, ast.If):
            known, value = _const_value(stmt.test)
            if known:
                steps = _statements(stmt.body if value else stmt.orelse)
            else:
                steps = (stmt,)
        else:
            steps = (stmt,)
        for step in steps:
            yield step
            if isinstance(step, (ast.Return, ast.Raise)):
                return


def _direct_nodes(stmt):
    """Expressions of this statement, excluding nested blocks and callbacks."""
    if isinstance(stmt, (*_FUNCTIONS, ast.ClassDef, ast.Lambda, ast.Dict)):
        return
    yield stmt
    for node in ast.iter_child_nodes(stmt):
        if not isinstance(node, (ast.stmt, ast.match_case)):
            yield from _direct_nodes(node)


def _selector(node, env):
    """Use the full dotted selector and its binding, not just the last name."""
    base = node
    if isinstance(node, ast.Subscript):
        if not (isinstance(node.slice, ast.Constant) and node.slice.value == 1
                and _call_name(node.value) == "argv"):
            return None
        base = node.value
    elif _call_name(node) not in {"role", "command", "subcommand", "cmd", "mode"}:
        return None
    while isinstance(base, ast.Attribute):
        base = base.value
    if isinstance(base, ast.Name):
        return ast.dump(node), env.get(base.id)
    return None


def _handler_nodes(handler, env):
    """Follow local calls without walking into unused nested definitions."""
    pending, seen = [handler], set()

    def walk(statements):
        for stmt in _statements(statements):
            if isinstance(stmt, _TRY):
                yield from walk(stmt.body)
                for handler_case in stmt.handlers:
                    yield from walk(handler_case.body)
                yield from walk(stmt.orelse)
                yield from walk(stmt.finalbody)
                continue
            if isinstance(stmt, _WITH):
                yield from _direct_nodes(stmt)
                yield from walk(stmt.body)
                continue
            if isinstance(stmt, ast.If):
                yield from _direct_nodes(stmt)
                yield from walk(stmt.body)
                yield from walk(stmt.orelse)
                continue
            yield from _direct_nodes(stmt)

    while pending:
        func = pending.pop()
        if func in seen:
            continue
        seen.add(func)
        for node in walk(func.body):
            yield node
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                target = env.get(node.func.id)
                if isinstance(target, _FUNCTIONS):
                    pending.append(target)


def _static_dispatch(tree, roots, entry, wanted):
    """Pair role labels with calls on one selector in one reachable scope.

    Each group keeps the common code and only the selected handler's path.
    A role mentioned in another branch cannot supply its token evidence.
    """
    groups = {}
    module = {}
    pending = []
    seen = set()

    def bind(stmt, env):
        if isinstance(stmt, _FUNCTIONS):
            env[stmt.name] = stmt
        elif isinstance(stmt, (ast.Assign, ast.AnnAssign)):
            targets = stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]
            for target in targets:
                if isinstance(target, ast.Name):
                    env[target.id] = stmt.value

    for stmt in tree.body:
        bind(stmt, module)

    # The guard and main() have separate local namespaces.
    if isinstance(entry, _FUNCTIONS):
        pending.append((entry, entry.body, module))
        roots = [stmt for stmt in roots if stmt not in entry.body]
    if roots:
        pending.append((None, roots, module))
    while pending:
        scope, body, outer = pending.pop(0)
        if scope in seen:
            continue
        seen.add(scope)
        env = outer.copy()
        if isinstance(scope, _FUNCTIONS):
            for arg in (*scope.args.posonlyargs, *scope.args.args, *scope.args.kwonlyargs):
                env.pop(arg.arg, None)
        common = []

        def resolve(expr):
            return env.get(expr.id) if isinstance(expr, ast.Name) else expr

        def record(selector, label, handler, path):
            if not isinstance(label, ast.Constant) or label.value not in _ROLES:
                return
            key = _selector(selector, env)
            if not key:
                return
            # An explicit dispatch takes precedence over parser choices,
            # even when all of its targets are missing or empty.
            group = groups.setdefault((scope, key), {})
            if not isinstance(handler, _FUNCTIONS) or handler is scope:
                return
            if _body_empty(list(_statements(handler.body))):
                return
            binding = resolve(selector)
            if isinstance(binding, ast.Constant) and binding.value != label.value:
                return
            if label.value not in group:
                active = list(_handler_nodes(handler, module if handler in tree.body else env))
                group[label.value] = label.lineno, common + path + active

        def branch(selector, labels, statements):
            path = []

            def walk(items):
                for item in _statements(items):
                    if isinstance(item, _TRY):
                        walk(item.body)
                        for handler_case in item.handlers:
                            walk(handler_case.body)
                        walk(item.orelse)
                        walk(item.finalbody)
                        continue
                    if isinstance(item, _WITH):
                        path.extend(_direct_nodes(item))
                        walk(item.body)
                        continue
                    if isinstance(item, ast.If):
                        path.extend(_direct_nodes(item))
                        walk(item.body)
                        walk(item.orelse)
                        continue
                    nodes = list(_direct_nodes(item))
                    path.extend(nodes)
                    for call in nodes:
                        if isinstance(call, ast.Call):
                            for label in labels:
                                record(selector, label, resolve(call.func), path)

            walk(statements)

        def scan(statements):
            for stmt in _statements(statements):
                if isinstance(stmt, ast.Match):
                    for case in stmt.cases:
                        if isinstance(case.pattern, ast.MatchValue) and case.guard is None:
                            branch(stmt.subject, [case.pattern.value], case.body)
                    continue
                if isinstance(stmt, ast.If) and _role_container(stmt):
                    test = stmt.test
                    branch(test.left, test.comparators[0].elts, stmt.body)
                    scan(stmt.orelse)
                    continue
                if isinstance(stmt, _TRY):
                    scan(stmt.body)
                    for handler_case in stmt.handlers:
                        scan(handler_case.body)
                    scan(stmt.orelse)
                    scan(stmt.finalbody)
                    continue
                if isinstance(stmt, _WITH):
                    common.extend(_direct_nodes(stmt))
                    scan(stmt.body)
                    continue
                if isinstance(stmt, ast.If):
                    # Plainly dead branches never reach here: _statements
                    # already folded constant tests to the live side.
                    common.extend(_direct_nodes(stmt))
                    scan(stmt.body)
                    scan(stmt.orelse)
                    continue
                nodes = list(_direct_nodes(stmt))
                for call in nodes:
                    if not isinstance(call, ast.Call):
                        continue
                    target = resolve(call.func)
                    if isinstance(target, _FUNCTIONS):
                        context = module if target in tree.body else env.copy()
                        pending.append((target, target.body, context))
                        continue
                    if isinstance(target, ast.Subscript):
                        table, selector = resolve(target.value), target.slice
                    elif (isinstance(target, ast.Call) and isinstance(target.func, ast.Attribute)
                          and target.func.attr == "get" and len(target.args) == 1):
                        table, selector = resolve(target.func.value), target.args[0]
                    else:
                        continue
                    if isinstance(table, ast.Dict):
                        for label, value in zip(table.keys, table.values):
                            record(selector, label, resolve(value), nodes)
                bind(stmt, env)
                common.extend(nodes)

        scan(body)

    if not groups:
        return None, []
    # Prefer a complete pair. Ties retain source order without merging scopes.
    group = max(groups.values(), key=len)
    lines = {role: data[0] for role, data in group.items()}
    return lines, group[wanted][1] if wanted in group else []


def _facts(
    repo: Repo, rel: Path, entry_func: str | None = None, shared_role: str | None = None
) -> _Facts:
    text = repo.text(rel)
    if text is None:
        return _Facts(rel, False, 1, "", [], [], "file is unreadable")
    try:
        tree = ast.parse(text)
    except SyntaxError as exc:
        return _Facts(rel, False, exc.lineno or 1, "", [], [],
                      f"syntax error: {exc.msg}")
    defs = _definitions(tree)
    roots: list[ast.AST] = []
    main_line = 0
    main_kind = ""
    empty = False
    entry_node = defs.get(entry_func) if entry_func else None
    main_node = defs.get("main")
    guard_body: list[ast.stmt] = []
    guard_line = 0
    for node in tree.body:
        if isinstance(node, ast.If) and _is_main_guard(node.test):
            guard_body = node.body
            guard_line = node.lineno
    if entry_node is not None and isinstance(
        entry_node, (ast.FunctionDef, ast.AsyncFunctionDef)
    ):
        roots = list(_strip_docstring(entry_node.body))
        main_line, main_kind = entry_node.lineno, f"defines {entry_func}"
        empty = _body_empty(entry_node.body)
    elif isinstance(main_node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        roots = list(_strip_docstring(main_node.body))
        main_line, main_kind = main_node.lineno, "defines main"
        empty = _body_empty(main_node.body)
        # Guard code beyond calling main() is also entry code.
        extra = [
            stmt for stmt in guard_body
            if not (isinstance(stmt, ast.Expr)
                    and isinstance(stmt.value, ast.Call)
                    and _call_name(stmt.value.func) == "main")
        ]
        if extra and not _body_empty(extra):
            roots.extend(extra)
            empty = False
    elif guard_body:
        roots = list(guard_body)
        main_line, main_kind = guard_line, "__main__ guard"
        empty = _body_empty(guard_body)
    elif entry_func is None:
        app = _module_app(tree)
        if app is not None:
            name, node = app
            roots = [node.value]
            main_line, main_kind = node.lineno, f"module-level app `{name}` (ASGI/WSGI)"
    if not roots and not main_line:
        return _Facts(rel, False, 1, "", [], [], None)
    roots.extend(_module_values_used(tree, roots))
    nodes = _reachable_nodes(roots, defs)
    lines = _role_lines_in_nodes(nodes)
    if shared_role:
        dispatch, path = _static_dispatch(tree, roots, entry_node or main_node, shared_role)
        if dispatch is not None:
            lines, nodes = dispatch, path
    placeholders = _placeholder_names(tree)
    tokens = _tokens_in_nodes(nodes, placeholders)
    bindings = _import_bindings(tree, rel, repo.root)
    imports = _used_imports(nodes, bindings)
    return _Facts(
        rel=rel,
        has_main=True,
        main_line=main_line,
        main_kind=main_kind,
        tokens=tokens,
        imports=imports,
        error=None,
        empty_entry=empty,
        role_lines=lines,
    )


def _module_reachable(
    repo: Repo, rel: Path, wanted: frozenset[str] | None
) -> tuple[list[tuple[str, int]], list[tuple[Path, frozenset[str] | None]]]:
    """Tokens reachable from the wanted definitions of an imported module."""
    tree = _parse(repo, rel)
    if tree is None:
        return [], []
    defs = _definitions(tree)
    roots: list[ast.AST] = []
    if wanted is None:
        roots = list(tree.body)
    else:
        for name in wanted:
            node = defs.get(name)
            if node is not None:
                roots.append(node)
        if not roots:
            # Wanted name may be a module-level binding (e.g. a dataclass
            # instance or constant); only its defining statement counts.
            for node in tree.body:
                if isinstance(node, (ast.Assign, ast.AnnAssign)):
                    targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                    names = {
                        sub.id for target in targets for sub in ast.walk(target)
                        if isinstance(sub, ast.Name)
                    }
                    if names & set(wanted):
                        roots.append(node)
    nodes = _reachable_nodes(roots, defs)
    tokens = _tokens_in_nodes(nodes, _placeholder_names(tree))
    bindings = _import_bindings(tree, rel, repo.root)
    return tokens, _used_imports(nodes, bindings)


def _module_values_used(tree: ast.Module, roots: list[ast.AST]) -> list[ast.AST]:
    """Calls that build module-level names the entry code uses (one hop).

    ``app = factory_app()`` followed by ``uvicorn.run(app)`` in the
    ``__main__`` guard runs ``factory_app``; an unused module-level object
    contributes nothing.
    """
    used = {
        sub.id for root in roots for sub in ast.walk(root)
        if isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Load)
    }
    values: list[ast.AST] = []
    for node in tree.body:
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            targets = [node.target]
        else:
            continue
        if not isinstance(node.value, ast.Call) or node.value in roots:
            continue
        if any(isinstance(target, ast.Name) and target.id in used for target in targets):
            values.append(node.value)
    return values


def _module_app(tree: ast.Module) -> tuple[str, ast.stmt] | None:
    """Last module-level ``app``/``application`` bound to a call, as uvicorn serves it."""
    found: tuple[str, ast.stmt] | None = None
    for node in tree.body:
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            targets = [node.target]
        else:
            continue
        if not isinstance(node.value, ast.Call):
            continue
        for target in targets:
            if isinstance(target, ast.Name) and target.id in {"app", "application"}:
                found = (target.id, node)
    return found


def _is_main_guard(test: ast.AST) -> bool:
    if not isinstance(test, ast.Compare) or len(test.ops) != 1:
        return False
    if not isinstance(test.ops[0], (ast.Eq, ast.Is)):
        return False
    if len(test.comparators) != 1:
        return False
    return _is_dunder_name(test.left) and _is_main_string(test.comparators[0]) or (
        _is_main_string(test.left) and _is_dunder_name(test.comparators[0])
    )


def _is_dunder_name(node: ast.AST) -> bool:
    return isinstance(node, ast.Name) and node.id == "__name__"


def _is_main_string(node: ast.AST) -> bool:
    return isinstance(node, ast.Constant) and node.value == "__main__"


def _placeholder_names(tree: ast.AST) -> set[str]:
    """Names bound only to constants (``wallet = None``) in this file."""
    constant_bound: set[str] = set()
    real_bound: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                real_bound.add(alias.asname or alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                real_bound.add(alias.asname or alias.name)
        elif isinstance(node, ast.arg):
            real_bound.add(node.arg)
        elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            value = node.value
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                for sub in ast.walk(target):
                    if isinstance(sub, ast.Name):
                        if isinstance(value, ast.Constant) and not isinstance(
                            node, ast.AugAssign
                        ):
                            constant_bound.add(sub.id)
                        else:
                            real_bound.add(sub.id)
        elif isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)):
            for sub in ast.walk(node.target):
                if isinstance(sub, ast.Name):
                    real_bound.add(sub.id)
        elif isinstance(node, ast.withitem) and node.optional_vars is not None:
            for sub in ast.walk(node.optional_vars):
                if isinstance(sub, ast.Name):
                    real_bound.add(sub.id)
    return constant_bound - real_bound


def _local_imports(tree: ast.AST, importer: Path, root: Path) -> list[Path]:
    found: list[Path] = []
    seen: set[Path] = set()

    def add(path: Path | None) -> None:
        if path is None or path in seen or path.suffix.lower() != ".py":
            return
        if not (root / path).is_file():
            return
        seen.add(path)
        found.append(path)

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                add(_resolve_module(alias.name, importer, root))
        elif isinstance(node, ast.ImportFrom):
            for path in _resolve_from(node, importer, root):
                add(path)
    return found


def _resolve_from(node: ast.ImportFrom, importer: Path, root: Path) -> list[Path]:
    level = node.level or 0
    paths: list[Path] = []
    if level:
        # importer is repo-relative; resolve purely in relative space.
        # src/demo/miner.py + `from .engine import run` -> src/demo/engine.py
        parts = list(importer.parent.parts)
        if parts == ["."]:
            parts = []
        up = level - 1
        if up > len(parts):
            return []  # relative import beyond the package/repo root
        base_parts = parts[: len(parts) - up] if up else parts
        rel_base = Path(*base_parts) if base_parts else Path(".")
        if node.module:
            rel_base = rel_base / Path(*node.module.split("."))
        paths.extend(_module_files(rel_base))
        for alias in node.names:
            if alias.name != "*":
                paths.extend(_module_files(rel_base / alias.name))
        return [p for p in paths if (root / p).is_file()]
    if node.module:
        paths.extend(_existing(_resolve_module(node.module, importer, root)))
        for alias in node.names:
            if alias.name != "*":
                paths.extend(
                    _existing(
                        _resolve_module(f"{node.module}.{alias.name}", importer, root)
                    )
                )
    return paths


def _existing(path: Path | None) -> list[Path]:
    return [] if path is None else [path]


def _resolve_module(module: str, importer: Path, root: Path) -> Path | None:
    parts = [part for part in module.split(".") if part]
    if not parts:
        return None
    rel = Path(*parts)
    candidates = [
        *_module_files(rel),
        *_module_files(Path("src") / rel),
        importer.parent / f"{parts[-1]}.py",
        importer.parent / parts[-1] / "__init__.py",
    ]
    for candidate in candidates:
        if (root / candidate).is_file():
            return candidate
    suffix = "/".join(parts) + ".py"
    matches = [
        path
        for path in _python_under(root)
        if path.as_posix().endswith(suffix)
        or path.as_posix().endswith("/".join(parts) + "/__init__.py")
    ]
    if len(matches) == 1:
        return matches[0]
    return None


def _module_files(rel: Path) -> list[Path]:
    if rel.as_posix() in {"", "."}:
        return [Path("__init__.py")]
    if rel.suffix == ".py":
        return [rel]
    return [rel.with_suffix(".py"), rel / "__init__.py"]


def _python_under(root: Path) -> list[Path]:
    found: list[Path] = []
    for path in root.rglob("*.py"):
        if any(
            part in {".git", "venv", ".venv", "__pycache__", "site-packages",
                     "auditor-tool"}
            for part in path.parts
        ):
            continue
        if path.is_symlink():
            continue
        try:
            found.append(path.relative_to(root))
        except ValueError:
            continue
    return found
