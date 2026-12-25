"""``migrate verify``: is a migrated tree done, still in progress, or broken by the migration?

The tree is rescanned and its Python files compiled (``compile(...,
dont_inherit=True)``: nothing is imported or run). With a baseline, a copy of
the code before the migration, verify also reports what the migration
introduced: findings beyond the baseline's, and files that compiled there and no
longer do. And when the baseline logged through ``bt.logging``, standard logging
must now be configured where the program starts (``logsetup``), or INFO and
DEBUG messages are not shown.

Every scaffold file goes through the integrity check
(``integrity.check_scaffold``), whatever its size: a file that carries the
scaffold marker or a scaffold name, and with a baseline every file ``apply
--scaffold`` would generate for it. With a baseline such a file that is gone is
listed as missing (the verification cannot pass), and a server that lost a
route the baseline serves fails. Any non-test Python file that assigns to
``bittensor.http_auth`` fails too, and so, with a baseline, does a copy of the
bittensor package that the baseline did not have: run from the repository it
would be imported instead of the installed SDK. And with a baseline, a file
that imports a module the migration deleted fails: the import raises when the
program runs (retiring the bittensor 10 protocol module is the usual cause).

The adapter's files are this tool's, so none of this looks into them. An adapter that was
changed, or that an import does not find, fails (``scan.adapter.problems``). A file that logs
through the adapter needs no standard logging.
"""

from __future__ import annotations

import ast
import sys
import warnings
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from operator import attrgetter
from pathlib import Path

from auditor.files import MAX_BYTES, Repo, load_repo, posix
from auditor.model import Evidence, evidence
from auditor.secrets import safe_snippet

from .adapted import own_code
from .integrity import IntegrityProblem, check_scaffold, named_kind, patches_http_auth, scaffold_kind, server_routes
from .logsetup import LoggingSetup, find_logging_setup
from .notes import needed_imports
from .scaffold import output_paths, route_names, select_synapses
from .scan import PACKAGE, Finding, ScanResult, Sdk, _in_tests, load_sdk, scan_repo
from .synapses import find_protocol

_PYTHON = f"{sys.version_info.major}.{sys.version_info.minor}"
_LOG_RULES = frozenset({"B-LOG-ARGS", "B-LOG-CONFIG"})  # and every A-LOG-* rule
_HEAD = 4096  # where a scaffold marker is looked for, whatever the file's size
_MAX_SCAFFOLD = 16_000_000  # a scaffold file larger than this is reported, not read
_COPY = ("a copy of bittensor appeared here that the baseline did not have: run from the repository, it is "
         "imported instead of the installed bittensor 11.3, and verify does not check it")


@dataclass(frozen=True)
class VerifyResult:
    target: str
    baseline: str | None
    scan: ScanResult
    introduced: tuple[Finding, ...]  # findings beyond the baseline's
    broken: tuple[Evidence, ...]  # Python files that do not compile
    logging: LoggingSetup | None  # where logging is configured; None when not checked
    logging_required: bool | None  # None without a baseline
    scaffold: tuple[tuple[str, str], ...] = ()  # (path, kind) of every scaffold file checked
    integrity: tuple[IntegrityProblem, ...] = ()  # what the integrity check found, in them and elsewhere
    missing: tuple[str, ...] = ()  # scaffold files the baseline implies that are not there
    deleted_imports: tuple[Evidence, ...] = ()  # imports of modules the migration deleted

    @property
    def logging_missing(self) -> bool:
        return bool(self.logging_required) and (self.logging is None or not self.logging.found)

    @property
    def logging_status(self) -> str:
        if self.logging_required is None:
            return "not checked"
        if not self.logging_required:
            return "not required"
        return "missing" if self.logging_missing else "found"

    @property
    def exit_code(self) -> int:
        adapter = self.scan.adapter
        if self.introduced or self.broken or self.integrity or self.deleted_imports or (adapter and adapter.problems):
            return 2
        nothing = not self.scan.files_scanned
        return 1 if self.scan.findings or self.logging_missing or self.missing or nothing else 0

    @property
    def verdict(self) -> str:
        return ("passed", "work remains", "failed")[self.exit_code]


