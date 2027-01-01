"""Find Bittensor-10-only usage in a repository, tiered against the rule catalogue.

Target files are parsed with ``ast``; nothing in them is imported or run. Any
Python file can be listed as unparseable, but only files that import bittensor
(or the bittensor_wallet package it replaces) are analysed. Inside them the
scanner resolves bittensor aliases, tracks Subtensor and Metagraph objects, and
checks each reference against the pinned 11.3.16 index.

A file can take bittensor 10's names from the adapter instead (``adapted``). Then what the
adapter carries is no finding, and the rest is reported as it would be without it.
"""

from __future__ import annotations

import ast
import re
import warnings
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field, replace
from functools import cached_property
from pathlib import Path
from types import ModuleType

from ..files import Repo, load_repo, posix
from ..model import Evidence, evidence
from ..secrets import safe_snippet
from . import adapter
from .adapted import ADAPTER, UNKNOWN, AdapterUse, Copies, Load
from .adapted import in_tests as _in_tests
from .deps import (
    V10,
    V11,
    DependencyPin,
    GitPackage,
    LockedVersion,
    Services,
    admits,
    find_git_packages,
    find_installs,
    find_locks,
    find_pins,
    generation,
)
from .images import names, uncopied
from .notes import (
    REPLACED,
    REPLACED_MESSAGE,
    RUN_TIME,
    RUN_TIME_CHANGE_MESSAGE,
    RUN_TIME_MESSAGE,
    SDK_ASKED,
    SDK_ASKED_MESSAGE,
    STAND_IN,
    STAND_IN_MESSAGE,
    SUPERSEDED,
    SUPERSEDED_MESSAGE,
    UNREAD,
    UNREAD_MESSAGE,
    VERSION_KEY,
    VERSION_KEY_MESSAGE,
    SELLS_ALL,
    SELLS_ALL_MESSAGE,
    ZERO_OWNER,
    ZERO_OWNER_MESSAGE,
    EARLIER_11,
    EARLIER_11_MESSAGE,
    OWN_NAME,
    OWN_NAME_MESSAGE,
    Note,
    catches_import,
    needed_imports,
    old_companions,
    ordered as ordered_notes,
    stands_in,
    type_checking,
    undeclared_packages,
)
from .programs import Programs
from .rules import (
    CHANGED_MEMBERS,
    LOG_LEVEL_MERGE,
    LOG_METHODS,
    LOG_STD_KWARGS,
    METAGRAPH_ATTRS,
    METAGRAPH_CTORS,
    METAGRAPH_REFS,
    MOVED_SYMBOLS,
    NAME_ADVICE,
    MethodMap,
    NEURON_TARGETS,
    REMOVED_RULES,
    RULES,
    SUBTENSOR_CTORS,
    SUBTENSOR_METHODS,
    SUPERSEDED_PACKAGES,
    WALLET_PACKAGE,
    WALLET_SYMBOLS,
    ZERO_ACCOUNT,
    module_advice,
    wallet_entry,
)
from .sdkindex import Param, SdkIndex, Symbol, class_of, unpacked

PACKAGE = "bittensor"
WALLET_DIST = "bittensor-wallet"

_LINE_BREAK = re.compile(r"\r\n|\r|\n")  # the line breaks Python's tokenizer counts
_OLD_PACKAGES = frozenset({"core", "utils"})
_ASYNC_CTORS = frozenset(path for path in SUBTENSOR_CTORS if "async" in path.lower())
_OBJECT_NAMES = frozenset({"subtensor", "metagraph"})
_AWAITERS = frozenset({"create_task", "ensure_future", "gather", "run", "shield", "wait_for"})
# members of bittensor 10's client that 11's has not, whose names other objects are likely to have too;
# any other with two underscores or more tells the client by itself
_COMMON_MEMBERS = frozenset({"get_block_hash", "get_block_info", "get_transfer_fee"})
_TELLING_MEMBERS = frozenset(
    {"burned_register", "commit_reveal_enabled", "commit_weights", "get_commitment", "get_delegates", "get_stake",
     "max_weight_limit", "metagraph", "neurons_lite", "query_module", "query_runtime_api", "query_subtensor",
     "reveal_weights", "serve_axon", "set_weights", "subnet_exists", "weights_rate_limit"}
)
# what the namespaces of 11.3's client share with those of SubtensorApi, bittensor 10's grouped client
GROUPED = frozenset(
    {"chain.is_fast_blocks", "chain.tx_rate_limit", "neurons.neurons", "subnets.commit_reveal_enabled",
     "subnets.subnet"}
)
# SubtensorApi itself: where bittensor 10 has it, and its groups, which hold methods of the client
_API_CTORS = frozenset(f"{PACKAGE}{module}.SubtensorApi" for module in ("", ".extras", ".extras.subtensor_api"))
_API_GROUPS = frozenset(
    {"chain", "commitments", "crowdloans", "delegates", "extrinsics", "metagraphs", "mev_shield", "neurons",
     "proxies", "queries", "staking", "subnets", "wallets"}
)
# bittensor's argparse integration on classes that still exist in 11.3
_CONFIG_MEMBERS = frozenset({"add_args", "add_defaults", "check_config", "config", "help"})
# a `subtensor` or `metagraph` reached through one of these is a settings namespace
_CONFIG_NAMES = frozenset(
    {"args", "cfg", "conf", "config", "defaults", "hparams", "namespace", "options", "opts",
     "params", "parser", "settings"}
)
_DYNAMIC_ATTRS = frozenset({"getattr", "hasattr", "setattr", "delattr"})
_DYNAMIC_IMPORTS = frozenset({"import_module", "__import__"})
_REPLACERS = frozenset({"patch", "setattr", "delattr"})  # patch("bittensor.X"), monkeypatch.setattr("bittensor.X", y)
_SIGNATURE_KINDS = frozenset({"class", "function"})
_MEMBER_CALL_KINDS = frozenset({"class", "function", "method"})
# calls that take a version_key, with its position among the arguments (-1: keyword only)
_VERSION_KEY_POSITION = {
    "bittensor.intents.weights.SetWeights": 4,
    "bittensor.intents.weights.CommitWeights": 4,
    "bittensor._subtensor.set_weights": -1,
}
_SELL_ALL = frozenset({"bittensor.intents.staking.UnstakeAll", "bittensor.intents.staking.UnstakeAllAlpha"})
# a test that asks one of these first tells a property from a method by itself
_TYPE_TESTS = frozenset({"callable", "hasattr", "isinstance", "iscoroutine", "isawaitable", "iscoroutinefunction"})
# what Python gives every module, class or dataclass itself: no SDK can lack it
_PYTHONS_OWN = frozenset(
    (*dir(type), *dir(ModuleType("m")), "__dict__", "__file__", "__path__", "__dataclass_fields__", "__match_args__")
)
_LOG_IMPORT = "import logging; logger = logging.getLogger(__name__)"
# From the release the index and the generated code were checked with up to the next minor release.
DEP_SPEC = ">=11.3.16,<11.4"
DEP_TARGET = f"bittensor{DEP_SPEC}"


