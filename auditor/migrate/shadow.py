"""Run a migrated validator beside the one that works, without letting it write to the chain, and compare.

``rehearse`` asks the repository's tests. This asks the chain as it is today: the program reads it, scores real
miners and comes to its weights, and every request that would write something is refused on the way out
(``shadow_guard``). What it would have set is then held against the weights that the working validator, which
has the same hotkey, has on the chain.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import signal
import subprocess
import tempfile
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from .. import chain
from ..model import AuditError

WARNING = (
    "shadow runs this program with your wallet, on this computer. What it would write to the chain is stopped; "
    "everything else is not: files that it writes, services that it calls, requests to miners. Start it in a "
    "copy of the folder, with a copy of its state, and give it another port than the one that works."
)
NOT_OURS = 97  # how the guard says that it is not in place
_GUARD = Path(__file__).with_name("shadow_guard.py")
_ABOUT = (
    "import json, platform, sys; from importlib.metadata import version; "
    "print(json.dumps([version('bittensor'), platform.python_version()]))"
)
_BASE58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
_MECHANISM = 4096  # the weights of mechanism m of subnet n stand under m * 4096 + n
_GRACE = 30  # seconds that the program has to end by itself

Weights = dict[int, float]


@dataclass(frozen=True)
class Asked:
    """One time that the program asked for its weights to be set."""

    netuid: int
    mechid: int
    hotkey: str
    weights: Weights
    version_key: int | None
    endpoint: str


@dataclass(frozen=True)
class Compared:
    """The last weights of the copy, and those that its hotkey has on the chain."""

    asked: Asked
    times: int
    uid: int | None = None
    first: Weights = field(default_factory=dict)  # on the chain when the copy came to its first weights
    last: Weights = field(default_factory=dict)  # and at the end
    wanted_key: int | None = None
    problem: str = ""

    @property
    def shared(self) -> float | None:
        return overlap(self.asked.weights, self.last) if self.last else None

    @property
    def moved(self) -> float | None:
        """How far the working validator agrees with itself over the same time."""
        return overlap(self.first, self.last) if self.first and self.first != self.last else None

    @property
    def lost(self) -> bool:
        """The chain counts no weights that name a key below the subnet's."""
        return bool(self.wanted_key) and (self.asked.version_key or 0) < self.wanted_key


@dataclass(frozen=True)
class Shadow:
    program: str
    sdk: str
    python: str
    seconds: int
    ended: int | None  # its own exit code; None: we ended it
    refused: int
    compared: tuple[Compared, ...]
    unread: tuple[str, ...] = ()

    @property
    def verdict(self) -> str:
        if not self.compared:
            return "NO WEIGHTS"
        if any(one.lost for one in self.compared):
            return "WOULD NOT COUNT"
        return "COMPARED" if all(one.last for one in self.compared) else "NOT COMPARED"

    @property
    def exit_code(self) -> int:
        return 0 if self.verdict == "COMPARED" and not self.ended else 1

    def to_json(self) -> str:
        def one(it: Compared) -> dict:
            return {
                "netuid": it.asked.netuid,
                "mechanism": it.asked.mechid,
                "hotkey": it.asked.hotkey,
                "times": it.times,
                "version_key": it.asked.version_key,
                "version_key_wanted": it.wanted_key,
                "uid": it.uid,
                "shadow": it.asked.weights,
                "chain": it.last,
                "chain_at_first": it.first,
                "agreement": it.shared,
                "agreement_with_itself": it.moved,
                "problem": it.problem,
            }

        report = {
            "schema": "slra-migrate-shadow/1",
            "program": self.program,
            "bittensor": self.sdk,
            "python": self.python,
            "seconds": self.seconds,
            "program_exit_code": self.ended,
            "verdict": self.verdict,
            "exit_code": self.exit_code,
            "requests_refused": self.refused,
            "weights": [one(it) for it in self.compared],
            "unread": list(self.unread),
        }
        return json.dumps(report, indent=2, ensure_ascii=False) + "\n"

    def to_markdown(self) -> str:
        minutes = f"{self.seconds / 60:.1f}".removesuffix(".0")
        how = (
            "until it was stopped"
            if self.ended is None
            else f"and ended by itself with exit code {self.ended}"
        )
        lines = [
            "# Shadow run: the migrated program beside the one that works",
            "",
            f"`{chain.plain(self.program)}` ran for {minutes} minutes with bittensor {self.sdk} (Python {self.python}), "
            f"{how}.",
            "",
            f"**Result: {self.verdict}.** {self._meaning()}",
            "",
            f"Requests that would have written to the chain, all stopped: {self.refused}.",
            "",
        ]
        for one in self.compared:
            lines += self._one(one)
        if self.unread:
            lines += ["Weights that could not be written down:", ""]
            lines += [f"- {chain.plain(why)}" for why in dict.fromkeys(self.unread)] + [""]
        lines += [
            "This compares one run with one validator. Validators that ask miners at random, or at another time, differ",
            "for good reasons, so there is no mark here for enough: compare with how far the working one agrees with",
            "itself. The copy was told that its weights were refused, so what the program does after a success was not seen.",
        ]
        return "\n".join(lines) + "\n"

    def _meaning(self) -> str:
        return {
            "NO WEIGHTS": "The program never came to set weights through `set_weights` of the bittensor 10 client, so "
            "there is nothing to compare.",
            "WOULD NOT COUNT": "The chain would not count these weights: their version key is below the subnet's.",
            "NOT COMPARED": "The program came to its weights, but there are none on the chain to compare with.",
            "COMPARED": "The program came to its weights, and the chain has those of the same hotkey.",
        }[self.verdict]

    def _one(self, one: Compared) -> list[str]:
        asked = one.asked
        place = f"Subnet {asked.netuid}" + (f", mechanism {asked.mechid}" if asked.mechid else "")
        lines = [f"## {place}, hotkey `{chain.plain(asked.hotkey)}`", ""]
        lines += [
            f"It asked for its weights {one.times} time{'s' * (one.times != 1)}; these are the last.",
            "",
        ]
        if one.wanted_key is not None:
            sent = "none" if asked.version_key is None else asked.version_key
            lines += [f"Version key: it names {sent}, the subnet asks for {one.wanted_key}.", ""]
        if one.problem:
            return [*lines, f"Not compared: {one.problem}.", ""]
        lines += [f"**{one.shared:.1%} of the weight is the same**, neuron by neuron."]
        if one.moved is not None:
            lines += [
                f"The working validator agrees with its own weights from the beginning by {one.moved:.1%}."
            ]
        rows = sorted(
            asked.weights.keys() | one.last.keys(),
            key=lambda uid: -abs(asked.weights.get(uid, 0) - one.last.get(uid, 0)),
        )
        lines += ["", "| Neuron | On the chain | The copy |", "|---:|---:|---:|"]
        for uid in rows[:20]:
            lines.append(f"| {uid} | {one.last.get(uid, 0):.2%} | {asked.weights.get(uid, 0):.2%} |")
        if len(rows) > 20:
            lines += ["", f"The 20 largest differences of {len(rows)} neurons."]
        return [*lines, ""]