def verify_repo(path: Path, *, baseline: Path | None = None) -> VerifyResult:
    """Rescan and compile ``path``; with ``baseline``, compare it with the code before."""
    sdk = load_sdk()
    current = scan_repo(path, v10=sdk.v10, v11=sdk.v11)
    repo = own_code(load_repo(path))
    vendored = tuple(Path(directory) for directory in current.skipped)
    files = [rel for rel in repo.py_files() if not any(d in rel.parents for d in vendored)]
    old = None if baseline is None else own_code(load_repo(baseline))
    kept = frozenset(current.adapter.importers if current.adapter is not None else ())
    expected = {} if old is None else _expected(old, sdk, kept)
    scaffold, integrity, missing = _scaffold(repo, files, expected)
    integrity += _patches(repo, files, {path for path, _kind in scaffold})
    if baseline is None or old is None:
        mentions = [rel for rel in files if PACKAGE in (repo.text(rel) or "")]
        return VerifyResult(
            target=str(path),
            baseline=None,
            scan=current,
            introduced=(),
            broken=tuple(_broken(repo, mentions, None)),
            logging=None,
            logging_required=None,
            scaffold=scaffold,
            integrity=integrity,
        )
    before = scan_repo(baseline, v10=sdk.v10, v11=sdk.v11)
    integrity += _new_copies(repo, old, current, before)
    required = _left_bittensor_logging(old, repo, before, current)
    return VerifyResult(
        target=str(path),
        baseline=str(baseline),
        scan=current,
        introduced=_introduced(before.findings, current.findings),
        broken=tuple(_broken(repo, files, old)),
        logging=find_logging_setup(repo) if required else None,
        logging_required=required,
        scaffold=scaffold,
        integrity=integrity,
        missing=missing,
        deleted_imports=deleted_imports(repo, old),
    )


# --------------------------------------------------------------------------
# imports of deleted modules
# --------------------------------------------------------------------------

_IMPORT_ERRORS = frozenset({"ImportError", "ModuleNotFoundError", "Exception", "BaseException"})
_NEVER_LOCAL = frozenset({PACKAGE, "bittensor_wallet", *sys.stdlib_module_names})


def deleted_imports(repo: Repo, baseline: Repo) -> tuple[Evidence, ...]:
    """Imports of modules the baseline had and ``repo`` no longer has.

    Each raises when it runs. Absolute imports match a deleted module by the end
    of its path (``pkg.protocol`` is ``.../pkg/protocol.py``) unless a module with
    that path still exists; relative imports resolve exactly. Imports guarded by
    ``try``/``except ImportError`` (or a broader handler) and imports under
    ``if TYPE_CHECKING:`` are left alone, and so are the standard library and
    bittensor, which never come from the repository once its copy is gone.
    """
    now = _modules(repo)
    deleted = {module: path for module, path in _modules(baseline).items() if module not in now}
    if not deleted:
        return ()
    present = {suffix for module in now for suffix in _suffixes(module)}
    gone: dict[str, list[str]] = {}
    for module in sorted(deleted):
        for suffix in _suffixes(module):
            gone.setdefault(suffix, []).append(module)
    found: list[Evidence] = []
    for rel in repo.py_files():
        text = repo.text(rel)
        if text is None:
            continue
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                tree = ast.parse(text)
        except (SyntaxError, ValueError):
            continue  # a file that does not parse is reported as broken
        for line, candidates in _imports(tree, rel):
            hit = _deleted_hit(candidates, deleted, present, gone)
            if hit is not None:
                written, path = hit
                found.append(evidence(posix(rel), line, f"imports {written}, which the migration deleted ({path})"))
    return tuple(sorted(found, key=lambda item: (item.path, item.line, item.message)))


