"""Locate miner/validator entrypoints and check entry evidence with the AST.

Evidence must be reachable from the actual entry (``main``, a ``__main__``
guard, an explicitly named entrypoint, a console command, or the program that a
launch file or a documented command starts): an empty ``main`` (only
pass/docstring/``raise NotImplementedError``) never passes, and an uncalled
helper whose name merely contains ``protocol`` (or any other token) is not
evidence. Tokens (wallet/metagraph/axon/dendrite/protocol/reward) count only
when referenced from reachable code, or from a local module binding that
reachable code actually uses.

Three ways lead to a program. Its own name: role files (miner.py, miners.py,
run_miner.py...), role folders (miner/main.py, src/demo/validator/cli.py) and
console commands named after the role. A command that starts it for the role, in
a launch file or a document (auditor.launchers, auditor.documents). A shared
dispatcher (neuron.py, cli.py, main.py, app.py) that takes the role as a
subcommand; it must prove each role in reachable code (argparse
choice/add_parser, a click or typer command, role comparison, or a
Miner/Validator class/handler actually referenced). Literal mappings, match
cases and membership branches need calls to non-empty handlers on the same
selector. A docstring or README command alone does not prove dispatch.

Where a program shows but Python evidence cannot judge it (native code, a
container image, a separate repository, see auditor.signs), the result is
``unsupported``: a warning that says what to look at, no hard fail. An empty or
unrelated program never gets that, nor does a documented file that is missing.
Layouts these rules cannot see can be named explicitly with ``--entrypoint``,
``--miner-entrypoint`` and ``--validator-entrypoint``.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

from auditor.commands import RoleCommand, role_commands
from auditor.files import Repo, entry_excluded, posix
from auditor.imports import FUNCTIONS as _FUNCTIONS
from auditor.imports import call_name, defined, import_bindings, locate
from auditor.launchers import NOT_THE_ROLE, Start, console_commands, role_in, stand_in, words_of
from auditor.model import Evidence, evidence
from auditor.signs import (
    RoleStarts, all_starts, foreign, native_sign, role_starts, shown, unfollowed_sign, weak_signs,
)
from auditor.weights import DEFINED, WEIGHT_WORDS, weight_setting

AUTH_TOKENS = ("wallet", "metagraph", "axon", "dendrite", "protocol", "reward")
CHAIN_TOKENS = ("wallet", "metagraph", "axon", "dendrite")
ROLE_LOCATIONS = ("root", "neurons/", "scripts/", "package", "src/")
# What a caller says of a role that has no program in this repository.
NO_PROGRAM: tuple[None, None] = (None, None)
_ROLES = ("miner", "validator")


@dataclass(frozen=True)
class EntryResult:
    ok: bool
    summary: str
    evidence: tuple[Evidence, ...]
    # True when something shows the program but static Python evidence cannot
    # judge it (native code, an image, another repository): no missing entry.
    unsupported: bool = False


@dataclass
class _Candidate:
    rel: Path
    shared: bool
    entry_func: str | None = None
    source: str = "layout"
    start: Start | None = None  # the command that starts it for the role
    own: bool = False  # its own name, or the caller, says the role


@dataclass
class _Facts:
    rel: Path
    has_main: bool
    main_line: int
    main_kind: str
    nodes: list[ast.AST]  # what the entry reaches in its own file
    error: str | None
    empty_entry: bool = False
    role_lines: dict[str, int] = field(default_factory=dict)


def evaluate_entry(
    repo: Repo, role: str, explicit: str | Path | None = None,
    role_explicit: tuple[Path, str | None] | tuple[None, None] | None = None,
) -> EntryResult:
    if role_explicit == NO_PROGRAM:
        return EntryResult(
            ok=False,
            summary=(
                f"Not checked: --{role}-entrypoint none says that this repository "
                f"holds no {role} program. Verify manually how {role}s take part."
            ),
            evidence=(evidence(".", 0, "stated by whoever ran the audit"),),
            unsupported=True,
        )
    starts = role_starts(repo, role)
    candidates = _candidates(repo, role, explicit, role_explicit, starts)
    named = explicit is not None or role_explicit is not None
    failures: dict[Evidence, None] = {}
    unclear: EntryResult | None = None
    hollow = named  # a file that has to be the program is none: no sign excuses that
    idle = False  # a command starts a program that does nothing with the subnet
    for cand in candidates:
        result = _authenticate(repo, cand, role)
        if result.ok:
            return result
        if result.unsupported:
            unclear = unclear or result
            continue
        failures.update(dict.fromkeys(result.evidence))
        if not cand.shared:
            idle = True
            hollow = hollow or cand.own or role_in(cand.rel.stem) == role
    if not named and (found := unclear or _sign(repo, role, starts, hollow, idle)):
        return found
    lost = tuple(shown(start, role) for start in starts.missing[:3])
    if candidates:
        files = len({cand.rel for cand in candidates})
        summary = (
            f"No {role} entrypoint evidence found. "
            f"Found {files} candidate file(s) without a non-empty "
            f"entry, a reachable {role} role dispatch, or a reachable "
            "reference to wallet, metagraph, axon, dendrite, protocol, "
            "or reward."
        )
        return EntryResult(ok=False, summary=summary, evidence=(*tuple(failures)[:8], *lost))
    summary = (
        f"No {role} entrypoint evidence found. "
        f"Looked for {role}.py, {role}s.py, run_{role}.py, start_{role}.py, "
        f"a {role}/ folder, console commands, a shared neuron.py/cli.py/main.py "
        f"dispatcher taking a {role} subcommand, and the programs that launch "
        f"files and documented commands start. Name a program elsewhere with "
        f"--{role}-entrypoint PATH; if this repository holds none by design, "
        f"say --{role}-entrypoint none."
    )
    nothing = evidence(".", 0, f"no {role} entrypoint in {', '.join(ROLE_LOCATIONS)}")
    return EntryResult(ok=False, summary=summary, evidence=lost or (nothing,))


def _sign(repo: Repo, role: str, starts: RoleStarts, hollow: bool, idle: bool) -> EntryResult | None:
    """The clearest sign of a program that static Python evidence cannot judge."""
    if hollow:
        return None
    sign = unfollowed_sign(role, starts) or (None if idle else native_sign(repo, role, named=True))
    if sign is None and role == "validator" and (found := _weight_setter(repo)):
        return found
    if sign is None and not idle:
        if found := _under_a_heading(repo, role, starts):
            return found
        sign = next(weak_signs(repo, role, starts), None)
    return EntryResult(False, sign.summary, sign.evidence, unsupported=True) if sign else None


def _weight_setter(repo: Repo) -> EntryResult | None:
    """A program that no name ties to a role, but that is started and sets weights."""
    programs: dict[tuple[Path, str | None], Evidence | None] = {}
    for start in all_starts(repo):
        if start.role is None and start.target is not None and not start.helper:
            what = "documented command" if start.kind == "document" else start.kind
            launched = evidence(posix(start.path), start.line, f"{what} starts it")
            programs.setdefault((start.target, start.func), launched)
    for script, rel, func in _console_programs(repo):
        if not NOT_THE_ROLE & words_of(script):
            programs.setdefault((rel, func), None)
    for (rel, func), launched in programs.items():
        if stand_in(rel) or entry_excluded(rel):
            continue
        facts = _facts(repo, rel, func, run=func is None)
        if facts.error or not facts.has_main or facts.empty_entry:
            continue
        for where, nodes in _spread(repo, facts.rel, facts.nodes):
            if not WEIGHT_WORDS.search(repo.text(where) or ""):
                continue
            hits = [(hit[0], node.lineno, hit[1]) for node in nodes if (hit := weight_setting(node))]
            if hits and min(hits)[0] < DEFINED:
                path = posix(facts.rel)
                return EntryResult(
                    ok=False,
                    summary=(
                        f"Nothing here is named validator, but {path} is started and sets weights, which "
                        "is the validator's job; verify manually that it is the validator, or name it "
                        f"with --validator-entrypoint {path}."
                    ),
                    evidence=(
                        evidence(path, facts.main_line, f"program {facts.main_kind}"),
                        evidence(posix(where), min(hits)[1], min(hits)[2]),
                        *([launched] if launched else []),
                    ),
                    unsupported=True,
                )
    return None


def _under_a_heading(repo: Repo, role: str, starts: RoleStarts) -> EntryResult | None:
    """A documented command that only its heading ties to the role."""
    for start in starts.hinted:
        items = [shown(start, role)]
        if start.target is not None:
            facts = _facts(repo, start.target, start.func, run=start.func is None)
            if facts.error or not facts.has_main or facts.empty_entry:
                continue
            reached = list(_spread(repo, facts.rel, facts.nodes))
            if not (_first_tokens(repo, reached) or _first_network(repo, reached)):
                continue
            items.append(evidence(posix(facts.rel), facts.main_line, "the program it starts"))
        return EntryResult(
            ok=False,
            summary=(
                f"Only a heading in {posix(start.path)} ties a command to the {role}: neither the command "
                "nor the program it starts names the role; verify manually that it runs the "
                f"{role}, or name the program with --{role}-entrypoint PATH."
            ),
            evidence=tuple(items),
            unsupported=True,
        )
    return None


def _candidates(
    repo: Repo, role: str, explicit: str | Path | None,
    role_explicit: tuple[Path, str | None] | None, starts: RoleStarts,
) -> list[_Candidate]:
    """The files to look at: named by the caller, named after the role, started for it, shared."""
    direct = {
        role, f"{role}s", f"run_{role}", f"start_{role}", f"{role}_main",
        f"run_{role}s", f"start_{role}s",
    }
    shared = {
        "neuron", "neurons", "run_neuron", "start_neuron", "neuron_main",
        "cli", "main", "app",
    }
    by_caller: list[_Candidate] = []
    by_name: list[_Candidate] = []
    by_start: list[_Candidate] = []
    for_both: list[_Candidate] = []
    if role_explicit is not None:
        rel, func = role_explicit
        by_caller.append(_Candidate(Path(rel), shared=False, entry_func=func, own=True,
                                    source=f"--{role}-entrypoint"))
    if explicit is not None:
        rel = Path(explicit)
        by_caller.append(_Candidate(rel, shared=rel.stem.lower() not in direct, source="--entrypoint"))
    started = {start.target: start for start in reversed(starts.followed) if start.by != "argument"}
    for script, rel, func in _console_programs(repo, role):
        # "deploy-miner" is how miners take part, "validator-dashboard" is not the validator.
        own = role in script.lower() and not NOT_THE_ROLE & words_of(script)
        cand = _Candidate(rel, shared=not own, entry_func=func, own=own,
                          source=f"console command {script}", start=started.get(rel) if own else None)
        (by_name if own else for_both).append(cand)
    for rel in repo.py_files():
        if entry_excluded(rel) or stand_in(rel) or foreign(repo, rel, role):
            continue
        stem = rel.stem.lower()
        if (_role_directory(rel) == role and stem in _ROLE_DIR_ENTRIES) or stem in direct:
            start = started.get(rel)
            cand = _Candidate(rel, shared=False, own=True, entry_func=start.func if start else None, start=start)
        elif stem in shared or stem == "__main__":
            cand = _Candidate(rel, shared=True)
        else:
            continue
        if _location_kind(repo, rel) is not None:
            (for_both if cand.shared else by_name).append(cand)
    for start in starts.followed:
        by_start.append(_Candidate(start.target, shared=start.by == "argument", entry_func=start.func,
                                   source=f"started by {posix(start.path)}", start=start))
    by_name.sort(key=lambda cand: (cand.start is None, cand.rel.as_posix(), cand.entry_func is None))
    for_both.sort(key=lambda cand: (cand.rel.as_posix(), cand.entry_func is None))
    unique: dict[tuple[Path, bool, str | None], _Candidate] = {}
    for cand in (*by_caller, *by_name, *by_start, *for_both):
        unique.setdefault((cand.rel, cand.shared, cand.entry_func), cand)
    return list(unique.values())


def _console_programs(repo: Repo, role: str | None = None) -> list[tuple[str, Path, str | None]]:
    """(command, file, function) of the console commands this subnet installs; stand-ins are left out."""
    found: list[tuple[str, Path, str | None]] = []
    for script, (module, func, home) in console_commands(repo).items():
        config = home / "pyproject.toml"
        if foreign(repo, config, role):
            continue
        rel = repo.find_module(module, config)
        if rel is not None and not stand_in(rel) and not stand_in(Path(script)):
            found.append((script, rel, func))
    return found


_ROLE_DIR_ENTRIES = {
    "main", "__main__", "run", "app", "asgi", "wsgi", "server", "cli", "neuron", "service", "start",
}


def _role_directory(rel: Path) -> str | None:
    """Role of the folder that holds rel: miner/, neurons/validators/, src/demo/miner/."""
    if not 2 <= len(rel.parts) <= 4:
        return None
    folder = rel.parent.name.lower()
    return next((role for role in _ROLES if folder in {role, f"{role}s"}), None)


def _location_kind(repo: Repo, rel: Path) -> str | None:
    project = next((folder for folder in rel.parents if folder != Path(".")
                    and folder / "pyproject.toml" in repo.once("files", lambda repo: frozenset(repo.files))), None)
    parts = rel.relative_to(project).parts if project else rel.parts
    if len(parts) == 1:
        return "project" if project else "root"
    if len(parts) == 2 and _role_directory(rel) is not None:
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
    rel, func, start = cand.rel, cand.entry_func, cand.start
    if func and defined(repo, rel, func) is None and (home := locate(repo, rel, ast.Name(func))):
        rel, func = home.path, home.name  # the console command's file only imports it
    path = posix(rel)
    by_start = start is not None and not cand.own
    by_command = cand.source.startswith("console command")
    location = cand.source if by_start or by_command else _location_kind(repo, rel) or cand.source
    launched = [shown(start, role)] if by_start else []
    if cand.shared:
        commands = role_commands(repo, rel, func, role)
        for command in sorted(commands, key=lambda c: start is None or c.label not in start.args):
            if (result := _by_command(repo, command, role, location, start)) is not None:
                return result
    facts = _facts(repo, rel, func, role if cand.shared else None, run=start is not None and func is None)

    def refuse(line: int, message: str) -> EntryResult:
        return EntryResult(
            ok=False,
            summary=f"{path} has no usable {role} entrypoint evidence.",
            evidence=(evidence(path, line, message),),
        )

    if facts.error:
        return refuse(facts.main_line or 1, facts.error)
    if not facts.has_main:
        return refuse(1, "file does not define main and has no __main__ guard")
    if facts.empty_entry:
        return refuse(facts.main_line, "entry body is empty (only pass/docstring/"
                      "NotImplementedError); an empty main is not entrypoint evidence")
    role_line = facts.role_lines.get(role) if cand.shared else None
    if cand.shared and not role_line and start is None:
        return refuse(facts.main_line, f"shared dispatcher has no reachable {role} "
                      "subcommand/choice, role comparison, or "
                      f"{role.capitalize()} handler (docstring/README "
                      "usage alone does not prove dispatch)")
    entry = evidence(path, facts.main_line, f"{role} entrypoint {facts.main_kind} ({location})")
    tokens = _first_tokens(repo, _spread(repo, rel, facts.nodes))
    if tokens is None:
        network = _first_network(repo, _spread(repo, rel, facts.nodes)) if start is not None else None
        if network is None:
            return refuse(facts.main_line, "entrypoint has a non-empty entry but no reachable "
                          "reference to wallet, metagraph, axon, dendrite, "
                          "protocol, or reward (uncalled helpers do not count)")
        return _only_network(role, path, (entry, network, shown(start, role)))
    if cand.shared and not role_line:
        return EntryResult(
            ok=False,
            summary=(
                f"A command starts {path} and names the {role} only in an argument; the code there does "
                f"not show the role, so verify manually that it runs the {role}."
            ),
            evidence=(*launched, evidence(path, facts.main_line, f"the program it starts {facts.main_kind}")),
            unsupported=True,
        )
    items = [entry]
    if role_line:
        items.append(evidence(path, role_line, f"{role} subcommand/role dispatch in shared entrypoint"))
    items.append(_token_evidence(rel, tokens))
    return EntryResult(
        ok=True,
        summary=f"Entrypoint evidence found for {role} at {path} ({location}).",
        evidence=(*items, *launched),
    )


def _by_command(
    repo: Repo, command: RoleCommand, role: str, location: str, start: Start | None
) -> EntryResult | None:
    """A click or typer command for the role, when what it runs reaches the subnet's objects."""
    def reached() -> Iterator[tuple[Path, list[ast.AST]]]:
        for rel, function in command.functions:
            yield from _spread(repo, rel, _reachable_nodes([function], _definitions(repo.tree(rel))))

    path = posix(command.path)
    label = command.label if re.fullmatch(r"[\w -]{1,40}", command.label) else role
    entry = evidence(path, command.line, f"{role} command `{label}` ({location})")
    launched = [shown(start, role)] if start is not None else []
    # "validate" alone can check a file; a command that a launch file uses cannot.
    clear = command.named or (start is not None and command.label in start.args)
    tokens = _first_tokens(repo, reached(), AUTH_TOKENS if clear else CHAIN_TOKENS)
    if tokens is not None:
        return EntryResult(
            ok=True,
            summary=f"Entrypoint evidence found for {role} at {path} ({location}).",
            evidence=(entry, _token_evidence(command.path, tokens), *launched),
        )
    network = _first_network(repo, reached()) if start is not None else None
    return _only_network(role, path, (entry, network, *launched)) if network else None