# ---- Weights


def shares(pairs: Sequence[tuple[int, float]]) -> Weights:
    """Weights as parts of their sum: only that counts on the chain."""
    total = sum(weight for _, weight in pairs if weight > 0)
    return {uid: weight / total for uid, weight in pairs if weight > 0} if total else {}


def overlap(one: Weights, two: Weights) -> float:
    return sum(min(weight, two.get(uid, 0.0)) for uid, weight in one.items())


def public_key(address: str) -> bytes:
    """The 32 bytes behind an address of the chain."""
    number = 0
    for letter in address:
        if letter not in _BASE58:
            raise AuditError("the hotkey is no address of this chain")
        number = number * 58 + _BASE58.index(letter)
    raw = number.to_bytes(35, "big") if number < 1 << 280 else b""
    if raw[-2:] != hashlib.blake2b(b"SS58PRE" + raw[:-2], digest_size=64).digest()[:2]:
        raise AuditError("the hotkey is no address of this chain")
    return raw[1:-2]


def on_chain(ask: chain.Ask, netuid: int, mechid: int, hotkey: str) -> tuple[int | None, Weights]:
    """The place of a hotkey in the subnet, and the weights that count for it now."""
    key = public_key(hotkey)
    place = chain.storage_key("Uids", netuid) + (hashlib.blake2b(key, digest_size=16).digest() + key).hex()
    found = ask("state_getStorage", [place])
    if found is None:
        return None, {}
    try:
        raw = bytes.fromhex(str(found).removeprefix("0x"))
        if len(raw) != 2:
            raise ValueError
        uid = int.from_bytes(raw, "little")
        value = ask(
            "state_getStorage", [chain.storage_key("Weights", mechid * _MECHANISM + netuid) + raw.hex()]
        )
        if value is None:
            return uid, {}
        data = bytes.fromhex(str(value).removeprefix("0x"))
        count, at = chain._compact(data, 0)
        if len(data) != at + 4 * count:
            raise ValueError
    except (ValueError, IndexError):
        raise chain.ChainError("the weights have another shape on this chain than this tool knows") from None
    pairs = [
        (int.from_bytes(data[i : i + 2], "little"), int.from_bytes(data[i + 2 : i + 4], "little"))
        for i in range(at, len(data), 4)
    ]
    return uid, shares(pairs)


# ---- The run


def read_record(path: Path) -> tuple[list[Asked], int, list[str], int]:
    """What the guard wrote down: weights, how many requests it stopped, what it could not read, and in how
    many processes it stood."""
    asked, refused, unread, guards = [], 0, [], 0
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    for line in lines:
        try:
            one = json.loads(line)
        except ValueError:
            continue  # a line that was cut off when the program ended
        guards += "guard" in one
        refused += "refused" in one
        if "unread" in one:
            unread.append(str(one["unread"]))
        if "weights" in one:
            asked.append(
                Asked(
                    one["netuid"],
                    one["mechid"],
                    one["hotkey"],
                    shares(list(zip(one["uids"], one["weights"]))),
                    one["version_key"],
                    one["endpoint"],
                )
            )
    return asked, refused, unread, guards


