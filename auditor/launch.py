"""The launch board: what the code does, held against what the chain asks of this very subnet today.

The audit reads files, the chain gives the subnet's settings at one block. Neither alone can say that a validator's
weights will be dropped; both together can. Nothing is run and nothing is sent.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, replace
from pathlib import Path

from auditor import scores
from auditor.audit import run_audit
from auditor.chain import BLOCK_SECONDS, KNOWN_RUNTIME, RAO, Ask, ChainError, Subnet, node, plain, read_subnet
from auditor.files import Repo, load_repo, read_text
from auditor.migrate.adapted import own_code
from auditor.migrate.scan import ScanResult, scan_repo
from auditor.model import AuditError, Report
from auditor.sent import CHAIN, LEFT_OUT, Sent, sent_keys
from auditor.update.rewards import part, shared, words

STOP, LOOK, OPEN, OK = "stop", "look", "not checked", "ok"
_ORDER = (STOP, LOOK, OPEN, OK)
NO_GO, GO_LOOK, GO = "NO-GO", "LOOK FIRST", "GO"
_TITLES = {
    STOP: "Stops the launch",
    LOOK: "Look at these first",
    OPEN: "Not checked",
    OK: "Holds",
}
_VERDICTS = {
    NO_GO: "something here stops the launch, or lets it fail without an error.",
    GO_LOOK: "nothing found that stops the launch, and some points need a person.",
    GO: "nothing found that speaks against the launch.",
}
_LIMITS = (
    "The code was read and not run, and the chain was only asked. A GO means that nothing was found, not that the "
    "subnet works."
)
_GITHUB = re.compile(r"(?i)github\.com[/:](?!orgs/)([\w.-]+)/([\w.-]+?)(?:\.git)?(?:[/#?\s]|$)")
_ORIGIN = re.compile(r"""^\s*\[remote "origin"\]\s*$(?:\n(?!\s*\[).*)*?\n\s*url\s*=\s*(\S+)""", re.M)


@dataclass(frozen=True)
class Point:
    """One question about the launch: what the code says, what the chain says, and what to do."""

    id: str
    state: str
    title: str
    detail: str
    path: str = ""
    line: int = 0
    next: str = ""


@dataclass(frozen=True)
class Board:
    target: str
    subnet: Subnet
    points: tuple[Point, ...]
    audit: Report

    @property
    def verdict(self) -> str:
        states = {one.state for one in self.points}
        return NO_GO if STOP in states else GO if states <= {OK} else GO_LOOK

    @property
    def exit_code(self) -> int:
        """2 when something stops the launch, 1 when the audit's score is below the threshold, else 0."""
        return 2 if self.verdict == NO_GO else self.audit.exit_code


def launch_board(
    path: str | Path,
    netuid: int,
    *,
    network: str = "finney",
    ask: Ask | None = None,
    target: str | None = None,
    **audit: object,
) -> Board:
    """Read the subnet from the chain and the repository from its folder, and hold one against the other."""
    subnet = look(ask or node(network), netuid, network)
    return join(path, subnet, target=target, **audit)


def look(ask: Ask, netuid: int, network: str = "finney") -> Subnet:
    """The subnet's settings, and who decides what its miners are paid."""
    subnet = read_subnet(ask, netuid, network)
    if not subnet.exists:
        return subnet
    try:
        return replace(subnet, pay=scores.brief(scores.read(ask, netuid, network)))
    except ChainError:  # the settings were read, so the rest of the board holds
        return subnet


def join(path: str | Path, subnet: Subnet, *, target: str | None = None, **audit: object) -> Board:
    report = run_audit(path, **audit)
    return board_of(report, scan_repo(Path(report.target)), subnet, target=target, folder=str(path))


def board_of(
    report: Report, found: ScanResult, subnet: Subnet, *, target: str | None, folder: str = ""
) -> Board:
    """The same from an audit and a scan that are there already; ``target`` is an address, where there is one."""
    root, named = Path(report.target), target or folder
    points = [*_on_the_chain(subnet)]
    if subnet.exists:
        own = own_code(load_repo(root), unchanged_only=True)
        sent = sent_keys(Repo(own.root, own.files, any_newline=True))
        points += [
            *_weights(subnet, sent),
            *_mechanisms(subnet, sent),
            _identity(subnet, _address(root, target)),
        ]
    points += [_audited(report), _package(found, subnet, named)]
    points.sort(key=lambda one: _ORDER.index(one.state))
    return Board(named, subnet, tuple(points), replace(report, target=named))


def repository_of(subnet: Subnet) -> str:
    """The address on GitHub that the subnet's owner wrote on the chain."""
    if not subnet.exists:
        raise AuditError(f"there is no subnet {subnet.netuid} on {subnet.network}")
    slug = _slug(subnet.repository)
    if not slug:
        raise AuditError(
            f"the chain names no repository on GitHub for subnet {subnet.netuid}: give its path or address"
        )
    return f"https://github.com/{slug}"


# --------------------------------------------------------------------------
# the chain alone
# --------------------------------------------------------------------------


def _on_the_chain(subnet: Subnet) -> list[Point]:
    if not subnet.exists:
        return [
            Point(
                "exists",
                STOP,
                f"There is no subnet {subnet.netuid} on {subnet.network}",
                "The chain knows no subnet with this number, so nothing about it could be compared.",
                next="Check the number and the network (--network test for the test network).",
            )
        ]
    points = []
    if subnet.started_at is None:
        points.append(
            Point(
                "started",
                LOOK,
                "The subnet is not started yet",
                "It is registered, and no emission flows until its owner makes the start call.",
                next="When everything else holds, the owner sends the chain's start_call.",
            )
        )
    elif not subnet.emission:
        points.append(
            Point(
                "started",
                LOOK,
                "The subnet is started, and the chain adds nothing to its pool",
                "The chain says SubnetEmissionEnabled = false: no TAO and no alpha go into the subnet's pool. Miners and "
                "validators are still paid in its alpha.",
            )
        )
    else:
        points.append(
            Point("started", OK, "The subnet is started", f"First emission at block {subnet.started_at:,}.")
        )
    points += [*_split(subnet), _pay(subnet)]
    places = f"{subnet.neurons} of {subnet.places} places are taken"
    if not subnet.registration:
        points.append(
            Point(
                "registration",
                LOOK,
                "Nobody can register",
                f"The chain says NetworkRegistrationAllowed = false; {places}.",
            )
        )
    else:
        full = subnet.neurons >= subnet.places
        points.append(
            Point(
                "registration",
                OK,
                "Registration is open",
                f"{places}, and a new one costs {_tao(subnet.price)}."
                + (" It replaces the neuron with the lowest pruning score." if full else "")
                + f" A new neuron is safe for {_time(subnet.immunity)}.",
            )
        )
    return points


def _split(subnet: Subnet) -> list[Point]:
    """What the owner has burned or recycled before anybody gets a part: no weight changes that."""
    if subnet.split is None:
        return []
    of = shared(subnet.split)
    gone = [
        f"{part(share)} {kind}"
        for kind, share in (("burned", of.burned), ("recycled", of.recycled))
        if share >= 0.005
    ]
    if of.miners < 0.005:
        title, more = (
            "The subnet's split of all rewards gives the miners nothing",
            " So it is whatever weights the validators set.",
        )
    elif gone:
        title, more = (
            f"{' and '.join(gone)} before anybody gets a part".replace(" %", " % of all rewards are", 1),
            "",
        )
    else:
        return []
    return [
        Point(
            "rewards",
            LOOK,
            title,
            f"Of all rewards: {words(of)}.{more}",
            next="If that is not meant, the owner sets another split on the chain (`btcli subnets emission`).",
        )
    ]


def _pay(subnet: Subnet) -> Point:
    """Who decides what the miners are paid, whatever their scores in the code are."""
    told, more = (
        subnet.pay,
        f"`validators {subnet.netuid}` shows who scores, and what somebody new would need.",
    )
    if told is None:
        return Point(
            "pay",
            OPEN,
            "Who decides what the miners are paid was not read",
            "The node gave no answer about it.",
            next=more,
        )
    detail = " ".join(one for one in (told["said"], told["owner"]) if one)
    if told["as_the_chain"] is False:
        return Point(
            "pay",
            OPEN,
            "Who decides what the miners are paid could not be worked out",
            "What this tool works out from the validators' scores is not what the chain wrote down.",
            next=more,
        )
    if told["who"] == "none":
        return Point("pay", LOOK, "No validator's score counts yet", detail, next=more)
    if told["who"] == "several":
        return Point("pay", OK, "No account decides alone what the miners are paid", detail)
    if told["who"] == "owner":
        if (told["otherwise"] or 0) < scores.OTHERWISE:
            return Point("pay", OK, "The owner's validator decides what the miners are paid", detail)
        ask = "Ask the others whether they run your current validator."
        return Point(
            "pay", LOOK, "The other validators would pay the miners differently", detail, next=f"{ask} {more}"
        )
    first = (
        "Let the owner's validator score, if the owner is to decide. " if told["owner_would_decide"] else ""
    )
    title = "Another account than the owner's decides what the miners are paid"
    return Point("pay", LOOK, title, detail, next=first + more)


# --------------------------------------------------------------------------
# the code against the chain
# --------------------------------------------------------------------------


def _weights(subnet: Subnet, sent: tuple[Sent, ...]) -> list[Point]:
    asked = subnet.version_key
    if not asked:
        return [
            Point("version-key", OK, "Any version key is accepted", "The subnet's WeightsVersionKey is 0.")
        ]
    if not sent:
        return [
            Point(
                "version-key",
                OPEN,
                f"The subnet asks for weights with version key {asked:,} or higher",
                "No call that sets weights was found in the Python code of this repository, so what its "
                "validator sends is not known.",
            )
        ]
    points, good = [], []
    for one in sent:
        if one.kind == CHAIN or (one.key is not None and one.key >= asked):
            good.append(one)
        else:
            points.append(_key_point(subnet, one))
    if points:
        return points
    one = good[0]
    said = "asks the chain for the key" if one.kind == CHAIN else f"sends {one.key:,}{_whose(one)}"
    if one.settings:
        said += f", unless the setting {', '.join(one.settings)} changes it"
    points.append(
        Point(
            "version-key",
            OK,
            "The chain accepts the validator's version key",
            f"The subnet asks for {asked:,} or higher, and the code {said}.",
            one.path,
            one.line,
        )
    )
    left_out = next((one for one in good if one.kind == LEFT_OUT), None)
    if left_out:
        points.append(
            Point(
                "version-key-11",
                LOOK,
                "On bittensor 11 this validator's weights would be refused",
                f"The call names no version_key. bittensor 10 fills in its own version ({left_out.key:,}), "
                f"bittensor 11 sends 0, and the subnet asks for {asked:,} or higher.",
                left_out.path,
                left_out.line,
                f"Pass version_key={asked}, or read it from the chain, before you change the package. "
                "The adapter of `migrate apply --adapter` goes on sending bittensor 10's value.",
            )
        )
    return points


def _key_point(subnet: Subnet, one: Sent) -> Point:
    asked = subnet.version_key
    if one.key is None:
        what = f"`version_key={one.code}`" if one.code else "a call whose arguments are not written out"
        return Point(
            "version-key",
            LOOK,
            f"Check that the validator sends version key {asked:,} or higher",
            f"The value cannot be told from the code: {what}. {_what_happens(subnet)}",
            one.path,
            one.line,
        )
    if one.settings:
        names = ", ".join(one.settings)
        return Point(
            "version-key",
            LOOK,
            f"Check the setting {names}",
            f"It decides the validator's version key. Without it the code sends {one.key:,}, and the subnet asks "
            f"for {asked:,} or higher. {_what_happens(subnet)}",
            one.path,
            one.line,
        )
    return Point(
        "version-key",
        STOP,
        "The chain will not count this validator's weights",
        f"The code sends version key {one.key:,}{_whose(one)}, and the subnet asks for {asked:,} or higher. "
        f"{_what_happens(subnet)}",
        one.path,
        one.line,
        f"Raise the validator's version to at least {asked:,}, or, if you own the subnet, lower "
        "WeightsVersionKey.",
    )


def _whose(one: Sent) -> str:
    if one.kind != LEFT_OUT:
        return f" (`{one.code}`)" if one.code and one.code != str(one.key) else ""
    return " (none is named, so bittensor " + ("11" if one.key == 0 else "10") + " fills in its own)"


def _what_happens(subnet: Subnet) -> str:
    if subnet.commit_reveal:
        return (
            "With a lower key nobody is told: this subnet takes weights by commit and reveal, the commit succeeds, "
            "and the weights are dropped when they are revealed."
        )
    return "With a lower key the chain refuses the weights (IncorrectWeightVersionKey)."


def _mechanisms(subnet: Subnet, sent: tuple[Sent, ...]) -> list[Point]:
    named = {one.mechanism for one in sent if one.mechanism is not None}
    beyond = next(
        (one for one in sent if one.mechanism is not None and one.mechanism >= subnet.mechanisms), None
    )
    count = f"{subnet.mechanisms} mechanism{'s' * (subnet.mechanisms != 1)}"
    if beyond:
        return [
            Point(
                "mechanism",
                STOP,
                f"The code sets weights for mechanism {beyond.mechanism}, which is not there",
                f"The subnet has {count}, counted from 0.",
                beyond.path,
                beyond.line,
            )
        ]
    if subnet.mechanisms > 1 and sent and all(one.mechanism is not None for one in sent):
        left = [str(one) for one in range(subnet.mechanisms) if one not in named]
        if left:
            return [
                Point(
                    "mechanism",
                    LOOK,
                    f"No weights were found for mechanism {', '.join(left)}",
                    f"The subnet has {count}, and the calls in this repository set weights only for "
                    f"{', '.join(str(one) for one in sorted(named))}.",
                    sent[0].path,
                    sent[0].line,
                )
            ]
    return []


def _address(root: Path, target: str | None) -> str:
    """owner/name on GitHub of the repository that is checked, or nothing."""
    where = target if target and _GITHUB.search(target) else ""
    if not where:
        found = _ORIGIN.search(read_text(root / ".git" / "config") or "")
        where = found[1] if found else ""
    return _slug(where)


def _slug(address: str) -> str:
    found = _GITHUB.search(address)
    return f"{found[1]}/{found[2]}".lower() if found else ""


def _identity(subnet: Subnet, here: str) -> Point:
    if not subnet.repository:
        return Point(
            "identity",
            LOOK,
            "The chain names no repository for this subnet",
            "Miners and explorers find the code through the subnet's identity.",
            next="The owner writes the address into the subnet's identity (set_subnet_identity).",
        )
    there = _slug(subnet.repository)
    if here and there != here:
        return Point(
            "identity",
            LOOK,
            "The chain names another repository",
            f"The subnet's identity says {subnet.repository}, and this is {plain(here)}. A renamed repository, "
            "or one that holds a part of the subnet, is fine.",
        )
    if not here:
        return Point(
            "identity", OK, "The chain names a repository", f"The subnet's identity says {subnet.repository}."
        )
    return Point("identity", OK, "The chain names this repository", subnet.repository)


# --------------------------------------------------------------------------
# the code alone
# --------------------------------------------------------------------------


def _audited(report: Report) -> Point:
    score = f"{report.percent:.2f} of 100, and {report.threshold:g} passes"
    if report.hard_fail:
        return Point(
            "audit",
            STOP,
            "The audit of the code is a hard fail",
            " ".join(report.hard_fail_reasons),
            next="The audit alone shows every check.",
        )
    if report.exit_code:
        return Point(
            "audit",
            LOOK,
            "The audit of the code is below its pass mark",
            f"{score}.",
            next="The audit alone shows every check.",
        )
    return Point("audit", OK, "The audit of the code passes", f"{score}.")


def _package(found: ScanResult, subnet: Subnet, target: str) -> Point:
    count = len(found.findings)
    nodes = _announced(subnet)
    if not count:
        return Point(
            "package", OK, f"Nothing breaks with bittensor {found.sdk_to}, as far as the code shows", nodes
        )
    first = found.findings[0]
    return Point(
        "package",
        LOOK,
        f"The code needs bittensor 10: {count:,} place{'s' * (count > 1)} "
        f"break{'s' * (count == 1)} with {found.sdk_to}",
        f"10.5.0 of June 2026 is the last release of that line. {nodes}".rstrip(),
        first.path,
        first.line,
        f"`migrate apply {target} --adapter` shows the patch that keeps this code.",
    )


def _announced(subnet: Subnet) -> str:
    """Which package the neurons say they run; many write a number of their own, or none."""
    old = sum(count for version, count in subnet.announced if 5_000_000 <= version < 11_000_000)
    every = sum(count for _version, count in subnet.announced)
    if not old:
        return ""
    return f"Of the {every} neurons that announce an address there, {old} were served with bittensor 10 or older."


# --------------------------------------------------------------------------
# as text
# --------------------------------------------------------------------------


def _tao(rao: int) -> str:
    return f"{rao / RAO:.4f}".rstrip("0").rstrip(".") + " TAO"


def _time(blocks: int) -> str:
    minutes = blocks * BLOCK_SECONDS / 60
    count, unit = (minutes / 60, "hour") if minutes >= 90 else (minutes, "minute")
    return f"{blocks:,} blocks (about {count:.0f} {unit}{'s' * (round(count) != 1)})"


def to_dict(board: Board) -> dict:
    return {
        "schema": "slra-launch/1",
        "target": board.target,
        "verdict": board.verdict,
        "exit_code": board.exit_code,
        "points": [
            {key: getattr(one, key) for key in ("id", "state", "title", "detail", "path", "line", "next")}
            for one in board.points
        ],
        "subnet": board.subnet.to_dict(),
        "settings": [{"name": name, "value": value} for name, value in _facts(board.subnet)],
        "audit": {
            "percent": board.audit.percent,
            "threshold": board.audit.threshold,
            "hard_fail": board.audit.hard_fail,
            "exit_code": board.audit.exit_code,
        },
        "note": _LIMITS,
    }


def to_json(board: Board) -> str:
    return json.dumps(to_dict(board), indent=2, ensure_ascii=False)


def to_markdown(board: Board) -> str:
    subnet = board.subnet
    name = f" ({subnet.name})" if subnet.name else ""
    lines = [
        f"# Subnet {subnet.netuid}{name}: {board.verdict}",
        "",
        f"{board.verdict}: {_VERDICTS[board.verdict]}",
        "",
        f"- Code: `{board.target}`",
        f"- Chain: {subnet.network}, block {subnet.block:,}, runtime {subnet.runtime}",
    ]
    if subnet.runtime > KNOWN_RUNTIME:
        lines.append(
            f"- This version of the tool was checked against runtime {KNOWN_RUNTIME}. Every value read had "
            "the expected length; what the newer runtime does with them was not checked."
        )
    lines.append(f"- {_LIMITS}")
    for state in _ORDER:
        some = [one for one in board.points if one.state == state]
        if some:
            lines += ["", f"## {_TITLES[state]}", ""]
        for one in some:
            where = f" `{one.path}:{one.line}`" if one.path else ""
            lines.append(f"- **{one.title}**{where}" + (f"  \n  {one.detail}" if one.detail else ""))
            if one.next:
                lines[-1] += f"  \n  Next: {one.next}"
    if subnet.exists:
        lines += ["", "## What the chain says", "", "| Setting | Value |", "|---|---|"]
        lines += [f"| {what} | {value} |" for what, value in _facts(subnet)]
        more = "shows all its settings in plain words, beside how the other subnets have them."
        lines += ["", f"`rules {subnet.netuid}` {more}"]
    return "\n".join(lines) + "\n"


def _facts(subnet: Subnet) -> list[tuple[str, str]]:
    way = f"commit and reveal, revealed after {subnet.reveal_epochs} epoch{'s' * (subnet.reveal_epochs != 1)}"
    return [
        ("Version key of weights", f"{subnet.version_key:,} or higher" if subnet.version_key else "any"),
        ("Weights go in by", way if subnet.commit_reveal else "a plain call"),
        ("A validator may set weights every", _time(subnet.rate_limit)),
        ("Tempo", _time(subnet.tempo)),
        ("Fewest weights in one call", f"{subnet.min_weights:,}"),
        ("Mechanisms", str(subnet.mechanisms)),
        *([("Split of all rewards", words(shared(subnet.split)))] if subnet.split else []),
        (
            "Of the miners' part, held back at the last payout",
            f"{part(subnet.withheld)}{', ' + ('recycled' if subnet.recycles else 'burned') if subnet.withheld > 0 else ''}",
        ),
        ("Neurons", f"{subnet.neurons:,} of {subnet.places:,}"),
        ("Registration", f"{'open' if subnet.registration else 'closed'}, {_tao(subnet.price)}"),
        ("Immunity of a new neuron", _time(subnet.immunity)),
    ]