def _modules(repo: Repo) -> dict[str, str]:
    """Module path (``pkg/protocol``, a package by its directory) -> its file."""
    modules: dict[str, str] = {}
    for rel in repo.py_files():
        module = rel.parent if rel.name == "__init__.py" else rel.with_suffix("")
        if module.as_posix() not in {"", "."}:
            modules[module.as_posix()] = posix(rel)
    return modules


def _imports(tree: ast.AST, rel: Path) -> Iterable[tuple[int, list[tuple[str, str, bool]]]]:
    """Each unguarded import: its line and the modules it loads, longest first.

    A module is (as written, path, exact): ``exact`` paths are relative imports
    resolved from ``rel``; the others match any module whose path ends with them.
    """
    stack: list[tuple[ast.AST, bool]] = [(tree, False)]
    while stack:
        node, guarded = stack.pop()
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            if not guarded:
                yield from _import_candidates(node, rel)
            continue
        if isinstance(node, ast.Try) or type(node).__name__ == "TryStar":
            catches = any(_catches_import(handler.type) for handler in node.handlers)  # type: ignore[attr-defined]
            stack += [(child, guarded or catches) for child in node.body]  # type: ignore[attr-defined]
            for part in (node.handlers, node.orelse, node.finalbody):  # type: ignore[attr-defined]
                stack += [(child, guarded) for child in part]
            continue
        if isinstance(node, ast.If) and _is_type_checking(node.test):
            stack += [(child, guarded) for child in node.orelse]
            continue
        stack += [(child, guarded) for child in ast.iter_child_nodes(node)]


def _import_candidates(node: ast.Import | ast.ImportFrom, rel: Path) -> Iterable[tuple[int, list[tuple[str, str, bool]]]]:
    if isinstance(node, ast.Import):
        for alias in node.names:
            if alias.name.split(".")[0] not in _NEVER_LOCAL:
                yield node.lineno, _dotted_candidates(alias.name.split("."))
        return
    module = node.module.split(".") if node.module else []
    if node.level == 0:
        if not module or module[0] in _NEVER_LOCAL:
            return
        for alias in node.names:
            names = [*module, alias.name] if alias.name != "*" else module
            yield node.lineno, _dotted_candidates(names)
        return
    base = rel.parent
    for _ in range(node.level - 1):
        if base.as_posix() in {"", "."}:
            return  # beyond the repository: not ours to resolve
        base = base.parent
    prefix = "." * node.level
    for alias in node.names:
        names = [*module, alias.name] if alias.name != "*" else module
        candidates = []
        for size in range(len(names), 0, -1):
            path = (base / "/".join(names[:size])).as_posix()
            candidates.append((prefix + ".".join(names[:size]), path, True))
        yield node.lineno, candidates


def _dotted_candidates(names: list[str]) -> list[tuple[str, str, bool]]:
    return [(".".join(names[:size]), "/".join(names[:size]), False) for size in range(len(names), 0, -1)]


def _suffixes(module: str) -> list[str]:
    """``a/b/c`` -> ``a/b/c``, ``b/c``, ``c``: the absolute imports that can reach it."""
    parts = module.split("/")
    return ["/".join(parts[index:]) for index in range(len(parts))]


def _deleted_hit(
    candidates: list[tuple[str, str, bool]],
    deleted: dict[str, str],
    present: set[str],
    gone: dict[str, list[str]],
) -> tuple[str, str] | None:
    for written, path, exact in candidates:
        if exact:
            if path in deleted:
                return written, deleted[path]
            continue
        if path in present:
            return None  # the import still finds this module, so it finds its parents too
        if path in gone:
            return written, deleted[gone[path][0]]
    return None