@dataclass(frozen=True)
class Finding:
    """One place in the target to change for bittensor 11.3.

    ``line``/``end_line`` are 1-based and ``col``/``end_col`` are the UTF-8 byte
    offsets ``ast`` reports. The span is the whole call when the reference is
    called, the imported name for an import, the requirement line for a
    dependency pin, and the reference itself otherwise. ``code`` is the redacted
    source line where the span starts. ``v11_ref`` is the dotted 11.3 name the
    change points at (it resolves in the 11.3 index), when there is one.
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
    # code that runs under 11.3 and may do something else than under 10.x; never a finding
    notes: tuple[Note, ...] = ()
    adapter: AdapterUse | None = None  # None when the repository neither has nor imports it
    for_11: bool = False  # what the findings are in is code that was moved to bittensor 11 before

    def count(self, tier: str) -> int:
        return sum(1 for finding in self.findings if finding.tier == tier)

    def files_with_findings(self) -> int:
        return len({finding.path for finding in self.findings})

    @property
    def exit_code(self) -> int:
        return 1 if self.findings or (self.adapter is not None and self.adapter.problems) else 0

    @property
    def wants_adapter(self) -> bool:
        """Whether something breaks here that the adapter may settle: it is for code written for bittensor 10."""
        breaks = any(finding.tier != "U" and "-DEP-" not in finding.rule for finding in self.findings)
        return breaks and self.adapter is None and not self.for_11


@dataclass(frozen=True)
class SourceScan:
    """One file's findings, why it could not be analysed, whether it imports bittensor,
    its references into native code that cannot be checked, its notes, the packages it
    needs (with the line), how it uses the adapter: the names it takes from it (with
    the line; None when it does not import it) and why that fails, and the names it uses
    that bittensor 11 has and 10 had not (with the line)."""

    findings: tuple[Finding, ...]
    problem: Evidence | None
    imports_sdk: bool
    unchecked: tuple[Evidence, ...] = ()
    notes: tuple[Note, ...] = ()
    packages: dict[str, int] = field(default_factory=dict)
    adapter: dict[str, int] | None = None
    problems: tuple[Evidence, ...] = ()
    newer: dict[str, int] = field(default_factory=dict)
    needs: dict[str, int] = field(default_factory=dict)  # those of them that the adapter needs


def load_sdk(v10: SdkIndex | None = None, v11: SdkIndex | None = None) -> Sdk:
    return Sdk(v10 or SdkIndex.load(V10), v11 or SdkIndex.load(V11))


def scan_source(sdk: Sdk, rel: str, text: str, copies: Copies = UNKNOWN) -> SourceScan:
    """Scan one file's text; findings are deduplicated by position and sorted.

    ``copies`` says where the repository has the adapter, to tell which imports find it.
    """
    raw = _scan_file(sdk, rel, text, copies)
    unique: dict[tuple[str, int, int], Finding] = {}
    for finding in raw.findings:
        unique.setdefault((finding.rule, finding.line, finding.col), finding)
    return replace(
        raw,
        findings=tuple(sorted(unique.values(), key=lambda f: (f.line, f.col, f.rule))),
        unchecked=tuple(sorted(set(raw.unchecked), key=lambda item: (item.line, item.message))),
        notes=ordered_notes(raw.notes),
    )


def scan_repo(
    path: Path, *, v10: SdkIndex | None = None, v11: SdkIndex | None = None
) -> ScanResult:
    return scan_loaded(load_sdk(v10, v11), load_repo(path), str(path))


def scan_loaded(
    sdk: Sdk, loaded: Repo, target: str, known: dict[str, SourceScan] | None = None, *, installed: bool = False,
) -> ScanResult:
    """Scan a repository as ``loaded`` holds it, which may differ from what is on disk.

    ``installed``: the adapter will be there as a package, though no requirement says so yet.

    ``known`` has the scans of files that need no other look, by path; those made here are added.
    """
    known = {} if known is None else known
    vendored = _vendored_copies(loaded)
    everything = Repo(
        loaded.root,
        tuple(rel for rel in loaded.files if not any(d in rel.parents for d in vendored)),
        loaded._cache,
    )
    copies = Copies.of(everything, installed=installed)
    repo = replace(everything, files=tuple(rel for rel in everything.files if posix(rel) not in copies.files))
    findings: list[Finding] = []
    unparseable: list[Evidence] = []
    unchecked: list[Evidence] = []
    notes: list[Note] = []
    packages: list[tuple[str, dict[str, int]]] = []
    taken: dict[str, dict[str, int]] = {}  # what each file takes from the adapter
    problems = copies.problems(repo)
    scanned = 0
    imports_sdk = False
    for rel in repo.py_files():
        text = repo.text(rel)
        if text is None:
            unparseable.append(evidence(posix(rel), 0, "not read: over 1 MB, binary or unreadable"))
            continue
        scanned += 1
        if posix(rel) not in known:
            known[posix(rel)] = scan_source(sdk, posix(rel), text, copies)
        scanned_file = known[posix(rel)]
        findings.extend(scanned_file.findings)
        problems.extend(scanned_file.problems)
        if scanned_file.adapter is not None:
            taken[posix(rel)] = scanned_file.adapter
        unchecked.extend(scanned_file.unchecked)
        notes.extend(scanned_file.notes)
        if not _in_tests(posix(rel)):
            packages.append((posix(rel), scanned_file.packages))
        imports_sdk = imports_sdk or scanned_file.imports_sdk
        if scanned_file.problem is not None:
            unparseable.append(scanned_file.problem)
    pins = find_pins(repo)
    uses_sdk = imports_sdk or bool(pins)
    services = Services(repo)
    alone = wallet_services(repo, services, pins)
    both = _wallet_beside_11(repo, services, pins)
    findings = [  # bittensor-wallet without bittensor: nothing moves to 11
        finding for finding in findings
        if finding.rule != "B-WALLET"
        or (uses_sdk and (known[finding.path].imports_sdk or not alone.intersection(services.of(finding.path)))
            and not both.intersection(services.of(finding.path)))
    ]
    findings.extend(_dependency_findings(repo, pins, code_findings=bool(findings)))
    if uses_sdk:
        superseded = _superseded_findings(repo, alone, both)
        git = [one for one in find_git_packages(repo) if not _in_tests(one.path)]
        seen: dict[str, GitPackage] = {}
        for one in git:
            seen.setdefault(one.name.lower(), one)
        notes.extend(Note(UNREAD, one.path, one.line, UNREAD_MESSAGE.format(name=one.name)) for one in seen.values())
        if git:  # one of them may need the package, so no advice to delete it
            readers = " or ".join([one.name for one in seen.values()][:3]) + (" or another" if len(seen) > 3 else "")
            notes.extend(
                Note(SUPERSEDED, one.path, one.line, SUPERSEDED_MESSAGE.format(
                    package=re.search(r"(?i)bittensor[-_.](?:wallet|cli)|$", one.code)[0], names=readers)) for one in superseded
            )
        else:
            findings.extend(superseded)
        findings.extend(_lock_findings(repo, vendored))
        findings.extend(_install_findings(repo))
    if copies.files:
        findings.extend(_image_findings(everything, taken, copies))
        notes.extend(old_companions(repo, {name for path in taken for name in known[path].needs}))
    unparseable += _notebooks(repo)
    if pins:  # otherwise what the project declares, and where, is unknown
        notes.extend(undeclared_packages(repo, packages))
    elif taken and services:  # the adapter needs its own packages, whoever installs bittensor
        notes.extend(undeclared_packages(repo, [(path, known[path].needs) for path in taken if not _in_tests(path)]))
    unique: dict[tuple[str, str, int, int], Finding] = {}
    for finding in findings:
        unique.setdefault((finding.rule, finding.path, finding.line, finding.col), finding)
    ordered = sorted(unique.values(), key=lambda f: (f.path, f.line, f.col, f.rule))
    if ordered and all(_on_11(repo, finding, pins) for finding in ordered):
        message = EARLIER_11_MESSAGE.format(target=V11)
        notes.extend(Note(EARLIER_11, finding.path, finding.line, message) for finding in ordered)
        ordered = []
    notes.extend(
        Note(OWN_NAME, one.path, one.line, OWN_NAME_MESSAGE.format(name=name))
        for name, one in copies.own.given.items() if _given(sdk, copies.own.given, name.split("."))
    )
    in_code = {finding.path for finding in ordered if "-DEP-" not in finding.rule}
    return ScanResult(
        target=target,
        sdk_from=sdk.v10.version,
        sdk_to=sdk.v11.version,
        files_scanned=scanned,
        findings=tuple(ordered),
        unparseable=tuple(unparseable),
        skipped=tuple(posix(directory) for directory in vendored),
        dependencies=pins,
        unchecked=tuple(unchecked),
        notes=ordered_notes(notes),
        adapter=_adapter_use(copies, taken, problems),
        for_11=bool(in_code) and Programs(known, services, pins).all_for_11(in_code),
    )


# --------------------------------------------------------------------------
# repository level
# --------------------------------------------------------------------------


def _adapter_use(copies: Copies, taken: dict[str, dict[str, int]], problems: list[Evidence]) -> AdapterUse | None:
    if not (copies.files or taken or problems):
        return None
    return AdapterUse(
        files=copies.files,
        importers=tuple(sorted(taken)),
        loggers=tuple(sorted(path for path, names in taken.items() if "logging" in names)),
        problems=tuple(sorted(problems, key=lambda item: (item.path, item.line, item.message))),
    )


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


def _install_findings(repo: Repo) -> list[Finding]:
    rule = "B-DEP-INSTALL"
    return [
        _requirement_finding(repo, pin, rule, f"This installs bittensor{pin.spec}, which excludes {V11}, whatever the "
                             "dependency files say.", RULES[rule].suggestion)
        for pin in find_installs(repo)
        if pin.admits_v11 is False
    ]


def _image_findings(repo: Repo, importers: Iterable[str], copies: Copies) -> list[Finding]:
    rule = RULES["B-DEP-IMAGE"]
    return [
        Finding(
            rule=rule.id, tier=rule.tier, path=one.path, line=one.line, col=0, end_line=one.line, end_col=0,
            code=safe_snippet(one.code),
            message=f"This image gets {one.importer} and not {names(one.missing)}, so the import of the adapter fails in it.",
            suggestion=rule.suggestion, confidence="certain", in_tests=_in_tests(one.path),
        )
        for one in uncopied(repo, [path for path in importers if not _in_tests(path)], copies.files)
    ]


def _mentions(repo: Repo, rel: Path) -> bool:
    text = repo.text(rel)
    return PACKAGE.encode() in (repo.large(rel) or b"") if text is None else PACKAGE in text


def _notebooks(repo: Repo) -> list[Evidence]:
    """The notebooks that mention bittensor: their code is not read."""
    return [
        evidence(posix(rel), 0, "a notebook that mentions bittensor: its code is not read")
        for rel in repo.files
        if rel.suffix == ".ipynb" and _mentions(repo, rel)
    ]


def wallet_services(repo: Repo, services: Services, pins: tuple[DependencyPin, ...]) -> frozenset[str]:
    """The dependency files of programs that install a package of bittensor's, but not bittensor."""
    with_sdk = {pin.path for pin in pins}
    return frozenset(
        path
        for package in SUPERSEDED_PACKAGES
        for pin in find_pins(repo, name=package)
        for path in (pin.path, *services.of(pin.path))
        if not with_sdk.intersection(services.of(pin.path))
    )


def _wallet_beside_11(repo: Repo, services: Services, pins: tuple[DependencyPin, ...]) -> frozenset[str]:
    """The dependency files that ask for bittensor 11 and, on purpose, for bittensor-wallet beside it."""
    asked = {}
    for pin in pins:
        for path in (pin.path, *services.of(pin.path)):
            asked.setdefault(path, set()).add(generation(pin.spec))
    return frozenset(
        path
        for pin in find_pins(repo, name=WALLET_DIST)
        for path in (pin.path, *services.of(pin.path))
        if asked.get(path) == {11}
    )


