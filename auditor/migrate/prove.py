"""Ask one chain the same questions with bittensor 10.5.0 and with the adapter on 11.3, and compare.

The questions are ``adapter/probes.py``, a program written for bittensor 10. It runs twice, each
time with an official SDK in an environment of its own: one this module makes, or an interpreter
the user names. The first run picks the block and the addresses, the second asks the same again.
Nothing of a repository runs, nothing is written to a chain, and no wallet can be opened: the
runs see an empty home folder and none of the user's settings.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import defaultdict
from collections.abc import Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from ..model import AuditError, Evidence
from . import adapter
from .adapter import probes
from .adopt import Adoption
from .apply import apply_repo
from .deps import V10, V11, admits
from .scan import DEP_SPEC, _in_tests
from .sdkindex import PINNED

SAME, WORDS, KNOWN = "same", "same error", "known"
DIFFERENT, GONE, LOST = "different", "not available", "not compared"
STATUSES = (SAME, WORDS, KNOWN, DIFFERENT, GONE, LOST)
GROUPS = ("chain", "metagraph", "offline", "messages")
CLIENTS = ("blocking", "async")
PYTHON = Path("Scripts/python.exe") if os.name == "nt" else Path("bin/python")


@dataclass(frozen=True)
class Known:
    """A difference that is understood: what each side gives, by the kind of error (None: an answer)."""

    v10: tuple[str | None, ...]
    v11: str | None
    why: str
    places: str = ""  # where two answers may part; a regular expression

    def covers(self, one: dict, two: dict) -> bool:
        if one.get("error") not in self.v10 or two.get("error") != self.v11:
            return False
        places = [at for at, _, _ in differences(one, two)]
        return not self.places or (places != [] and all(re.search(self.places, at) for at in places))


_AS_HEX = (
    "bittensor 10 reads every text that starts with 0x as hex; one such text in anybody's identity, and it "
    "fails instead of answering; the adapter leaves the text as it is"
)
# Function -> what is known about it. Anything else is a difference.
KNOWN_DIFFERENCES = {
    "get_block_info": Known(
        (None,),
        None,
        "for a call inside another call, bittensor 10 hashes everything that follows it in the extrinsic as "
        "well; 11.3 gives the hash of the call",
        r"\['call_args'\].*\['call_hash'\]$",
    ),
    "get_delegate_identities": Known(("UnicodeDecodeError", "ValueError"), None, _AS_HEX),
    "get_ema_tao_inflow": Known(
        ("TypeError",),
        None,
        "where the chain has no value, bittensor 10.5.0's blocking client fails; its awaiting client "
        "returns None, and so does the adapter",
    ),
    "query_identity": Known(("UnicodeDecodeError", "ValueError"), None, _AS_HEX),
    "utils.networking.ip_to_int": Known(
        ("AddrFormatError",),
        "ValueError",
        "bittensor 10 reads addresses with the netaddr package, which 11.3 does not bring",
    ),
}

# What the adapter offers and no question covers, by the reason.
_REASONS = {
    "it writes to the chain; examples/chain-proof compares the writes on a test chain": """
        Subtensor.burned_register Subtensor.commit_weights Subtensor.register Subtensor.register_limit
        Subtensor.reveal_weights Subtensor.root_register Subtensor.serve_axon Subtensor.set_commitment
        Subtensor.set_reveal_commitment Subtensor.set_weights Subtensor.transfer burned_register_extrinsic
        commit_timelocked_weights_extrinsic commit_weights_extrinsic publish_metadata_extrinsic
        register_limit_extrinsic reveal_weights_extrinsic root_register_extrinsic serve_axon_extrinsic
        serve_extrinsic set_weights_extrinsic transfer_extrinsic""",
    "it is a price for the next block only; examples/chain-proof compares it on a test chain": """
        Subtensor.get_transfer_fee""",
    "it hands every call to the client, whose answers are compared": "SubtensorApi add_legacy_methods",
    "it writes new keys into a folder; examples/chain-proof pays with them": "get_mock_wallet",
    "it serves or sends requests; examples/chain-proof compares whole requests between miners and validators": """
        Axon AxonMiddleware BTStreamingResponseModel BrokenThreadPool Dendrite DendriteMixin FastAPIThreadedServer
        NULL_ENTRY PriorityThreadPoolExecutor StreamingSynapse SubnetsAPI create_error_response log_and_handle_error
        logger""",
    "its answer changes with every block": """
        Subtensor.block Subtensor.get_current_block Subtensor.last_drand_round Subtensor.wait_for_block""",
    "it sets up or describes the client and asks the chain nothing": """
        Subtensor.add_args Subtensor.chain_endpoint Subtensor.close Subtensor.config Subtensor.help
        Subtensor.initialize Subtensor.log_verbose Subtensor.network Subtensor.setup_config SubtensorMixin
        get_async_subtensor""",
    "`Subtensor.metagraph` runs it": "Metagraph.sync async_metagraph",
    "it keeps, loads or describes what `Subtensor.metagraph` read": """
        Metagraph.chain_endpoint Metagraph.load Metagraph.load_from_path Metagraph.mechanisms_emissions_split
        Metagraph.metadata Metagraph.save Metagraph.should_sync Metagraph.state_dict Metagraph.subtensor""",
    "raw calls go through async-substrate-interface, the same package on both sides": """
        Subtensor.compose_call Subtensor.get_extrinsic_fee Subtensor.sign_and_send_extrinsic Subtensor.substrate
        Subtensor.validate_extrinsic_params""",
    "it is bittensor 11's own client": "Subtensor.v11",
    "it is a part of `logging`, whose output is compared": """
        BittensorConsole BtFileFormatter BtStreamFormatter CUSTOM_LOGGER_METHOD_STACK_LEVEL LoggingMachine""",
    "it is a base of classes that are compared": """
        DelegateInfoBase InfoBase MetagraphMixin NonTorchMetagraph""",
    "it only names a type": "BlockNumber MockChainState MockSubtensorState MockSystemState Salt UIDs Weights",
    "bittensor 10 itself does not use it": "ReusableCoroutine",
    "bittensor 10.5.0 needs torch for it, which its environment here does not have": """
        Tensor cast_dtype dtypes tensor""",
    "it asks public services for the address of this machine": "get_external_ip",
    "it is the version of the installed SDK": "__version__",
}
NOT_ASKED = {name: why for why, names in _REASONS.items() for name in names.split()}
# Name in a question -> what the question is about.
_HELPERS = {
    "Echo": "Synapse",
    "Hashed": "Synapse",
    "alice": "Keypair",
    "blamed": "Synapse",
    "call_params": "AxonServeCallParams",
    "called": "logging",
    "config": "Config",
    "filled": "Synapse",
    "forgotten": "Keyfile",
    "levels": "logging",
    "logged": "logging",
    "made": "Wallet",
    "mocked": "MockSubtensor",
    "mocked_step": "MockSubtensor",
    "neuron": "NeuronInfo",
    "on_console": "logging",
    "pool": "DynamicInfo",
    "read_again": "Wallet",
    "replied": "Synapse",
    "response": "ExtrinsicResponse",
    "said": "logging",
    "stored": "MockSubtensor",
    "with_password": "Wallet",
    "with_status": "Synapse",
    "words_of": "Wallet",
}

_GONE_ERRORS = frozenset({"StateDiscardedError", "BlockNotFound"})
_GONE_WORDS = re.compile(r"discarded|unknown ?block", re.IGNORECASE)
_GONE_TEXT = re.compile(r"State (?:already )?discarded for 0x")
_LOST_ERRORS = re.compile(
    r"Connection|Timeout|Handshake|InvalidStatus|MaxRetriesExceeded|SSLError|gaierror|RpcPolicy"
)
_LOST_WORDS = re.compile(r"timed out|too many requests|rate limit|\b429\b", re.IGNORECASE)
_ON_CHAIN = frozenset(probes.READS + probes.PLAIN + probes.WITH_CLIENT)
_MESSAGES = frozenset(probes.MESSAGES)
_ENVIRONMENT = (
    "PATH LD_LIBRARY_PATH LANG LC_ALL TMPDIR TEMP TMP SYSTEMROOT SSL_CERT_FILE SSL_CERT_DIR REQUESTS_CA_BUNDLE "
    "HTTP_PROXY HTTPS_PROXY ALL_PROXY NO_PROXY WS_PROXY WSS_PROXY"
).split()
_ABOUT = (
    "import json, platform, sys; from importlib.metadata import version; from importlib.util import find_spec; "
    "missing = [name for name in sys.argv[1:] if find_spec(name) is None]; "
    "print(json.dumps([version('bittensor'), platform.python_version(), missing]))"
)


@dataclass(frozen=True)
class Side:
    """One of the two official SDKs, with the interpreter that has it."""

    sdk: str
    python: str
    interpreter: Path


@dataclass(frozen=True)
class Row:
    """One question and what both sides answered."""

    call: str
    group: str
    client: str  # "" when no client is asked
    status: str
    v10: dict | None
    v11: dict | None
    why: str = ""


@dataclass(frozen=True)
class Used:
    """A name of bittensor 10 that the repository's own code uses, and the questions about it."""

    name: str
    path: str
    line: int
    files: int
    asked: int
    result: str