def _catches_import(handler: ast.expr | None) -> bool:
    if handler is None:
        return True
    if isinstance(handler, ast.Tuple):
        return any(_catches_import(item) for item in handler.elts)
    name = handler.attr if isinstance(handler, ast.Attribute) else getattr(handler, "id", None)
    return name in _IMPORT_ERRORS


def _is_type_checking(test: ast.expr) -> bool:
    name = test.attr if isinstance(test, ast.Attribute) else getattr(test, "id", None)
    return name == "TYPE_CHECKING"


def _expected(baseline: Repo, sdk: Sdk, kept: frozenset[str]) -> dict[str, tuple[str, tuple[str, ...]]]:
    """{path: (kind, routes)} of every scaffold file ``apply --scaffold`` would generate for the baseline.

    A protocol in one of the files ``kept`` is still served as it was, by the adapter."""
    groups, _tasks = select_synapses(find_protocol(baseline, sdk))
    there = {posix(rel) for rel in baseline.files}
    expected: dict[str, tuple[str, tuple[str, ...]]] = {}
    for protocol_path, synapses in sorted(groups.items()):
        if protocol_path in kept:
            continue
        routes = tuple(route for _synapse, route in route_names(synapses))
        for kind, path in output_paths(protocol_path).items():
            if path not in there:  # a file the baseline had was never generated
                expected[path] = (kind, routes if kind == "server" else ())
    return expected


def _scaffold(
    repo: Repo, files: list[Path], expected: dict[str, tuple[str, tuple[str, ...]]]
) -> tuple[tuple[tuple[str, str], ...], tuple[IntegrityProblem, ...], tuple[str, ...]]:
    """Each scaffold file (marked, named like a server or client, or expected) and its problems, in path
    order, and the expected files that are missing."""
    checked: list[tuple[str, str]] = []
    problems: list[IntegrityProblem] = []
    present = {posix(rel) for rel in files}
    for rel in sorted(files, key=posix):
        path = posix(rel)
        head = _read_bytes(repo.abs(rel), limit=_HEAD, whole=False)
        forced = expected.get(path, (None, ()))[0]
        kind = forced or (scaffold_kind(head.decode("utf-8", errors="replace")) if head else None) or named_kind(path)
        if kind is None:
            continue
        checked.append((path, kind))
        data = _read_bytes(repo.abs(rel), limit=_MAX_SCAFFOLD)
        if data is None:
            problems.append(IntegrityProblem(path, 0, f"cannot be read, or is over {_MAX_SCAFFOLD} bytes, so it "
                                                      "cannot be checked"))
            continue
        problems += check_scaffold(path, data, kind=forced)
        if forced == "server":
            routes = server_routes(data) or set()
            problems += [IntegrityProblem(path, 1, f"has no route /{route}: the baseline serves that Synapse, so "
                                                   "its generated route must stay")
                         for route in expected[path][1] if route not in routes]
    missing = tuple(sorted(path for path in expected if path not in present))
    return tuple(checked), tuple(problems), missing


def _patches(repo: Repo, files: list[Path], scaffold: set[str]) -> tuple[IntegrityProblem, ...]:
    """Assignments to bittensor.http_auth in non-test Python files outside the scaffold."""
    problems = []
    for rel in sorted(files, key=posix):
        path = posix(rel)
        if path in scaffold or _in_tests(path):
            continue
        text = repo.text(rel)
        if text and "http_auth" in text:
            problems += [IntegrityProblem(path, line, message) for line, message in patches_http_auth(text)]
    return tuple(problems)


def _new_copies(repo: Repo, baseline: Repo, current: ScanResult, before: ScanResult) -> tuple[IntegrityProblem, ...]:
    """A bittensor package or bittensor.py module the baseline did not have."""
    had = {posix(rel) for rel in baseline.files}
    problems = [IntegrityProblem(f"{directory}/__init__.py", 1, _COPY)
                for directory in current.skipped if directory not in before.skipped]
    problems += [IntegrityProblem(posix(rel), 1, _COPY) for rel in repo.files
                 if rel.name == f"{PACKAGE}.py" and posix(rel) not in had]
    return tuple(sorted(problems, key=lambda p: p.path))