def _on_11(repo: Repo, finding: Finding, pins: tuple[DependencyPin, ...]) -> bool:
    """Whether the finding is only that a file names a release of 11 that is not the target."""
    if finding.rule == "B-DEP-LOCK":
        versions = [lock.version for lock in find_locks(repo) if lock.path == finding.path]
    elif finding.rule == "A-DEP-PIN":
        versions = [pin.spec for pin in pins if (pin.path, pin.line) == (finding.path, finding.line)]
    else:
        return False
    return bool(versions) and all(generation(version) == 11 for version in versions)


def _canonical(sdk: Sdk, parts: list[str]) -> str:
    """bittensor.Wallet.x and bittensor.wallet.Wallet.x are one name."""
    owner = sdk.r11(".".join(parts[:-1])) if len(parts) > 1 else None
    return f"{_identity(owner)}.{parts[-1]}" if owner is not None else ".".join(parts)


def _given(sdk: Sdk, given: Iterable[str], parts: list[str]) -> bool:
    """Whether the program puts the name that a path starts with into the package, onto something that is there."""
    known = {_canonical(sdk, one.split(".")) for one in given}
    for size in range(2, len(parts) + 1) if known else ():
        if _canonical(sdk, parts[:size]) in known:
            return True
        if sdk.r11(".".join(parts[:size])) is None:
            return False
    return False