@dataclass(frozen=True)
class ProveResult:
    target: str | None
    network: str | None  # None when no chain was asked; without the secrets of an address
    netuid: int | None
    block: int | None
    v10: Side
    v11: Side
    rows: tuple[Row, ...]
    inputs: dict[str, object]  # what was asked about: the subnet, and the keys that the first run picked
    used: tuple[Used, ...] = ()
    problems: tuple[Evidence, ...] = ()  # why the results do not hold for the adapter in the repository

    def count(self, status: str, group: str | None = None) -> int:
        return sum(row.status == status and group in (None, row.group) for row in self.rows)

    @property
    def exit_code(self) -> int:
        """0 when every question was compared and nothing unexpected came out."""
        good = self.count(SAME) + self.count(WORDS) + self.count(KNOWN)
        return 0 if self.rows and good == len(self.rows) and not self.problems else 1


def prove_repo(
    target: Path | None = None,
    *,
    netuid: int | None = None,
    network: str = "finney",
    block: int | None = None,
    v10_python: str | Path | None = None,
    v11_python: str | Path | None = None,
    client: str | None = None,
    chain: bool = True,
    everything: bool = False,
    cache: Path | None = None,
    timeout: float = 900.0,
    answers: Path | None = None,
) -> ProveResult:
    """Compare the answers of both SDKs; with ``target``, also say which of them that repository uses."""
    if chain and netuid is None:
        raise AuditError("--netuid is needed to ask a chain; --no-chain compares only what needs none")
    applied = apply_repo(target, adapter=True) if target is not None else None  # a plan: nothing is written
    places = _places(applied.adapter) if applied is not None and applied.adapter is not None else {}
    v10, v11 = sides(v10_python, v11_python, cache)
    clients = _clients(client, places) if chain else ()
    hidden = _Hidden(network)
    more = ["--all"] if everything else []
    start = ["--netuid", str(netuid), *(["--block", str(block)] if block else [])]
    on_chain: dict[str, list[dict]] = {}
    with tempfile.TemporaryDirectory(prefix="slra-prove-") as tmp, ThreadPoolExecutor(2) as pool:

        def ask(side: Side, what: str, *options: str) -> tuple[Path, dict]:
            out = Path(tmp, f"bittensor-{side.sdk.partition('.')[0]}-{what}.json")
            _ask(side, [*options, *more], out, timeout, hidden)
            return out, json.loads(out.read_text(encoding="utf-8"))

        _say("Asking both about everything that needs no chain ...")
        rest = [pool.submit(ask, side, "no-chain", "--no-chain", "--messages") for side in (v10, v11)]
        for one in clients:  # one after the other and nothing else: a node drops old blocks
            for side in (v10, v11):
                _say(f"Asking bittensor {side.sdk} on the chain ({one} client) ...")
                out, found = ask(side, one, "--no-objects", "--network", network, "--client", one, *start)
                on_chain.setdefault(one, []).append(found)
                start = ["--inputs", str(out)]  # what the first run picked is what every other is asked
                block, inputs = found["block"], found["inputs"]
        without = [run.result()[1] for run in rest]
        if answers is not None:
            answers.mkdir(parents=True, exist_ok=True)
            for out in Path(tmp).glob("*.json"):
                shutil.copy(out, answers)
    rows = list(_compare(*(one["results"] for one in without), ""))
    for one, both in on_chain.items():
        rows += _compare(*(found["results"] for found in both), one)
    use = applied.before.adapter if applied is not None else None
    return ProveResult(
        str(target) if target is not None else None,
        hidden.shown if chain else None,
        netuid if chain else None,
        block if chain else None,
        v10,
        v11,
        tuple(rows),
        inputs if chain else {},
        _used(places, rows, chain),
        use.problems if use is not None else (),
    )