def _only_network(role: str, path: str, items: tuple[Evidence, ...]) -> EntryResult:
    return EntryResult(
        ok=False,
        summary=(
            f"{path} is started for the {role} and talks to the network, but reaches none of wallet, "
            "metagraph, axon, dendrite, protocol, or reward; verify manually that it is the "
            f"{role}'s program."
        ),
        evidence=items,
        unsupported=True,
    )


def _token_evidence(entry: Path, tokens: tuple[Path, list[tuple[str, int, int]]]) -> Evidence:
    rel, hits = tokens
    names = ", ".join(sorted({name for name, _line, _rank in hits}))
    what = "reachable code references" if rel == entry else "used imported module references"
    _rank, line = min((rank, line) for _name, line, rank in hits)
    return evidence(posix(rel), line, f"{what} {names}")


def _spread(repo: Repo, rel: Path, nodes: list[ast.AST]) -> Iterator[tuple[Path, list[ast.AST]]]:
    """The code that is reached, file by file: the entry's own, then the local modules two imports deep."""
    yield rel, nodes
    seen: set[tuple[Path, frozenset[str] | None]] = {(rel, None)}
    queue = [(child, wanted, 1) for child, wanted in _imports_of(repo, rel, nodes)]
    while queue:
        child, wanted, depth = queue.pop(0)
        for home, names in _homes(repo, child, wanted):
            if (home, names) in seen:
                continue
            seen.add((home, names))
            nodes = _wanted_nodes(repo, home, names)
            yield home, nodes
            if depth < 2:
                queue.extend((path, used, depth + 1) for path, used in _imports_of(repo, home, nodes))