def _superseded_findings(repo: Repo, alone: frozenset[str], both: frozenset[str]) -> list[Finding]:
    """Requirements on packages that bittensor 11 supersedes (bittensor-wallet, bittensor-cli)."""
    rule = "B-DEP-SUPERSEDED"
    return [
        _requirement_finding(repo, pin, rule, f"{pin.raw} is superseded: {why}", RULES[rule].suggestion)
        for package, why in SUPERSEDED_PACKAGES.items()
        for pin in find_pins(repo, name=package)
        if pin.path not in alone and not (package == WALLET_DIST and pin.path in both)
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


def _scan_file(sdk: Sdk, rel: str, text: str, copies: Copies) -> SourceScan:
    """The scan as the walk finds it: not sorted, and a place may be reported twice."""
    if text.startswith("\ufeff"):
        text = text[1:]
    try:
        with warnings.catch_warnings():
            # invalid escapes and the like in the target are not ours to report
            warnings.simplefilter("ignore")
            tree = ast.parse(text, filename=rel)
    except SyntaxError as exc:
        problem = evidence(rel, exc.lineno or 0, f"cannot parse: {safe_snippet(str(exc.msg))}")
        return SourceScan((), problem, False)
    except (ValueError, RecursionError, MemoryError) as exc:
        return SourceScan((), evidence(rel, 0, f"cannot parse: {type(exc).__name__}"), False)
    scan = _FileScan(sdk, rel, text, tree, copies)
    try:
        findings = tuple(scan.run())
    except RecursionError:
        return SourceScan((), evidence(rel, 0, "too deeply nested to analyse"), scan.imports_bittensor)
    return SourceScan(
        findings, None, scan.imports_bittensor, tuple(scan.unchecked), tuple(scan.notes),
        {**scan.adapter_packages(), **needed_imports(tree)},
        scan.taken if scan.loads else None, tuple(scan.problems), scan.newer,
        scan.adapter_packages(),
    )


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
        self._moved_ids, self._advised_ids = (
            {_identity(symbol): key for key in reversed(table) if (symbol := v10.resolve(key)) is not None}
            for table in (MOVED_SYMBOLS, NAME_ADVICE)
        )
        self._cache: dict[tuple[int, str], Symbol | None] = {}

    def r10(self, dotted: str) -> Symbol | None:
        return self._resolve(10, dotted)

    def r11(self, dotted: str) -> Symbol | None:
        return self._resolve(11, dotted)

    def external_constant(self, dotted: str) -> bool:
        """An ALL_CAPS name the 11.3 package takes from another one (bittensor.CRYPTO_SR25519):
        it exists, and a constant read whole has nothing else to check."""
        parent, _, name = dotted.rpartition(".")
        owner = self.r11(parent) if parent else None
        return name.isupper() and owner is not None and owner.kind != "external"

    @cached_property
    def namespaced(self) -> frozenset[str]:
        """``subnets.metagraph`` and so on: what the namespaces of 11.3's client have, and 10's clients had not.

        A dictionary has ``get`` as well, so that says nothing.
        """
        client = self.v11.members(class_of(self.r11(f"{PACKAGE}.Client")) or "")
        found = {
            f"{space}.{name}"
            for space, symbol in client.items() if _is_container(symbol) and _public(space)
            for name in self.v11.members(class_of(symbol) or "") if name != "get" and _public(name)
        }
        return frozenset(found) - GROUPED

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
        for size in range(len(parts), 1, -1):
            prefix = ".".join(parts[:size])
            if size == 2 and self.r11(prefix) is not None:
                return None  # bittensor.Balance: 11.3 has it under the same name
            if prefix in MOVED_SYMBOLS:
                return prefix, size
            symbol = self.r10(prefix)
            if symbol is not None and _identity(symbol) in self._moved_ids:
                return self._moved_ids[_identity(symbol)], size
        return None

    def advice(self, parts: list[str]) -> tuple[str | None, str] | None:
        """For a path 11.3 lacks: what does the job of the name it starts with, or what is known of its module."""
        for size in range(len(parts), 1, -1):
            prefix = ".".join(parts[:size])
            symbol = self.r10(prefix)
            if symbol is None:
                continue
            if _identity(symbol) in self._advised_ids:
                return NAME_ADVICE[self._advised_ids[_identity(symbol)]]
            known = module_advice(prefix) or module_advice(symbol.qualname)
            if known is not None:
                return None, known
        return None

    def failure_point(self, parts: list[str], version: int = 11) -> tuple[Symbol, str, str] | None:
        """For a path 11.3 (or 10.5.0) lacks: the deepest symbol it has, its path, the missing part.

        ``None`` where the index cannot tell: a module's private name, what hangs below a value,
        and what Python itself or a base class from another package may give.
        """
        index = self.v11 if version == 11 else self.v10
        for size in range(2, len(parts) + 1):
            if self._resolve(version, ".".join(parts[:size])) is None:
                path, missing = ".".join(parts[: size - 1]), parts[size - 1]
                parent = self._resolve(version, path)
                if (
                    parent is None
                    or not _is_container(parent)
                    or index.inherits_unknown(class_of(parent) or "")
                    or (parent.kind == "module" and not _public(missing))
                    or missing in _PYTHONS_OWN
                ):
                    return None
                return parent, path, missing
        return None

    def missing(self, name: str, parts: list[str]) -> str:
        """The message for the name where the path ``parts`` ends in 11.3; 10.5.0 may lack the path as well."""
        point = self.failure_point(parts, 10)
        if point is None:
            return f"{name} is not in bittensor {V11}."
        before = f"{point[1]}.{point[2]}"
        if f"{name}.".startswith(f"{before}."):
            return f"{name} is not in bittensor {V11}, and not in {V10} either."
        return f"{name} is not in bittensor {V11}, and {V10} has no {before}."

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
    kind: str  # "subtensor", "metagraph" or "api", the adapter's SubtensorApi
    confidence: str  # "certain" or "name"
    is_async: bool = False
    adapted: bool = False  # the adapter's, which works as in bittensor 10


@dataclass
class _Maker:
    """A function of the file, and what its ``return`` statements give."""

    func: ast.FunctionDef | ast.AsyncFunctionDef
    scope: _Scope
    returns: list[ast.Return] = field(default_factory=list)
    generator: bool = False


@dataclass
class _Class:
    attrs: dict[str, _Obj] = field(default_factory=dict)
    makers: dict[str, _Maker | None] = field(default_factory=dict)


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


# `Optional[X]` is an X; `list[X]` is not.
_SAME_OBJECT = frozenset({"Optional", "Union", "Annotated", "Final", "ClassVar"})


class _FileScan:
    def __init__(self, sdk: Sdk, rel: str, text: str, tree: ast.Module, copies: Copies) -> None:
        self.sdk = sdk
        self.rel = rel
        self.copies = copies
        self.loads: dict[ast.alias, Load] = {}  # the imports of the adapter
        self.loaded_as: dict[str, list[str]] = {}  # `import pkg.bittensor_v10`: pkg -> [bittensor_v10]
        self.taken: dict[str, int] = {}  # what the file takes from it -> the first line
        self.newer: dict[str, int] = {}  # what it uses that only bittensor 11 has -> the first line
        self.problems: list[Evidence] = []
        self.tree = tree
        self.lines = _LINE_BREAK.split(text)
        self.in_tests = _in_tests(rel)
        self.findings: list[Finding] = []
        self.unchecked: list[Evidence] = []
        self.notes: list[Note] = []
        self.knows_zero_account = ZERO_ACCOUNT in text
        self.parents: dict[ast.AST, ast.AST] = {}
        self.scopes: dict[ast.AST, _Scope] = {}
        self.classes: dict[ast.AST, _Class] = {}
        # name -> {line: bittensor or bittensor_v10 path, or None for another import}
        self.bindings: dict[str, dict[int, str | None]] = {}
        # the same for bittensor_wallet paths; kept apart so they never pass for bittensor
        self.wallet_bindings: dict[str, dict[int, str | None]] = {}
        self.assignments: list[tuple[ast.AST, _Scope]] = []
        self.params: list[tuple[ast.arg, _Scope]] = []
        self.local_names: dict[ast.AST, frozenset[str]] = {}
        self.quoted: dict[ast.AST, ast.expr | None] = {}  # annotations in quotes, read
        self.makers: dict[str, _Maker | None] = {}  # the functions of the file; None: defined twice
        self.asked: set[ast.AST] = set()  # functions whose result is being worked out
        self.module = _Scope(None)
        self.imports_bittensor = False
        self.imports_wallet = False
        # a file that does not import bittensor may be handed its client by one that does
        self.handed = False

    def run(self) -> list[Finding]:
        self._index()
        self.handed = self.copies.own.uses_sdk and not self.imports_bittensor and not self.in_tests
        if self.imports_bittensor or self.handed:
            self._collect_aliases()
            for _ in range(2):  # a second round sees attributes assigned later in the file
                self._collect_objects()
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Call):
                self._check_dynamic(node)
            if self.imports_wallet:
                self._check_wallet(node)
            if self.handed and isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load):
                self._check_member(node)
            if not self.imports_bittensor:
                continue
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                self._check_import(node)
            elif isinstance(node, (ast.Name, ast.Attribute)):
                if self._is_chain_top(node):
                    self._check_chain(node)
                if isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load):
                    self._check_member(node)
        self._check_network_file()
        self._check_stand_in()
        return self.findings

    # -- indexing -----------------------------------------------------------

    def _index(self) -> None:
        stack: list[tuple[ast.AST, _Scope, _Maker | None]] = [(self.tree, self.module, None)]
        while stack:
            node, scope, maker = stack.pop()
            for child in ast.iter_child_nodes(node):
                self.parents[child] = node
                self.scopes[child] = scope
                inner, within = scope, maker
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                    inner = self._function_scope(child, node, scope)
                    within = self._maker(child, node, inner)
                elif isinstance(child, (ast.Return, ast.Yield, ast.YieldFrom)) and maker is not None:
                    if isinstance(child, ast.Return):
                        maker.returns.append(child)
                    else:
                        maker.generator = True
                elif isinstance(child, ast.ClassDef):
                    self.classes[child] = _Class()
                elif isinstance(child, (ast.Import, ast.ImportFrom)):
                    self._record_import(child)
                elif isinstance(
                    child, (ast.Assign, ast.AnnAssign, ast.NamedExpr, ast.With, ast.AsyncWith)
                ):
                    self.assignments.append((child, scope))
                stack.append((child, inner, within))
        self.assignments.sort(key=lambda item: (item[0].lineno, item[0].col_offset))

    def _maker(self, func: ast.AST, parent: ast.AST, scope: _Scope) -> _Maker | None:
        """Note a function of the file or of a class, so that what it returns can be asked for."""
        if isinstance(func, ast.Lambda):
            return None
        makers = self.classes[parent].makers if isinstance(parent, ast.ClassDef) else self.makers
        maker = _Maker(func, scope)  # type: ignore[arg-type]
        if isinstance(parent, (ast.ClassDef, ast.Module)):
            makers[func.name] = None if func.name in makers else maker  # type: ignore[attr-defined]
        return maker

    def _made(self, node: ast.AST, scope: _Scope, *, awaited: bool = False) -> _Obj | None:
        """What a function of this file gives, called as ``make()`` or ``self.make()``, or read as a property."""
        func, called = (node.func, True) if isinstance(node, ast.Call) else (node, False)
        maker = None
        if isinstance(func, ast.Name) and called and not self._shadowed(func):
            maker = None if func.id in self.module.names or func.id in self.bindings else self.makers.get(func.id)
        elif isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) and scope.cls is not None:
            maker = scope.cls.makers.get(func.attr) if func.value.id == scope.self_name else None
        if maker is None or maker.generator or maker.func in self.asked:
            return None
        read = any(_decorator_name(one) in ("property", "cached_property") for one in maker.func.decorator_list)
        if called == read or awaited != isinstance(maker.func, ast.AsyncFunctionDef):
            return None
        if maker.func.returns is not None:
            found = self._annotation_object(maker.func.returns)
            if found is not None:
                return found
        self.asked.add(maker.func)
        try:
            given = {None if one.value is None else self._object(one.value, maker.scope) for one in maker.returns}
        finally:
            self.asked.discard(maker.func)
        return given.pop() if len(given) == 1 else None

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
        self._record_loads(node)
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias in self.loads:
                    continue
                self.imports_bittensor = self.imports_bittensor or _is_bittensor(alias.name)
                self.imports_wallet = self.imports_wallet or _is_wallet(alias.name)
                if alias.asname:
                    self._bind_import(alias.asname, node.lineno, alias.name)
                else:
                    top = alias.name.split(".")[0]
                    self._bind_import(top, node.lineno, top)
            return
        module = node.module if node.level == 0 else None
        if module is not None:
            self.imports_bittensor = self.imports_bittensor or _is_bittensor(module)
            self.imports_wallet = self.imports_wallet or _is_wallet(module)
        for alias in node.names:
            if alias.name == "*" or alias in self.loads:
                continue
            path = f"{module}.{alias.name}" if module is not None else None
            self._bind_import(alias.asname or alias.name, node.lineno, path)

    def _record_loads(self, node: ast.Import | ast.ImportFrom) -> None:
        """Each name the statement takes from the adapter, and why that fails if it does."""
        for alias in node.names:
            load = self.copies.load(self.rel, node, alias)
            if load is None:
                continue
            self.loads[alias] = load
            self.imports_bittensor = True  # the file is written for the SDK
            root, *rest = alias.name.split(".")
            if isinstance(node, ast.Import) and not alias.asname and rest:
                self.loaded_as[root] = rest
                self._bind(root, node.lineno, None)
            elif alias.name != "*":
                self._bind(alias.asname or alias.name, node.lineno, load.path)
            if load.problem and not self._may_fail(node):
                self.problems.append(evidence(self.rel, node.lineno, load.problem))

    def _may_fail(self, node: ast.AST) -> bool:
        """Whether an import sits in a ``try`` that catches its failure, or is for the type checker only."""
        child, parent = node, self.parents.get(node)
        while parent is not None:
            if isinstance(parent, (ast.Try, ast.TryStar)) and child in parent.body:
                if any(map(catches_import, parent.handlers)):
                    return True
            elif isinstance(parent, ast.If) and child in parent.body and type_checking(parent.test):
                return True
            child, parent = parent, self.parents.get(parent)
        return False

    def _bind_import(self, name: str, line: int, path: str | None) -> None:
        """The same for an import that is not in ``loads``: a module named bittensor_v10 is then not the adapter."""
        self._bind(name, line, None if path and _is_adapter(path) else path)

    def _bind(self, name: str, line: int, path: str | None) -> None:
        """Record what ``name`` names from ``line`` on: a path of the SDK, the adapter or bittensor_wallet, or none."""
        self.bindings.setdefault(name, {})[line] = path if path and (_is_bittensor(path) or _is_adapter(path)) else None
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
        rest.reverse()
        inner = self.loaded_as.get(node.id)
        if base is None and inner and bindings is self.bindings and rest[: len(inner)] == inner:
            return ADAPTER, rest[len(inner) :]  # pkg.bittensor_v10.Subtensor
        return None if base is None else (base, rest)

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
            made = self._made(node.value, scope, awaited=True)
            if made is not None:
                return made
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
            return self._by_name(node.id) if node.id in _OBJECT_NAMES else None
        if isinstance(node, ast.Attribute):
            if self._chain(node) is not None:
                return None  # an SDK reference such as bt.subtensor, not an object
            base = node.value
            if node.attr == "v11":  # the adapter's way to bittensor 11's own client
                client = self._object(base, scope)
                if client is not None and client.kind != "metagraph" and client.adapted:
                    return replace(client, kind="subtensor", adapted=False)
            if node.attr in _API_GROUPS or node.attr == "inner_subtensor":
                api = self._object(base, scope)
                if api is not None and api.kind == "api":
                    return replace(api, kind="subtensor")
            if isinstance(base, ast.Name) and scope.cls is not None and base.id == scope.self_name:
                found = scope.cls.attrs.get(node.attr) or self._made(node, scope)
                if found is not None:
                    return found
            if (
                node.attr in _OBJECT_NAMES
                and _settings_free(base)
                and self._object(base, scope) is None
            ):
                return self._by_name(node.attr)
        return None

    def _by_name(self, name: str) -> _Obj:
        """In a file that imports the adapter, an object whose origin is unknown is most likely the adapter's."""
        handed = self.handed or not (self.in_tests or self._can_make_a_client())
        return _Obj(name, "name", adapted=bool(self.loads) or (handed and self.copies.there))

    def _can_make_a_client(self) -> bool:
        paths = {path for lines in self.bindings.values() for path in lines.values() if path}
        return any(path == PACKAGE or path in SUBTENSOR_CTORS or path in _API_CTORS for path in paths)

    def _by_member(self, node: ast.Attribute) -> _Obj | None:
        """The client, known by nothing but a member that only bittensor 10's has: ``st.get_current_block()``."""
        name, base = node.attr, node.value
        telling = name in _TELLING_MEMBERS or (name.count("_") > 1 and name not in _COMMON_MEMBERS)
        if self.in_tests or not telling or not self._only_in_10(name):
            return None
        makers = self.copies.own.methods.get(name, ())
        if makers and (_last_name(base) not in ("st", "sub") or any("subtensor" in maker for maker in makers)):
            return None
        if name in self.copies.own.fields and self._call_of(node) is None:
            return None  # a value that a class of the repository holds
        if name == "metagraph" and self._call_of(node) is None:
            return None  # `self.state.metagraph` is the metagraph, not a way to get one
        if isinstance(base, ast.Name) and (base.id in ("self", "cls") or base.id in self.bindings):
            return None
        if isinstance(base, ast.Call) and isinstance(base.func, ast.Name) and base.func.id == "super":
            return None
        if self._chain(node) is not None or _NOT_THE_CLIENT.search(_last_name(base)):
            return None
        return self._by_name("subtensor")

    def _only_in_10(self, name: str) -> bool:
        old = any(self.sdk.r10(f"{PACKAGE}.{client}.{name}") for client in ("Subtensor", "AsyncSubtensor"))
        return old and not any(self.sdk.r11(f"{PACKAGE}.{client}.{name}") for client in ("Subtensor", "Client"))

    def _may_be_own(self, node: ast.Attribute, found: _Obj) -> bool:
        """Whether an object known only by its name can be one of the repository's own classes."""
        own = self.copies.own
        if found.kind == "metagraph":
            return any("metagraph" in name for name in own.classes)
        makers = own.methods.get(node.attr, frozenset()) | own.sets.get(node.attr, frozenset())
        return any("subtensor" in name for name in makers)

    def _built(self, path: str | None) -> _Obj | None:
        """The object that a call of ``path`` gives, or that an annotation with it describes."""
        adapted = False
        if path is not None and _is_adapter(path):
            carried = adapter.resolve(path.split(".")[1:])
            adapted = carried is not None and carried.kind != "module"  # what it lacks is the SDK's own
            path = _in_sdk(path)
        if path in SUBTENSOR_CTORS:
            return _Obj("subtensor", "certain", path in _ASYNC_CTORS, adapted)
        if path in _API_CTORS and adapted:  # without the adapter the class is gone, and is reported
            return _Obj("api", "certain", adapted=True)
        return _Obj("metagraph", "certain", adapted=adapted) if path in METAGRAPH_CTORS else None

    def _object_from_call(self, call: ast.Call, scope: _Scope) -> _Obj | None:
        built = self._built(self._chain_path(call.func))
        if built is not None:
            awaiting = [ast.unparse(word.value) for word in call.keywords if word.arg == "async_subtensor"]
            return replace(built, is_async=built.is_async or awaiting == ["True"])
        func = call.func
        if isinstance(func, ast.Attribute) and func.attr == "metagraph":
            owner = func.value
            namespace = isinstance(owner, ast.Attribute) and owner.attr == "subnets"  # as in 11.3
            if namespace:
                owner = owner.value
            client = self._object(owner, scope)
            if client is not None and client.kind == "subtensor":
                return _Obj("metagraph", client.confidence, adapted=client.adapted and not namespace)
        return self._made(call, scope)

    def _annotation_object(self, node: ast.AST) -> _Obj | None:
        if isinstance(node, ast.Subscript):
            whole = node.value.attr if isinstance(node.value, ast.Attribute) else getattr(node.value, "id", None)
            return self._annotation_object(node.slice) if whole in _SAME_OBJECT else None
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
            return self._annotation_object(node.left) or self._annotation_object(node.right)
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and node not in self.quoted:
            self.quoted[node] = _quoted(node)
        if node in self.quoted:
            inner = self.quoted[node]
            return None if inner is None else self._annotation_object(inner)
        if isinstance(node, ast.Tuple):
            for element in node.elts:
                found = self._annotation_object(element)
                if found is not None:
                    return found
            return None
        return self._built(self._chain_path(node))

    # -- the adapter --------------------------------------------------------

    def _adapter_has(self, parts: list[str], node: ast.AST, *, called: bool = False) -> bool:
        """Whether the adapter carries ``bittensor_v10.<parts>``, which is then noted as used.

        A module of bittensor 10 cannot be called, there or here: ``bt.subtensor(...)`` is no use of it.
        """
        found = adapter.resolve(parts)
        if found is None or (called and found.kind == "module"):
            return False
        if parts:
            names = [adapter.old_names().get(parts[0], parts[0]), *parts[1:]]
            self._note_use(next((name for name in names if name in adapter.name_table()), names[0]), node)
        return True

    def _adapter_class_lacks(self, parts: list[str]) -> str | None:
        """The message for a member that a class of the adapter has not; of a class that 11.3 has too, a private one."""
        size = next((size for size in range(len(parts) - 1, 0, -1) if adapter.resolve(parts[:size]) is not None), 0)
        if not size or adapter.resolve(parts[:size]).kind == "module":
            return None
        path = ".".join(parts[:size])
        if _public(parts[size]) and self.sdk.r11(f"{PACKAGE}.{path}") is not None:
            return None
        message = f"{ADAPTER}.{path} has no {parts[size]}"
        if self.sdk.failure_point([PACKAGE, *parts[: size + 1]], 10) is None:
            return f"{message}."
        return f"{message}, and bittensor {V10}'s has none either."

    def _adapted_member(self, node: ast.Attribute, found: _Obj) -> bool:
        """Whether nothing is left to check about a member of the adapter's client or metagraph.

        It has the member, or only bittensor 11's own object has it, which is reported here.
        What the adapter left out is reported as it would be without the adapter.
        """
        blocking, awaiting = (kind.format(found.kind.capitalize()) for kind in ("{}", "Async{}"))
        owners = (awaiting,) if found.is_async else (blocking,)
        if found.confidence == "name" or found.kind == "metagraph":
            owners = (blocking, awaiting)
        for owner in owners:
            carried = adapter.surface().resolve(f"{ADAPTER}.{owner}.{node.attr}")
            if carried is not None:
                self._note_use(f"{blocking}.{node.attr}", node)
                call = self._call_of(node)
                if call is not None and carried.kind == "property":
                    self._called_property(node, call, found, f"{ADAPTER}.{owner}.{node.attr}")
                return True
        own = "Client" if found.is_async else blocking
        if found.confidence == "name" or self.sdk.r11(f"{PACKAGE}.{own}.{node.attr}") is None:
            return False
        call = self._call_of(node)
        client = f"{self._source(node.value)}.v11" if found.kind == "subtensor" else ""
        self._emit(
            f"B-{found.kind.upper()}", call if call is not None else node,
            f"{blocking}.{node.attr} is bittensor 11's own, and this {found.kind} is bittensor 10's, from the "
            f"adapter. Its client gives bittensor 11's client as .v11.",
            f"{client}.{node.attr}" if client else "subtensor.v11.subnets.metagraph(netuid)",
            v11_ref=f"{PACKAGE}.{own}.{node.attr}",
        )
        return True

    def _note_use(self, name: str, node: ast.AST) -> None:
        self.taken[name] = min(node.lineno, self.taken.get(name, node.lineno))  # type: ignore[attr-defined]

    def _note_newer(self, node: ast.AST, parts: list[str]) -> None:
        """Record a path bittensor 11 has when 10 lacks it: the file is, at least in part, written for 11."""
        for size in range(2, len(parts) + 1):
            symbol = self.sdk.r10(".".join(parts[:size]))
            if symbol is None:
                if len(parts) > 2 or parts[1] not in adapter.old_names():  # bt.wallet(...) is older than 10
                    self.newer.setdefault(".".join(parts[1:]), node.lineno)  # type: ignore[attr-defined]
                return
            if symbol.kind in ("external", "dynamic"):
                return  # what hangs below it is not known

    def _note_namespace(self, node: ast.Attribute) -> None:
        """The same for ``anything.subnets.metagraph``: a client is handed around under many names."""
        space = node.value
        if isinstance(space, ast.Attribute) and f"{space.attr}.{node.attr}" in self.sdk.namespaced:
            if self._chain(node) is None:  # bt.x.y is checked as a path of the SDK
                self.newer.setdefault(f"{space.attr}.{node.attr}", node.lineno)

    def _check_network_file(self) -> None:
        """The network classes are in a second file, which must be next to the one that is imported."""
        lines = [(line, name) for name, line in self.taken.items() if name in adapter.net_names()]
        copies = [path for load in self.loads.values() for path in load.copies]
        if lines and copies and not self.copies.has_net(copies):
            line, name = min(lines)
            where = " or ".join(dict.fromkeys(copies))
            self.problems.append(evidence(
                self.rel, line,
                f"{name} is in {adapter.NET}, which is not next to {where}. "
                "`migrate apply --adapter --write` puts it there.",
            ))

    def adapter_packages(self) -> dict[str, int]:
        """The packages the adapter needs for what this file takes from it, with the line."""
        if not self.loads:
            return {}
        first = min(alias.lineno for alias in self.loads)
        if all(load.copies == ("",) for load in self.loads.values()) and self.copies.installed:
            return {ADAPTER: first}  # the package brings its own
        needed = dict.fromkeys(adapter.REQUIRES[adapter.CORE], first)
        for name, line in sorted(self.taken.items(), key=lambda item: item[1]):
            wanted = [*adapter.REQUIRES_LATER.get(name.rpartition(".")[2], ())]
            wanted += adapter.REQUIRES[adapter.NET] if name in adapter.net_names() else ()
            for package in wanted:
                needed.setdefault(package, line)
        return needed

    # -- checks -------------------------------------------------------------

    def _is_chain_top(self, node: ast.AST) -> bool:
        if isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Load):
            return False
        parent = self.parents.get(node)
        return not (isinstance(parent, ast.Attribute) and parent.value is node)

    def _has_a_way_out(self, node: ast.Import | ast.ImportFrom) -> bool:
        """Whether the import is one of two, for 10 and for 11, and the other one works: ``try`` it, ``except
        ImportError`` take the other."""
        above = self.parents.get(node)
        if isinstance(above, (ast.Try, ast.TryStar)) and node in above.body:
            if any(catches_import(one) and self._all_in_11(one.body) for one in above.handlers):
                return True
        while above is not None:  # the other way may itself be a ``try``, or stand in a function
            if isinstance(above, ast.ExceptHandler) and catches_import(above):
                if self._all_in_11(self.parents[above].body):
                    return True
            above = self.parents.get(above)
        return False

    def _all_in_11(self, body: list[ast.stmt]) -> bool:
        wanted = [
            f"{one.module}.{alias.name}" if isinstance(one, ast.ImportFrom) else alias.name
            for one in body if isinstance(one, (ast.Import, ast.ImportFrom)) and not getattr(one, "level", 0)
            for alias in one.names
        ]
        return any(map(_is_bittensor, wanted)) and not any(
            _is_wallet(path) or _is_bittensor(path) and self.sdk.r11(path) is None for path in wanted
        )

    def _check_import(self, node: ast.Import | ast.ImportFrom) -> None:
        if self._has_a_way_out(node):
            return
        for alias in node.names:
            if alias in self.loads:
                self._check_load(alias, self.loads[alias])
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
                self._star_import(alias)
            else:
                self._import_reference(alias, node.module, None, star=True)

    def _star_import(self, alias: ast.alias) -> None:
        self._emit(
            "U-DYNAMIC", alias,
            "A star import hides which bittensor names this file uses.",
            "Import the names you use explicitly so they can be checked.",
        )

    def _check_load(self, alias: ast.alias, load: Load) -> None:
        """A name imported from the adapter: one it lacks comes from the installed SDK, so it is checked as that."""
        parts = load.path.split(".")[1:]
        if load.problem or not parts:
            return
        if parts[-1] == "*":
            self._star_import(alias)
        elif not self._adapter_has(parts, alias):
            self._import_reference(alias, _in_sdk(load.path), alias.asname or alias.name)

    def _import_reference(
        self, alias: ast.alias, path: str, asname: str | None, *, star: bool = False
    ) -> None:
        parts = path.split(".")
        if _given(self.sdk, self.copies.own.given, parts):
            return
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
        moved = None if star else self.sdk.moved_head(parts)
        if moved is not None:
            key, used = moved
            target, _note = MOVED_SYMBOLS[key]
            self._emit(
                "B-MOVED", alias, self._moved_message(".".join(parts[:used]), key),
                _import_line(target, asname, parts[used:]), v11_ref=target,
            )
            return
        if len(parts) > 1 and parts[1] in _OLD_PACKAGES:
            self._module_use(alias, parts)
            return
        symbol = self.sdk.r11(path)
        if symbol is None:
            self._unknown(alias, parts)
            return
        self._note_newer(alias, parts)
        if symbol.kind == "external" and not self.sdk.external_constant(path):
            self._unchecked(alias, path)

    def _check_chain(self, node: ast.Name | ast.Attribute) -> None:
        chain = self._chain(node)
        if chain is None:
            return
        self._check_path(node, self._call_of(node), *chain)

    def _check_path(self, node: ast.AST, call: ast.Call | None, base: str, rest: list[str]) -> None:
        """What ``node`` names: ``rest`` below ``base``, which an import brought; ``call`` when it is called."""
        own = next((index for index, name in enumerate(rest) if name in _PYTHONS_OWN), None)
        if own is not None:  # Subtensor.__name__: only Subtensor is the SDK's
            rest, call = rest[:own], None
            if not rest and "." in base:
                return  # a name that was imported is checked at its import
        if not _is_adapter(base):
            if not _given(self.sdk, self.copies.own.given, [*base.split("."), *rest]):
                self._check_reference(node, call, base, rest)
            return
        parts = [*base.split(".")[1:], *rest]
        if self._adapter_has(parts, node, called=call is not None):
            return
        message = self._adapter_class_lacks(parts)
        if message is not None:
            self._emit("B-UNKNOWN", call if call is not None else node, message, RULES["B-UNKNOWN"].suggestion)
            return
        count = len(self.findings)
        self._check_reference(node, call, _in_sdk(base), rest)
        if len(self.findings) == count and adapter.resolve(parts[:1]) is not None:
            name, member, there = parts[0], ".".join(parts[1:]) or "call", f"{PACKAGE}.{'.'.join(parts)}"
            if self.sdk.r11(there) is not None:  # but the adapter's own name hides that
                message = f"{ADAPTER}.{name} is bittensor 10's, which has no {member}."
                suggestion = f"import {PACKAGE}, and use {there}"
            else:  # a module's private name: neither release is asked for those
                message, suggestion = f"{ADAPTER}.{name} has no {member}.", RULES["B-UNKNOWN"].suggestion
            self._emit("B-UNKNOWN", call if call is not None else node, message, suggestion)

    def _check_reference(self, node: ast.AST, call: ast.Call | None, base: str, rest: list[str]) -> None:
        base_len = len(base.split("."))
        parts = [*base.split("."), *rest]
        path = ".".join(parts)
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
        moved = self.sdk.moved_head(parts)
        if moved is not None:
            self._moved_use(node, call, parts, *moved, written=moved[1] > base_len)
            return
        if len(parts) > 1 and parts[1] in _OLD_PACKAGES:
            if rest and self.sdk.v10_is_module(base):
                # a helper reached through an imported module; a name imported from a
                # dead module (SelectiveMetagraphIndex.Hotkeys) is reported at its import
                self._module_use(span, parts)
            elif (failure := self.sdk.failure_point(parts, 10)) is not None:  # nor was it there before
                name = f"{failure[1]}.{failure[2]}"
                self._emit("B-UNKNOWN", span, self.sdk.missing(name, parts), RULES["B-UNKNOWN"].suggestion)
            return
        symbol = self.sdk.r11(path)
        if symbol is not None:
            self._note_newer(node, parts)
        if symbol is None:
            self._unknown(span, parts)
        elif symbol.kind == "external":
            if call is not None or not self.sdk.external_constant(path):
                self._unchecked(span, path)
        elif call is not None:
            self._check_call(call, symbol, path)

    def _moved_use(
        self, node: ast.AST, call: ast.Call | None, parts: list[str], key: str, used: int, *, written: bool
    ) -> None:
        """A name that has another place in 11.3, reported where it is ``written`` out.

        Below a name that an import or alias brought, which is reported there, it is what the
        new place does not have, or takes otherwise: a new import does not mend that.
        """
        target, _note = MOVED_SYMBOLS[key]
        span = call if call is not None else node
        old, there = ".".join(parts[:used]), [*target.split("."), *parts[used:]]
        symbol = self.sdk.r11(".".join(there))
        failure = self.sdk.failure_point(there) if symbol is None else None
        if failure is not None and self._config_use(span, *failure):
            return
        problem = None
        if call is not None and symbol is not None and symbol.kind in _SIGNATURE_KINDS and symbol.params is not None:
            problem = _signature_problem(symbol.params, call)
        if not written:
            if failure is not None:
                before = self.sdk.failure_point(parts, 10) is not None
                self._emit(
                    "B-UNKNOWN", span,
                    f"{old} moved to {failure[1]} in 11.3, which has no {failure[2]}"
                    + (f", and {V10}'s has none either." if before else "."),
                    RULES["B-UNKNOWN"].suggestion,
                )
            elif problem is not None:
                self._signature(call, symbol.params, ".".join(there), problem)
            return
        message = self._moved_message(old, key)
        if failure is not None:
            message, there = f"{message} There it has no {failure[2]}.", failure[1].split(".")
        elif problem is not None:
            message += f" In 11.3 {'.'.join(there)}({_signature_text(symbol.params)}) {problem}."
        self._emit("B-MOVED", span, message, ".".join(there), v11_ref=target)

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
            message = f"{path} is a module in 11.3, not a metagraph constructor."
        else:
            message = f"In 11.3 metagraphs are not built with {path}(...)."
        self._emit(
            "B-METAGRAPH", call,
            f"{message} Fetch one with subtensor.subnets.metagraph(netuid).", target,
            v11_ref="bittensor.Subtensor.subnets.metagraph",
        )

    def _module_use(self, span: ast.AST, parts: list[str]) -> None:
        target, advice = self.sdk.advice(parts) or (None, RULES["B-MODULE"].suggestion)
        self._emit(
            "B-MODULE", span,
            f"{self.sdk.v10_module(parts)} does not exist in 11.3, which has no bittensor.core or "
            "bittensor.utils packages.",
            advice, v11_ref=target,
        )

    def _unknown(self, span: ast.AST, parts: list[str]) -> None:
        failure = self.sdk.failure_point(parts)
        if failure is None:
            return
        _parent, parent_path, missing = failure
        if self._config_use(span, *failure):
            return
        message = self.sdk.missing(f"{parent_path}.{missing}", parts)
        target, advice = (self.sdk.advice(parts) if parent_path == PACKAGE else None) or (
            None, RULES["B-UNKNOWN"].suggestion,
        )
        self._emit("B-UNKNOWN", span, message, advice, v11_ref=target)

    def _config_use(self, span: ast.AST, parent: Symbol, path: str, missing: str) -> bool:
        """Whether what 11.3 lacks there is bittensor's argparse integration, which is then reported."""
        if missing not in _CONFIG_MEMBERS or parent.kind != "class":
            return False
        self._emit(
            "C-CONFIG", span,
            f"{path}.{missing} is bittensor's argparse integration, which 11.3 removed.",
            RULES["C-CONFIG"].suggestion,
        )
        return True

    def _check_call(self, call: ast.Call, symbol: Symbol, path: str) -> None:
        if symbol.kind == "module":
            if path == f"{PACKAGE}.config":
                hint = self.sdk.removed.get("Config", "")
                self._emit(
                    "C-CONFIG", call,
                    f"bittensor.config is a module in 11.3 and cannot build an argparse config; "
                    f'the SDK says of Config: "{hint}".',
                    RULES["C-CONFIG"].suggestion,
                )
            else:
                self._emit(
                    "B-SIGNATURE", call, f"{path} is a module in 11.3 and cannot be called.",
                    RULES["B-SIGNATURE"].suggestion,
                )
            return
        position = _VERSION_KEY_POSITION.get(symbol.qualname)
        if position is not None and not _passes(call, position, "version_key"):
            self.notes.append(Note(VERSION_KEY, self.rel, call.lineno, VERSION_KEY_MESSAGE))
        if symbol.qualname in _SELL_ALL:
            self.notes.append(Note(SELLS_ALL, self.rel, call.lineno, SELLS_ALL_MESSAGE))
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
                "B-SIGNATURE", call, f"In 11.3 {signature} {problem}.", signature, confidence, v11_ref=path,
            )

    def _check_member(self, node: ast.Attribute) -> None:
        if node.attr.startswith("_"):
            return
        self._note_namespace(node)
        found = self._object(node.value, self.scopes.get(node, self.module))
        if found is None:
            found = self._by_member(node)
        elif self.handed and self._may_be_own(node, found):
            return
        if found is not None and found.confidence == "name":
            own, space = self.copies.own, node.value
            if own.asks_11 and (node.attr in own.methods or self._may_be_own(node, found)):
                return  # a view of the repository's own, with bittensor 10's names
            if isinstance(space, ast.Attribute) and f"{space.attr}.{node.attr}" in self.sdk.namespaced:
                return  # client.epochs.blocks_since_last_update is 11's
        if found is not None and found.kind == "api":  # what it hands on is its client's
            known = node.attr not in _API_GROUPS and self.sdk.r10(f"{PACKAGE}.Subtensor.{node.attr}")
            found = replace(found, kind="subtensor") if known else None
        if found is None or (found.adapted and self._adapted_member(node, found)):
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
            v10_client = "AsyncSubtensor" if client.is_async else "Subtensor"
            if client.confidence != "name" and self.sdk.r10(f"{PACKAGE}.{v10_client}.{member}") is None:
                self.newer.setdefault(f"{v10_client}.{member}", node.lineno)
            if not self._changed_member(node, client, current):
                self._v11_member(node, client, current, f"{v11_class}.{member}")
            return
        mapped = SUBTENSOR_METHODS.get(member)
        v10_class = "bittensor.AsyncSubtensor" if client.is_async else "bittensor.Subtensor"
        if client.confidence == "name" and mapped is None and self.sdk.r10(f"{v10_class}.{member}") is None:
            return  # an object we know only by its name, and a member 10.x did not have either
        call = self._call_of(node)
        awaited = client.is_async or (call is not None and self._awaited(call))
        owner = self._source(node.value) + (".v11" if client.adapted else "")
        if member == "get_current_block" and call is not None and not call.args and not call.keywords:
            if awaited:
                self._emit(
                    "B-SUBTENSOR", call,
                    "get_current_block() is not in 11.3; on the async client the current block "
                    "comes from await client.block().",
                    f"{owner}.block()", client.confidence, v11_ref="bittensor.Client.block",
                )
            else:
                self._emit(
                    "A-BLOCK", call,
                    "Subtensor.get_current_block() is not in 11.3; the current block is the "
                    "property Subtensor.block.",
                    f"{owner}.block", client.confidence, v11_ref="bittensor.Subtensor.block",
                )
            return
        message = f"Subtensor.{member} is not in bittensor 11.3."
        span: ast.AST = call if call is not None else node
        if mapped is None:
            self._emit("B-SUBTENSOR", span, message, RULES["B-SUBTENSOR"].suggestion, client.confidence)
            return
        suggestion, why = self._method_suggestion(mapped, call, owner, awaited)
        self._emit(
            "B-SUBTENSOR", span, f"{message} {mapped.note}{why}", suggestion, client.confidence,
            v11_ref=mapped.v11_ref,
        )

    def _awaited(self, call: ast.Call) -> bool:
        """Whether a call gives something to await: it is awaited, or handed to asyncio for that."""
        above = self.parents.get(call)
        if isinstance(above, ast.Call) and isinstance(above.func, ast.Attribute):
            return call in above.args and above.func.attr in _AWAITERS and _last_name(above.func.value) == "asyncio"
        return isinstance(above, ast.Await)

    def _changed_member(self, node: ast.Attribute, client: _Obj, current: Symbol) -> bool:
        """A member 11.3 still has under the same name, reported where the call is
        written for its 10.x meaning. Whether it was reported."""
        mapped = CHANGED_MEMBERS.get(node.attr)
        call = self._call_of(node)
        if mapped is None or call is None or not _called_as_in_10(current, call):
            return False
        awaited = client.is_async or self._awaited(call)
        suggestion, why = self._method_suggestion(mapped, call, self._source(node.value), awaited)
        self._emit(
            "B-SUBTENSOR", call,
            f"Subtensor.{node.attr} changed in bittensor 11.3: {mapped.note}{why}",
            suggestion, client.confidence, v11_ref=mapped.v11_ref,
        )
        return True

    def _v11_member(self, node: ast.Attribute, client: _Obj, current: Symbol, path: str) -> None:
        """A client member 11.3 has, used as 11.3 code: a call is checked against its
        signature, and a namespace (``subnets``) one level further, so an invented or
        misspelt method is reported."""
        call = self._call_of(node)
        if call is not None and current.kind == "property":
            self._called_property(node, call, client, path)
            return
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
            parts = deeper_path.split(".")
            if self.sdk.failure_point(parts) is not None:
                self._emit(
                    "B-UNKNOWN", outer_call if outer_call is not None else outer,
                    self.sdk.missing(deeper_path, parts), RULES["B-UNKNOWN"].suggestion, client.confidence,
                )
        elif outer_call is not None:
            self._member_call(outer_call, deeper, deeper_path, client.confidence)
            if deeper_path.endswith(".neurons.hotkey_owner") and not self.knows_zero_account:
                self.notes.append(Note(ZERO_OWNER, self.rel, outer_call.lineno, ZERO_OWNER_MESSAGE))

    def _called_property(self, node: ast.Attribute, call: ast.Call, client: _Obj, path: str) -> None:
        """``subtensor.block()`` on a blocking client: the property gives an int, and calling it fails.

        On the async client ``block`` is a method, so in async code the call may be right for
        a client known only by its name. Code that asks which of the two it has is left alone.
        """
        function: ast.AST = self.tree
        above = self.parents.get(call)
        while above is not None:
            if isinstance(above, (ast.FunctionDef, ast.AsyncFunctionDef)):
                function = above
                break
            above = self.parents.get(above)
        doubtful = client.confidence == "name" and (
            isinstance(function, ast.AsyncFunctionDef) or self.sdk.r10(f"bittensor.Subtensor.{node.attr}") is None
        )
        if doubtful or self._awaited(call) or _asks_kind(function, node.attr):
            return
        there, ref = ("", _in_sdk(path)) if client.adapted else (" in 11.3", path)
        self._emit(
            "B-SIGNATURE", call,
            f"{path} is a property{there}: reading it gives the value, and calling that value fails.",
            self._source(node), client.confidence, v11_ref=ref if self.sdk.r11(ref) is not None else None,
        )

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
        """None when the call's own arguments, copied into the template, call the 11.3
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
        return f"In 11.3 {mapped.v11_ref}({_signature_text(target.params)}) {problem}."

    def _metagraph_member(self, node: ast.Attribute, graph: _Obj) -> None:
        member = node.attr
        if self.sdk.r11(f"bittensor.Metagraph.{member}") is not None:
            parent = self.parents.get(node)
            if member == "block" and isinstance(parent, ast.Attribute) and parent.attr == "item":
                call = self._call_of(parent)
                if call is not None:
                    self._emit(
                        "B-METAGRAPH", call,
                        "Metagraph.block is a plain int in 11.3, so .item() fails.",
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
            f"Metagraph.{member} is not in bittensor 11.3.", suggestion, graph.confidence,
            v11_ref=METAGRAPH_REFS.get(member),
        )

    def _check_wallet(self, node: ast.AST) -> None:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            self._check_wallet_import(node)
        elif isinstance(node, (ast.Name, ast.Attribute)) and self._is_chain_top(node):
            self._check_wallet_chain(node)

    def _check_wallet_import(self, node: ast.Import | ast.ImportFrom) -> None:
        if self._has_a_way_out(node):
            return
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
        if len(parts) == 1:  # the package itself; each use names its own 11.3 path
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
            chain = self._chain(first)
            if chain is not None:
                self._check_named(call, func.id, *chain)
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
        elif name == "importorskip" and isinstance(first, ast.Constant) and first.value == PACKAGE:
            if where := self._adapter_file():
                self.notes.append(Note(SDK_ASKED, self.rel, call.lineno, SDK_ASKED_MESSAGE.format(where=where)))
        elif name in _REPLACERS and isinstance(first, ast.Constant) and isinstance(first.value, str):
            self._check_replaced(call, name, first.value)

    def _check_named(self, call: ast.Call, func: str, base: str, rest: list[str]) -> None:
        """``getattr(bt, name)`` and its like, where the name can stand there as text."""
        given = call.args[1].value if len(call.args) > 1 and isinstance(call.args[1], ast.Constant) else None
        changes = func in ("setattr", "delattr")
        if isinstance(given, str) and not changes:
            self._check_asked(call, func, base, [*rest, given])
        elif not _is_adapter(base):
            what = "on bittensor: the name is chosen at run time"
            what = "changes the installed bittensor package" if changes else what
            self._emit("U-DYNAMIC", call, f"{func}() {what}.", RULES["U-DYNAMIC"].suggestion)
        elif not self._adapter_has([*base.split(".")[1:], *rest], call, called=True):  # a value it has answers any name
            message = (RUN_TIME_CHANGE_MESSAGE if changes else RUN_TIME_MESSAGE).format(
                func=func, lacks=", ".join(adapter.lacks(self.sdk.v10))
            )
            self.notes.append(Note(RUN_TIME, self.rel, call.lineno, message))

    def _check_asked(self, call: ast.Call, func: str, base: str, rest: list[str]) -> None:
        """A name given as text is checked as the attribute it is; asking for one may be no error."""
        parts = [*_in_sdk(base).split("."), *rest]
        if not _is_adapter(base) and self.sdk.r11(".".join(parts[:-1])) is None:
            return  # what it is asked of is gone, which is reported where that stands
        asks = func == "hasattr" or len(call.args) > 2
        if asks and self.sdk.r11(".".join(parts)) is None and self.sdk.failure_point(parts, 10) is not None:
            return  # neither release has it, so the answer is the same
        count = len(self.findings)
        self._check_path(call, None, base, rest)
        if asks:
            then = "hasattr() then answers False." if func == "hasattr" else "getattr() then gives the default."
            self.findings[count:] = [
                replace(found, message=f"{found.message} {then}") for found in self.findings[count:]
            ]

    def _check_replaced(self, call: ast.Call, func: str, path: str) -> None:
        """A name that a test replaces by its path: 11.3 may not have it, and the adapter has its own."""
        parts = path.split(".")
        if len(parts) < 2 or parts[0] not in (PACKAGE, WALLET_PACKAGE):
            return
        in_sdk = parts[0] == PACKAGE
        where = self._adapter_file()
        if adapter.resolve(parts[1:] if in_sdk else parts[-1:]) is None:
            where = ""  # it is not the adapter's either
        lenient = any(keyword.arg in ("raising", "create") for keyword in call.keywords)
        failure = self.sdk.failure_point(parts) if in_sdk and not lenient else None
        if failure is not None:
            _parent, parent_path, missing = failure
            self._emit(
                "B-UNKNOWN", call, f"{func}({path!r}) raises an error with 11.3: {parent_path} has no {missing}.",
                f"Replace it in {where}, where the code takes it from." if where
                else "Replace the name that the migrated code uses.",
            )
        elif where:
            message = REPLACED_MESSAGE.format(name=".".join(parts[1:] if in_sdk else parts[-1:]), where=where)
            self.notes.append(Note(REPLACED, self.rel, call.lineno, message))

    def _check_stand_in(self) -> None:
        """The first place where the file puts something else in the place of bittensor, which the adapter may miss."""
        where = self._adapter_file()
        lines = [node.lineno for node in ast.walk(self.tree) if stands_in(node)] if where else []  # type: ignore[attr-defined]
        if lines:
            self.notes.append(Note(STAND_IN, self.rel, min(lines), STAND_IN_MESSAGE.format(where=where)))

    def _adapter_file(self) -> str:
        """The adapter's file in the repository, or its files; "" when there is none."""
        return " or ".join(path for path in self.copies.files if path.endswith(adapter.CORE))

    # -- output -------------------------------------------------------------

    def _unchecked(self, node: ast.AST, path: str) -> None:
        self.unchecked.append(evidence(self.rel, node.lineno, _redact(path)))  # type: ignore[attr-defined]

    def _removed_message(self, written: str, name: str) -> str:
        return f'{written} is not in 11.3; the SDK says: "{self.sdk.removed[name]}".'

    def _moved_message(self, written: str, key: str) -> str:
        target, note = MOVED_SYMBOLS[key]
        return f"{written} moved to {target} in 11.3." + (f" {note}" if note else "")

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
    """``(target, value, annotation)`` for each name an assignment-like node binds.

    ``a, b = x, y`` binds two. What the parts of any other value are is not known.
    """
    if isinstance(node, ast.Assign):
        for whole in node.targets:
            yield from ((target, value, None) for target, value in unpacked(whole, node.value) if value is not None)
    elif isinstance(node, ast.AnnAssign):
        yield node.target, node.value, node.annotation
    elif isinstance(node, ast.NamedExpr):
        yield node.target, node.value, None
    elif isinstance(node, (ast.With, ast.AsyncWith)):
        for item in node.items:
            if item.optional_vars is not None:
                yield item.optional_vars, item.context_expr, None