# --------------------------------------------------------------------------
# the two SDKs
# --------------------------------------------------------------------------


def sides(
    v10_python: str | Path | None = None,
    v11_python: str | Path | None = None,
    cache: Path | None = None,
    own_calls: bool = False,
) -> tuple[Side, Side]:
    """Both SDKs, each in the interpreter that was named or in an environment made for it in ``cache``.

    ``own_calls``: for code that also builds, signs and sends calls itself. `migrate prove` does not.
    """
    cache = cache or Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "slra"
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(_side, V10, f"=={V10}", v10_python, cache, own_calls)
        second = pool.submit(_side, V11, DEP_SPEC, v11_python, cache, own_calls)
        return first.result(), second.result()


def requirements(version: str, own_calls: bool = False) -> dict[str, str]:
    """What this side needs beside the SDK, by import name: on 11.3, the packages that the adapter imports."""
    if version == V10:
        return {}
    later = adapter.REQUIRES_LATER["Tensor"] | (adapter.REQUIRES_LATER["substrate"] if own_calls else {})
    return adapter.REQUIRES[adapter.CORE] | adapter.REQUIRES[adapter.NET] | later


def environment(version: str, cache: Path) -> Path:
    """The interpreter of a virtual environment that has this SDK; it is made when it is first needed."""
    folder = cache / f"bittensor-{version}-python{sys.version_info[0]}.{sys.version_info[1]}"
    python, ready = folder / PYTHON, folder / "slra-ready"
    if ready.is_file() and python.is_file():
        return python
    _say(f"Installing bittensor {version} into {folder} (once; about a minute) ...")
    pip = [python, "-I", "-m", "pip", "--disable-pip-version-check", "--no-input"]
    try:
        _run([sys.executable, "-m", "venv", "--clear", folder], timeout=300)
        with tempfile.TemporaryDirectory() as tmp:
            only_wheel = ["--no-deps", "--only-binary", ":all:", "--dest", tmp]
            _run([*pip, "download", "--quiet", *only_wheel, f"bittensor=={version}"], timeout=600)
            (wheel,) = Path(tmp).glob("*.whl")
            digest = hashlib.sha256(wheel.read_bytes()).hexdigest()
            if digest != PINNED[version][0]:
                raise AuditError(f"{wheel.name} has SHA-256 {digest}, not {PINNED[version][0]}")
            needs = requirements(version, own_calls=True).values()
            _run([*pip, "install", "--quiet", wheel, *needs], timeout=1200)
    except AuditError as error:
        option = "--v10-python" if version == V10 else "--v11-python"
        raise AuditError(
            f"could not install bittensor {version}: {error} ({option} names an interpreter that has it)"
        ) from error
    ready.write_text(f"bittensor {version}\n", encoding="utf-8")
    return python