def _imports_of(repo: Repo, rel: Path, nodes: list[ast.AST]) -> list[tuple[Path, frozenset[str] | None]]:
    return _used_imports(nodes, import_bindings(repo, rel))


def _homes(repo: Repo, rel: Path, wanted: frozenset[str] | None) -> list[tuple[Path, frozenset[str] | None]]:
    """The files that define the wanted names: a package often only hands them on."""
    if wanted is None:
        return [(rel, None)]
    here: set[str] = set()
    elsewhere: list[tuple[Path, frozenset[str] | None]] = []
    for name in sorted(wanted):
        home = locate(repo, rel, ast.Name(name))
        if home is None or home.path == rel:
            here.add(name)
        else:
            elsewhere.append((home.path, frozenset({home.name})))
    return [*([(rel, frozenset(here))] if here else []), *elsewhere]


def _first_tokens(
    repo: Repo, reached: Iterator[tuple[Path, list[ast.AST]]] | list, wanted: tuple[str, ...] = AUTH_TOKENS
) -> tuple[Path, list[tuple[str, int, int]]] | None:
    """The first file whose reached code names one of the subnet's objects."""
    for rel, nodes in reached:
        tree = repo.tree(rel)
        hits = _tokens_in_nodes(nodes, _placeholder_names(tree) if tree is not None else set())
        hits = [hit for hit in hits if hit[0] in wanted]
        if hits:
            return rel, hits
    return None