def _quoted(node: ast.Constant) -> ast.expr | None:
    """What an annotation in quotes says, with the place where it stands."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            inner = ast.parse(node.value.strip(), mode="eval").body
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None
    for part in ast.walk(inner):
        if hasattr(part, "lineno"):
            ast.copy_location(part, node)
    return inner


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
    """What ``await client`` and ``async with client as c`` give: in 11.3 the async
    ``Client`` (``Subtensor.__await__`` and ``__aenter__`` return one)."""
    return found if found.kind == "metagraph" else replace(found, is_async=True)


def _settings_free(node: ast.AST) -> bool:
    while isinstance(node, ast.Attribute):
        if node.attr.lower() in _CONFIG_NAMES:
            return False
        node = node.value
    return isinstance(node, ast.Name) and node.id.lower() not in _CONFIG_NAMES


# the namespace of 11's client, bittensor 10's grouped client and what stands in for a client in a test
_NOT_THE_CLIENT = re.compile(r"^subnets$|_api$|RuntimeApi$|mock|fake|stub", re.IGNORECASE)


def _last_name(node: ast.AST) -> str:
    return node.id if isinstance(node, ast.Name) else node.attr if isinstance(node, ast.Attribute) else ""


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


def _is_adapter(name: str) -> bool:
    return name == ADAPTER or name.startswith(f"{ADAPTER}.")


def _in_sdk(path: str) -> str:
    """The same path in the SDK: bittensor_v10.MockSubtensor -> bittensor.MockSubtensor."""
    return PACKAGE + path[len(ADAPTER) :]


def _is_wallet(name: str) -> bool:
    return name == WALLET_PACKAGE or name.startswith(f"{WALLET_PACKAGE}.")


def _wallet_import_message(path: str) -> str:
    if path == WALLET_PACKAGE:
        replaced = (
            "bittensor 11.3 replaces the bittensor_wallet package (bittensor-wallet) with "
            "bittensor.wallet and no longer installs it"
        )
    else:
        replaced = (
            f"{path} comes from bittensor-wallet, which bittensor 11.3 replaces with "
            "bittensor.wallet and no longer installs"
        )
    return f"{replaced}, so this import fails unless the project installs bittensor-wallet itself."


def _wallet_use_message(path: str, note: str) -> str:
    return f"{path} comes from bittensor-wallet, which bittensor 11.3 replaces. {note}".strip()


def _simple_log_call(call: ast.Call) -> bool:
    return (
        len(call.args) == 1
        and not isinstance(call.args[0], ast.Starred)
        and all(keyword.arg in LOG_STD_KWARGS for keyword in call.keywords)
    )


def _passes(call: ast.Call, position: int, name: str) -> bool:
    """Whether the call fills the parameter; ``*args`` or ``**options`` might, so they count."""
    if any(isinstance(arg, ast.Starred) for arg in call.args):
        return True
    return 0 <= position < len(call.args) or any(word.arg in (name, None) for word in call.keywords)


def _asks_kind(function: ast.AST, member: str) -> bool:
    """Whether the code calls ``callable``, ``isinstance`` or the like on ``member``."""
    return any(
        isinstance(part, ast.Call)
        and (part.func.id if isinstance(part.func, ast.Name) else getattr(part.func, "attr", "")) in _TYPE_TESTS
        and any(
            (isinstance(inner, ast.Attribute) and inner.attr == member)
            or (isinstance(inner, ast.Constant) and inner.value == member)
            for inner in ast.walk(part)
        )
        for part in ast.walk(function)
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
    """Whether a call of a member 11.3 kept by name is written for 10.x: the member is
    no longer callable (a namespace), the arguments do not bind to its 11.3 signature,
    or a string comes first where 11.3 takes a storage item."""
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
    """The 11.3 name a removed 10.x name's finding points at, if any."""
    rule = REMOVED_RULES[name]
    if rule == "B-ASYNC":
        return "bittensor.Subtensor"
    if rule == "C-NEURON":
        return NEURON_TARGETS.get(name)
    return None


def _signature_text(params: tuple[Param, ...], *, optional: bool = False) -> str:
    """The parameters as a call has them; ``optional`` marks those that a call may leave out."""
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
            out.append(f"{param.name}=..." if optional and param.has_default else param.name)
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