def _side(version: str, spec: str, given: str | Path | None, cache: Path, own_calls: bool) -> Side:
    python = Path(shutil.which(str(given)) or given) if given is not None else environment(version, cache)
    python = Path(os.path.abspath(python))  # not resolved: that would lead out of a virtual environment
    needs = requirements(version, own_calls)
    try:
        sdk, running, missing = json.loads(_run([python, "-I", "-B", "-c", _ABOUT, *needs], timeout=120))
    except AuditError as error:
        raise AuditError(str(error) if str(python) in str(error) else f"{python}: {error}") from error
    except ValueError as error:
        raise AuditError(f"cannot run {python}: it does not answer like Python") from error
    if not admits(spec, sdk):
        raise AuditError(f"{python} has bittensor {sdk}; this side of the comparison needs bittensor{spec}")
    if missing:
        wanted = " ".join(f"'{needs[name]}'" for name in missing)
        raise AuditError(f"{python} lacks what the adapter imports: {python} -m pip install {wanted}")
    return Side(sdk, running, python)


def _say(text: str) -> None:
    print(text, file=sys.stderr, flush=True)


def _run(
    command: Sequence[object], *, timeout: float, env: dict[str, str] | None = None, cwd: Path | None = None
) -> str:
    words = [str(word) for word in command]
    try:
        done = subprocess.run(
            words, stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout, env=env, cwd=cwd,
            text=True, encoding="utf-8", errors="replace",
        )  # fmt: skip
    except OSError as error:
        raise AuditError(f"cannot run {words[0]}: {error.strerror or error}") from error
    except subprocess.TimeoutExpired as error:
        raise AuditError(f"{Path(words[0]).name} did not finish in {timeout:g} s") from error
    if done.returncode:
        last = [line.strip() for line in done.stderr.splitlines() if line.strip()]
        if last and "ResolutionImpossible" in last[-1]:  # pip names the packages further up
            last = [line for line in last if "Cannot install" in line] or last
        raise AuditError(
            last[-1] if last else f"{Path(words[0]).name} ended with exit code {done.returncode}"
        )
    return done.stdout