def guarded(record: Path, folder: Path) -> dict[str, str]:
    """The environment in which every Python loads the guard first."""
    shutil.copy(_GUARD, folder / "sitecustomize.py")
    paths = [str(folder), *filter(None, [os.environ.get("PYTHONPATH")])]
    return {**os.environ, "PYTHONPATH": os.pathsep.join(paths), "SLRA_SHADOW": str(record)}


def shadow_run(
    python: str,
    program: Sequence[str],
    minutes: float | None = None,
    record: Path | None = None,
    ask_of: Callable[[str], chain.Ask] = chain.node,
    pause: float = 1.0,
) -> Shadow:
    if os.name == "nt":
        raise AuditError("shadow needs Linux or macOS")
    if not program or program[0].startswith("-") and program[0] != "-m":
        raise AuditError(
            "after -- comes the program as python takes it: a script or -m MODULE, then its own options"
        )
    interpreter = shutil.which(python)
    if interpreter is None:
        raise AuditError(f"there is no Python at {python}")
    if record is not None and record.exists() and record.stat().st_size:
        raise AuditError(f"{record} is not empty: --record names a new file")
    with tempfile.TemporaryDirectory(prefix="slra-shadow-", ignore_cleanup_errors=True) as made:
        log = (record or Path(made, "record.jsonl")).absolute()
        env = guarded(log, Path(made))
        sdk, version = _about(interpreter, env, log)
        before = len(read_record(log)[0])
        started = time.monotonic()
        first: dict[tuple, Weights] = {}
        try:
            run = subprocess.Popen(
                [interpreter, *program], env=env, stdin=subprocess.DEVNULL, start_new_session=True
            )
        except OSError as error:
            raise AuditError(f"cannot run {interpreter}: {error.strerror or error}") from error
        try:
            while run.poll() is None:
                if minutes is not None and time.monotonic() - started > minutes * 60:
                    break
                for one in read_record(log)[0][before:]:
                    if _whose(one) not in first:
                        first[_whose(one)] = _look(one, ask_of)[1]
                time.sleep(pause)
        except KeyboardInterrupt:
            pass
        finally:
            ended = run.poll()
            _stop(run)
        if ended == NOT_OURS:
            raise AuditError("the program was not started: the guard was not in place")
        seconds = round(time.monotonic() - started)
        asked, refused, unread, _ = read_record(log)
    times = {whose: [one for one in asked if _whose(one) == whose] for whose in map(_whose, asked)}
    compared = tuple(_compare(them, first.get(whose, {}), ask_of) for whose, them in times.items())
    return Shadow(" ".join(program), sdk, version, seconds, ended, refused, compared, tuple(unread))


def _about(python: str, env: dict[str, str], log: Path) -> tuple[str, str]:
    """Which SDK this Python has; and nothing runs in it unless the guard stands there."""
    done = subprocess.run([python, "-c", _ABOUT], env=env, capture_output=True, text=True, timeout=120)
    if done.returncode == NOT_OURS or not read_record(log)[3]:
        said = done.stderr.strip().splitlines()[-1:] or ["Python did not load it"]
        raise AuditError(f"the guard is not in place, so nothing was started: {chain.plain(said[0])}")
    try:
        sdk, version = json.loads(done.stdout.splitlines()[-1])
    except (ValueError, IndexError):
        raise AuditError(
            f"{python} has no bittensor: --python names the one that the program needs"
        ) from None
    return sdk, version


def _stop(run: subprocess.Popen) -> None:
    """End it as Ctrl-C would, and after a while whatever is left of it."""
    for how, patience in ((signal.SIGINT, _GRACE), (signal.SIGKILL, 5)):
        try:
            os.killpg(run.pid, how)
        except (ProcessLookupError, PermissionError):
            break
        try:
            run.wait(patience)
        except subprocess.TimeoutExpired:
            continue
    run.wait()


def _whose(one: Asked) -> tuple[int, int, str]:
    return one.netuid, one.mechid, one.hotkey


def _look(one: Asked, ask_of: Callable[[str], chain.Ask]) -> tuple[int | None, Weights, str]:
    try:
        uid, weights = on_chain(ask_of(one.endpoint), one.netuid, one.mechid, one.hotkey)
    except AuditError as error:
        return None, {}, str(error)
    if uid is None:
        return None, {}, "the hotkey is not registered in this subnet"
    return uid, weights, "" if weights else "the hotkey has no weights on the chain"


def _compare(them: list[Asked], first: Weights, ask_of: Callable[[str], chain.Ask]) -> Compared:
    one = them[-1]
    uid, last, problem = _look(one, ask_of)
    try:
        wanted = chain.read_subnet(ask_of(one.endpoint), one.netuid, one.endpoint).version_key
    except AuditError:
        wanted = None
    return Compared(one, len(them), uid, first, last, wanted, problem)