_NETWORK = {
    "aiohttp", "fastapi", "flask", "grpc", "http", "httpx", "nats", "pika", "quart", "requests", "sanic",
    "socket", "socketio", "starlette", "tornado", "urllib", "urllib3", "uvicorn", "websocket", "websockets",
    "zmq",
}


def _first_network(repo: Repo, reached: Iterator[tuple[Path, list[ast.AST]]] | list) -> Evidence | None:
    """The first place where the reached code uses a network library."""
    for rel, nodes in reached:
        tree = repo.tree(rel)
        names: dict[str, str] = {}
        for node in ast.walk(tree) if tree is not None else ():
            if isinstance(node, ast.Import):
                names.update({alias.asname or alias.name.split(".")[0]: alias.name for alias in node.names})
            elif isinstance(node, ast.ImportFrom) and not node.level and node.module:
                names.update({alias.asname or alias.name: node.module for alias in node.names})
        hits = [(node.lineno, names[node.id].split(".")[0]) for node in nodes
                if isinstance(node, ast.Name) and names.get(node.id, "").split(".")[0] in _NETWORK]
        if hits:
            line, library = min(hits)
            return evidence(posix(rel), line, f"reachable code uses {library}")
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
            name = call_name(exc.func)
        elif isinstance(exc, (ast.Name, ast.Attribute)):
            name = call_name(exc)
        return name == "NotImplementedError"
    return False