# --------------------------------------------------------------------------
# the questions
# --------------------------------------------------------------------------


class _Hidden:
    """The address of a node may hold a key: only its scheme and host are shown."""

    def __init__(self, network: str) -> None:
        self.shown, self.secrets = network, list[str]()
        if "://" not in network:
            return
        try:
            url = urlsplit(network)
            host = (url.hostname or "") + (f":{url.port}" if url.port else "")
        except ValueError as error:
            raise AuditError(
                "--network is not an address: use a name such as finney, or ws://host:port"
            ) from error
        rest = url.path.strip("/") or url.query
        self.shown = f"{url.scheme}://{host}" + ("/..." if rest else "")
        said = url.netloc.rpartition("@")[0]
        parts = [network, network.rstrip("/"), said, *said.split(":"), url.path.strip("/"), url.query]
        parts += [part for part in re.split(r"[/&=]", f"{url.path}&{url.query}") if len(part) > 7]
        self.secrets = sorted({part for part in parts if len(part) > 3 and part not in self.shown}, key=len)[
            ::-1
        ]

    def clean(self, text: str) -> str:
        for secret in self.secrets:
            text = text.replace(secret, self.shown if "://" in secret else "<hidden>")
        return text


def _ask(side: Side, options: Sequence[str], out: Path, timeout: float, hidden: _Hidden) -> None:
    """Run the questions with one SDK, away from everything that is the user's, and keep the answers in ``out``."""
    home = out.with_suffix("")
    home.mkdir()
    env = {name: value for name, value in os.environ.items() if name.upper() in _ENVIRONMENT}
    env |= {"HOME": str(home), "USERPROFILE": str(home)}
    script = Path(probes.__file__).resolve()
    try:
        _run([side.interpreter, "-I", "-B", script, *options, "--out", out], timeout=timeout, env=env)
    except AuditError as error:
        old = " (choose a newer --block, or --network archive)" if _GONE_WORDS.search(str(error)) else ""
        raise AuditError(f"bittensor {side.sdk}: {hidden.clean(str(error))}{old}") from None
    if hidden.secrets:
        out.write_text(hidden.clean(out.read_text(encoding="utf-8")), encoding="utf-8")


def _compare(one: dict[str, dict], two: dict[str, dict], client: str) -> Iterator[Row]:
    for call in dict.fromkeys([*one, *two]):
        first, second = _answer(one, call), _answer(two, call)
        if first is None and second is None:
            continue  # the metagraph that one side has no fields of
        group = _group(call)
        on_chain = group in ("chain", "metagraph")
        status, why = _judge(call, first, second, on_chain)
        yield Row(call, group, client if on_chain else "", status, first, second, why)


def _answer(answers: dict[str, dict], call: str) -> dict | None:
    """The answer to ``call``; where a whole metagraph failed, that error stands for each of its fields."""
    if call in answers:
        whole = call.startswith("metagraph(") and call.endswith(")")
        return None if whole and "error" not in answers[call] else answers[call]
    return answers.get(call.rpartition(").")[0] + ")")


def _group(call: str) -> str:
    call = re.sub(r" #\d+$", "", call)
    if call in _ON_CHAIN:
        return "chain"
    if call.startswith("metagraph("):
        return "metagraph"
    return "messages" if call in _MESSAGES else "offline"


def _judge(call: str, one: dict | None, two: dict | None, on_chain: bool) -> tuple[str, str]:
    if on_chain and (is_gone(one) or is_gone(two)):
        return GONE, "the node does not have the state of this block"
    if on_chain and (is_lost(one) or is_lost(two)):
        return LOST, "the connection failed"
    if one is None or two is None:
        return DIFFERENT, "only one side has this"
    if one == two:
        return SAME, ""
    known = KNOWN_DIFFERENCES.get(call.partition("(")[0])
    if known is not None and known.covers(one, two):
        return KNOWN, known.why
    return (WORDS, "") if "error" in one and one["error"] == two.get("error") else (DIFFERENT, "")


def is_gone(answer: dict | None) -> bool:
    if answer is None:
        return False
    if "error" not in answer:  # some reads return the node's refusal as text
        return _GONE_TEXT.search(json.dumps(answer)) is not None
    return answer["error"] in _GONE_ERRORS or _GONE_WORDS.search(answer["message"]) is not None


def is_lost(answer: dict | None) -> bool:
    return answer is not None and bool(
        _LOST_ERRORS.search(answer.get("error", "")) or _LOST_WORDS.search(answer.get("message", ""))
    )