def _introduced(before: Iterable[Finding], after: Iterable[Finding]) -> tuple[Finding, ...]:
    """The findings of ``after`` that ``before`` does not have: neither with the same path, rule and
    message, nor on the same code, as another import can change what a finding says of it."""
    left, extra = list(before), list(after)
    for alike in (attrgetter("path", "rule", "message"), attrgetter("path", "code")):
        left, extra = _beyond(left, extra, alike), _beyond(extra, left, alike)
    return tuple(extra)


def _beyond(findings: list[Finding], others: list[Finding], alike: Callable[[Finding], object]) -> list[Finding]:
    """The findings without a counterpart of their own in ``others``; of several alike, the later ones."""
    count, rest = Counter(map(alike, others)), []
    for finding in findings:
        if count[alike(finding)]:
            count[alike(finding)] -= 1
        else:
            rest.append(finding)
    return rest


def _broken(repo: Repo, files: list[Path], baseline: Repo | None) -> Iterable[Evidence]:
    """Files that do not compile. With a baseline only those it changed or added, and of
    the changed ones only those that compiled before."""
    before = set(baseline.py_files()) if baseline is not None else set()
    for rel in files:
        data = _read_bytes(repo.abs(rel))
        if data is None:
            continue  # over the size limit or unreadable: the scan lists it as not analysed
        old = _read_bytes(baseline.abs(rel)) if baseline is not None and rel in before else None
        if old is not None and old == data:
            continue
        problem = _compile_problem(posix(rel), data)
        if problem is not None and (old is None or _compile_problem(posix(rel), old) is None):
            yield problem


def _compile_problem(rel: str, data: bytes) -> Evidence | None:
    """Why ``data`` does not compile, or None. Compiled, never run; bytes, so a BOM or a
    coding declaration is honoured as Python honours it."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # invalid escapes and the like are not ours to report
            compile(data, rel, "exec", dont_inherit=True)
    except SyntaxError as exc:
        return evidence(rel, exc.lineno or 0, f"does not compile with Python {_PYTHON}: {safe_snippet(str(exc.msg))}")
    except (ValueError, RecursionError, MemoryError) as exc:
        return evidence(rel, 0, f"does not compile with Python {_PYTHON}: {type(exc).__name__}")
    return None


def _read_bytes(path: Path, *, limit: int = MAX_BYTES, whole: bool = True) -> bytes | None:
    """The file's bytes; None if it is not a regular file, cannot be read, or (``whole``) is over ``limit``.
    With ``whole=False``, the first ``limit`` bytes."""
    try:
        if not path.is_file() or path.is_symlink() or (whole and path.stat().st_size > limit):
            return None
        with path.open("rb") as handle:
            return handle.read() if whole else handle.read(limit)
    except OSError:
        return None


def _left_bittensor_logging(old: Repo, new: Repo, before: ScanResult, current: ScanResult) -> bool:
    """Whether a file that logged through bittensor's logging now logs without it, or partly without it."""
    kept = current.adapter.loggers if current.adapter is not None else ()
    logged = {finding.path for finding in before.findings if _logs_through_bittensor(finding)}
    still = {finding.path for finding in current.findings if _logs_through_bittensor(finding)}
    logged -= {path for path in still if not _imports_logging(new, path)}  # not migrated yet
    return any(
        path not in kept or (_imports_logging(new, path) and not _imports_logging(old, path)) for path in logged
    )


def _logs_through_bittensor(finding: Finding) -> bool:
    return finding.rule.startswith("A-LOG-") or finding.rule in _LOG_RULES


def _imports_logging(repo: Repo, path: str) -> bool:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            return "logging" in needed_imports(ast.parse(repo.text(Path(path)) or ""))
    except (SyntaxError, ValueError):
        return False