def _body_empty(body: list[ast.stmt]) -> bool:
    stmts = _strip_docstring(body)
    return all(_is_trivial_stmt(stmt) for stmt in stmts)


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
                called = [defs.get(call_name(sub.func))]
                # Thread(target=run), parser.set_defaults(func=run): handed on to be called
                for arg in (*sub.args, *(keyword.value for keyword in sub.keywords)):
                    if isinstance(arg, ast.Name) and getattr(defs.get(arg.id), "col_offset", 1) == 0:
                        called.append(defs[arg.id])
                for target in called:
                    if target is not None and id(target) not in visited_defs:
                        visited_defs.add(id(target))
                        queue.append(target)
    return out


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
) -> list[tuple[str, int, int]]:
    """The subnet's objects that the code names: which, the line, and how well the line shows it.

    ``bt.Wallet(...)`` shows it best, then ``self.wallet`` or ``load_wallet()``, then ``wallet_name``.
    """
    hits: list[tuple[str, int, int]] = []
    for node in nodes:
        name = ""
        if isinstance(node, ast.Name):
            name = node.id
            if name in placeholders:
                continue
        elif isinstance(node, ast.Attribute):
            name = node.attr
        elif isinstance(node, ast.Call):
            name = call_name(node.func)
        if not name:
            continue
        line = getattr(node, "lineno", 0) or 0
        lowered = name.lower()
        for token in AUTH_TOKENS:
            if token in lowered and line:
                called = isinstance(node, ast.Call)
                hits.append((token, line, (token != lowered) + (not called)))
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
            method = call_name(node.func)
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
            name = call_name(node.func).lower()
            for role in _ROLES:
                if name in {role, f"run_{role}", f"start_{role}", f"{role}_main"}:
                    note(role, node.lineno)
    return lines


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
                and call_name(node.value) == "argv"):
            return None
        base = node.value
    elif call_name(node) not in {"role", "command", "subcommand", "cmd", "mode"}:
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
    repo: Repo, rel: Path, entry_func: str | None = None, shared_role: str | None = None, run: bool = False
) -> _Facts:
    """What the entry of a file is and what it reaches; ``run``: a command runs the file itself."""
    tree = repo.tree(rel)
    if tree is None:
        line, reason = repo.syntax_error(rel) or (1, "")
        return _Facts(rel, False, line, "", [], f"syntax error: {reason}" if reason else "file is unreadable")
    defs = _definitions(tree)
    roots: list[ast.AST] = []
    main_line = 0
    main_kind = ""
    empty = False
    entry_node = defs.get(entry_func) if entry_func else None
    made = _built(tree).get(entry_func) if entry_func and entry_node is None else None
    main_node = defs.get("main")
    guard_body: list[ast.stmt] = []
    guard_line = 0
    for node in tree.body:
        if isinstance(node, ast.If) and _is_main_guard(node.test):
            guard_body = node.body
            guard_line = node.lineno
    if isinstance(entry_node, _FUNCTIONS):
        roots = list(_strip_docstring(entry_node.body))
        main_line, main_kind = entry_node.lineno, f"defines {entry_func}"
        empty = _body_empty(entry_node.body)
    elif made is not None:
        roots = [made]
        main_line, main_kind = made.lineno, f"module-level app `{entry_func}`"
    elif isinstance(main_node, _FUNCTIONS):
        roots = list(_strip_docstring(main_node.body))
        main_line, main_kind = main_node.lineno, "defines main"
        empty = _body_empty(main_node.body)
        # Guard code beyond calling main() is also entry code.
        extra = [
            stmt for stmt in guard_body
            if not (isinstance(stmt, ast.Expr)
                    and isinstance(stmt.value, ast.Call)
                    and call_name(stmt.value.func) == "main")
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
        code = _module_code(tree) if run or rel.name == "__main__.py" else []
        if code:
            roots = list(code)
            main_line, main_kind = code[0].lineno, "top-level code"
        elif app is not None:
            name, node = app
            roots = [node.value]
            main_line, main_kind = node.lineno, f"module-level app `{name}` (ASGI/WSGI)"
    if not roots and not main_line:
        return _Facts(rel, False, 1, "", [], None)
    used = _names_used(roots) | ({entry_func} if entry_func else set())
    roots.extend(value for name, value in _built(tree).items() if name in used and value not in roots)
    if shared_role is None and (registered := _registered(tree, used)):
        roots.extend(registered)
        empty = empty and all(isinstance(node, _FUNCTIONS) and _body_empty(node.body) for node in registered)
    nodes = _reachable_nodes(roots, defs)
    lines = _role_lines_in_nodes(nodes)
    if shared_role:
        dispatch, path = _static_dispatch(tree, roots, entry_node or main_node, shared_role)
        if dispatch is not None:
            lines, nodes = dispatch, path
    return _Facts(
        rel=rel,
        has_main=True,
        main_line=main_line,
        main_kind=main_kind,
        nodes=nodes,
        error=None,
        empty_entry=empty,
        role_lines=lines,
    )


def _wanted_nodes(repo: Repo, rel: Path, wanted: frozenset[str] | None) -> list[ast.AST]:
    """What the wanted definitions of an imported module reach in it."""
    tree = repo.tree(rel)
    if tree is None:
        return []
    defs = _definitions(tree)
    if wanted is None:
        return _reachable_nodes(list(tree.body), defs)
    roots: list[ast.AST] = [defs[name] for name in sorted(wanted) if name in defs]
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
    return _reachable_nodes([*roots, *_registered(tree, set(wanted))], defs)


def _names_used(roots: list[ast.AST]) -> set[str]:
    """Names that the code reads, also as ``"module:app"`` for a server that imports it."""
    used: set[str] = set()
    for node in (sub for root in roots for sub in ast.walk(root)):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            used.add(node.id)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            if len(node.value) < 200 and (match := re.fullmatch(r"[\w.]*:([A-Za-z_]\w*)", node.value)):
                used.add(match[1])
    return used


def _built(tree: ast.Module) -> dict[str, ast.Call]:
    """Module-level names bound to a call, with that call.

    ``app = factory_app()`` followed by ``uvicorn.run(app)`` in the
    ``__main__`` guard runs ``factory_app``; an unused module-level object
    contributes nothing.
    """
    found: dict[str, ast.Call] = {}
    for node in tree.body:
        if isinstance(node, (ast.Assign, ast.AnnAssign)) and isinstance(node.value, ast.Call):
            for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                if isinstance(target, ast.Name):
                    found[target.id] = node.value
    return found


_REGISTERS = {
    "api_route", "before_serving", "callback", "command", "delete", "get", "group", "middleware", "on_event",
    "patch", "post", "put", "route", "task", "websocket", "while_serving",
}


def _registered(tree: ast.Module, used: set[str]) -> list[ast.AST]:
    """What runs through the used objects: ``@app.get("/x")`` functions and ``app.include_router(x)`` calls."""
    objects = used & (set(_built(tree)) | {node.name for node in tree.body if isinstance(node, _FUNCTIONS)})

    def on_object(node: ast.AST) -> bool:
        func = node.func if isinstance(node, ast.Call) else node
        return isinstance(func, ast.Attribute) and getattr(func.value, "id", None) in objects

    found: list[ast.AST] = []
    for node in tree.body:
        if isinstance(node, _FUNCTIONS):
            if any(on_object(deco) and call_name(deco) in _REGISTERS for deco in node.decorator_list):
                found.append(node)
        elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Call) and on_object(node.value):
            found.append(node)
    return found


def _module_code(tree: ast.Module) -> list[ast.stmt]:
    """The statements that do something when the file itself is run."""
    aside = (ast.Import, ast.ImportFrom, *_FUNCTIONS, ast.ClassDef)
    return [stmt for stmt in tree.body
            if not isinstance(stmt, aside) and any(isinstance(node, ast.Call) for node in ast.walk(stmt))]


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