def differences(one: object, two: object, place: str = "") -> Iterator[tuple[str, object, object]]:
    """Every place where two answers part, and what each has there."""
    if isinstance(one, dict) and isinstance(two, dict):
        if one.keys() == two.keys() == {"dict"} and _names(one) == _names(two):  # a dict of the caller
            pairs = zip(_names(one), one["dict"], two["dict"], strict=True)
            parts = [(f"{place}[{name}]", first[1], second[1]) for name, first, second in pairs]
        else:
            for key in dict.fromkeys([*one, *two]):
                if key not in one or key not in two:
                    yield f"{place}.{key}", one.get(key), two.get(key)
            parts = [(f"{place}.{key}", one[key], two[key]) for key in one if key in two]
    elif isinstance(one, list) and isinstance(two, list) and len(one) == len(two):
        parts = [(f"{place}[{at}]", *pair) for at, pair in enumerate(zip(one, two, strict=True))]
    else:
        yield place, one, two
        return
    for at, first, second in parts:
        if first != second:
            yield from differences(first, second, at)


def _names(answer: dict) -> list[str]:
    return [repr(key) for key, _value in answer["dict"]]


def first_difference(one: object, two: object) -> tuple[str, object, object]:
    return next(differences(one, two), ("", one, two))


# --------------------------------------------------------------------------
# what a repository uses
# --------------------------------------------------------------------------

_Places = dict[str, list[tuple[str, int]]]


def _places(adoption: Adoption) -> _Places:
    """Each name that the repository's own code takes, or would take, from the adapter, and where."""
    found: _Places = defaultdict(list)
    for path, scan in sorted(adoption.scans.items()):
        if not _in_tests(path):
            for name, line in (scan.adapter or {}).items():
                found[name].append((path, line))
    return dict(sorted(found.items()))


def _clients(given: str | None, places: _Places) -> tuple[str, ...]:
    if given is not None:
        return CLIENTS if given == "both" else (given,)
    awaiting = not {"AsyncSubtensor", "get_async_subtensor", "async_metagraph"}.isdisjoint(places)
    blocking = "Subtensor" in places or not awaiting
    return tuple(name for name, used in zip(CLIENTS, (blocking, awaiting), strict=True) if used)


def _used(places: _Places, rows: Sequence[Row], chain: bool) -> tuple[Used, ...]:
    seen = [(row, _classes(row.v10)) for row in rows] if places else []
    used = []
    for name, found in places.items():
        asked = [row for row, classes in seen if _asks(row, name) or name in classes]
        if asked:
            worst = max((row.status for row in asked), key=_WORST.index)
            result = SAME if worst in (WORDS, KNOWN) else worst
        elif name in NOT_ASKED:
            result = NOT_ASKED[name]
        elif name in adapter.modules():
            result = "a whole module: which of its names the code uses is not known"
        else:
            ends = name.partition(".")[0].endswith(("Subtensor", "Metagraph", "metagraph"))
            result = "no chain was asked" if ends and not chain else "no question about it"
        used.append(Used(name, *found[0], len(found), len(asked), result))
    return tuple(used)


_WORST = (SAME, WORDS, KNOWN, LOST, GONE, DIFFERENT)


def _asks(row: Row, name: str) -> bool:
    """Whether the question is about that name."""
    owner, _, member = name.partition(".")
    if owner == "Subtensor" and member:
        return row.client != "" and row.call.startswith(f"{member}(")
    if owner == "Metagraph":
        return row.group == "metagraph" and (not member or row.call.endswith(f").{member}"))
    if name == "AsyncMetagraph":
        return row.group == "metagraph" and row.client == "async"
    if name in ("Subtensor", "AsyncSubtensor"):
        return row.client == ("blocking" if name == "Subtensor" else "async")
    if row.client and row.call not in probes.WITH_CLIENT or name in adapter.modules():
        return False
    names = set(re.findall(r"\w+", row.call))
    return name in names or name in {_HELPERS.get(helper) for helper in names}


def _classes(answer: object) -> set[str]:
    """The names of the classes in an answer: `AxonInfo` is compared where a neuron is."""
    found, waiting = set(), [answer]
    while waiting:
        one = waiting.pop()
        if isinstance(one, dict):
            if isinstance(one.get("object"), str):
                found.add(one["object"])
            if "Balance" in one:
                found.add("Balance")
            waiting += one.values()
        elif isinstance(one, list):
            waiting += one
    return found
