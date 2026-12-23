"""Scaffold the bittensor 11.3 replacement of a bittensor 10 Synapse protocol.

bittensor 11.3 has no Synapse, axon or dendrite: a miner serves its own HTTP
endpoint and every request carries a btauth/1 signature (``bittensor.http_auth``).
For each protocol module ``<dir>/<stem>.py`` this writes, beside it:

- ``<stem>_v11.py``: a pydantic request model (the fields the validator fills)
  and a response model (the fields the miner fills) per Synapse;
- ``<stem>_v11_server.py``: a FastAPI router whose routes read the raw body,
  verify its signature, check the caller, and only then parse it and call the
  miner's handler;
- ``<stem>_v11_client.py``: functions that sign each request body for its
  receiving miner and send it.

Only what the copied fields need is copied from the protocol module (imports,
type aliases, small module-level classes). Nothing is silently dropped: each
Synapse method, unsure field side, type that cannot be copied, and old
forward/blacklist/priority function or dendrite call becomes a ``ScaffoldTask``.
The generated code is compiled and scanned by ``plan_scaffold``, never run.
"""

from __future__ import annotations

import ast
import builtins
import keyword
import posixpath
import re
import textwrap
import warnings
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

from auditor.files import Repo, load_repo
from auditor.secrets import safe_snippet

from .adapted import own_code
from .integrity import CREATE_APP, ROUTER_RETURN, ROUTER_SETUP, ROUTER_SIGNATURE, check_scaffold, route_source
from .scan import Sdk, scan_source
from .synapses import FieldInfo, Protocol, SynapseInfo, find_protocol

MARKER = "slra-scaffold/2"
DEFAULT_TIMEOUT = "12.0"  # bittensor 10's dendrite default, in seconds
_BUILTINS = frozenset(dir(builtins))


@dataclass(frozen=True)
class ScaffoldTask:
    kind: str
    path: str
    line: int
    message: str
    source: str | None = None  # the protocol module whose scaffold the task belongs to
    synapse: str | None = None  # the Synapse it is about
    route: str | None = None  # its route (Handlers method, query_<route>) when it has one


@dataclass(frozen=True)
class GeneratedFile:
    path: str
    kind: str  # models | server | client
    source: str  # the protocol module it replaces
    text: str


@dataclass(frozen=True)
class ScaffoldResult:
    files: tuple[GeneratedFile, ...]  # offered: each passed its self-check, none exists yet
    tasks: tuple[ScaffoldTask, ...]
    existing: tuple[str, ...]  # generated paths that already exist: never overwritten
    withheld: tuple[tuple[str, str], ...]  # (path, why it is not offered)


def plan_scaffold(
    root: Path, sdk: Sdk, *, repo: Repo | None = None, protocol: Protocol | None = None
) -> ScaffoldResult:
    """The scaffold of every served Synapse in ``root``, each file proven before it is offered.

    A file is offered only if it compiles, scans against bittensor 11.3 with no
    finding and no unchecked reference, and (server and client) passes the
    integrity check. When one file of a protocol module fails, its siblings are
    withheld with it: they import each other. Nothing is written. ``repo`` and
    ``protocol``, when the caller already has them, must be ``root``'s.
    """
    if repo is None:
        repo = own_code(load_repo(root))
    groups, tasks = select_synapses(protocol if protocol is not None else find_protocol(repo, sdk))
    files: list[GeneratedFile] = []
    existing: list[str] = []
    withheld: list[tuple[str, str]] = []
    owners: dict[str, list[str]] = {}
    for protocol_path in sorted(groups):
        for path in output_paths(protocol_path).values():
            owners.setdefault(path, []).append(protocol_path)
    for protocol_path in sorted(groups):
        synapses = groups[protocol_path]
        shared = {path: others for path, others in owners.items() if protocol_path in others and len(others) > 1}
        if shared:
            others = sorted({o for owner_list in shared.values() for o in owner_list})
            taken = {w for w, _reason in withheld}
            withheld += [(p, f"also the output path of {', '.join(o for o in owners[p] if o != protocol_path)}")
                         for p in output_paths(protocol_path).values() if p not in taken]
            tasks.append(ScaffoldTask(
                "conflict", protocol_path, synapses[0].line,
                f"{', '.join(sorted(shared))} would be generated for each of {' and '.join(others)}, so none "
                "of them gets a scaffold: "
                "rename one of the modules, or write the scaffold by hand.",
                source=protocol_path,
            ))
            continue
        needed = {protocol_path} | {f.path for s in synapses for f in s.fields}
        needed |= {s.config[1] for s in synapses if s.config is not None}
        sources = {path: repo.text(Path(path)) or "" for path in needed}
        package = (root / posixpath.dirname(protocol_path) / "__init__.py").is_file()
        models, model_tasks = models_module(protocol_path, sources, synapses)
        server, server_tasks = server_module(protocol_path, synapses, package=package)
        client, client_tasks = client_module(protocol_path, synapses, package=package)
        tasks += [*model_tasks, *server_tasks, *client_tasks]
        group = []
        for generated in (models, server, client):
            if (root / generated.path).exists() or (root / generated.path).is_symlink():
                existing.append(generated.path)
            else:
                group.append(generated)
        failures = [(g.path, reason) for g in group if (reason := self_check(sdk, g)) is not None]
        if not failures:
            files += group
            continue
        first = failures[0][0]
        reasons = dict(failures)
        for generated in group:
            withheld.append((generated.path, reasons.get(generated.path) or f"withheld with {first}, which it imports or is imported by"))
        for path, reason in failures:
            tasks.append(ScaffoldTask(
                "self-check", protocol_path, synapses[0].line,
                f"{path} was not generated: it failed its self-check ({reason}). Write it by hand "
                "following the other scaffold files, or report this.",
                source=protocol_path,
            ))
    tasks.sort(key=lambda t: (t.path, t.line, t.kind))
    return ScaffoldResult(tuple(files), tuple(tasks), tuple(existing), tuple(withheld))


def self_check(sdk: Sdk, generated: GeneratedFile) -> str | None:
    """Why ``generated`` may not be offered, or None."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            compile(generated.text, generated.path, "exec", dont_inherit=True)
    except SyntaxError as error:
        return f"does not compile, line {error.lineno}: {safe_snippet(str(error.msg))}"
    scan = scan_source(sdk, generated.path, generated.text)
    if scan.problem is not None:
        return f"cannot be scanned: {scan.problem.message}"
    if scan.findings:
        finding = scan.findings[0]
        return f"{finding.rule} at line {finding.line}: {finding.message}"
    if scan.unchecked:
        item = scan.unchecked[0]
        return f"unchecked reference at line {item.line}: {item.message}"
    problems = check_scaffold(generated.path, generated.text)
    if problems:
        return f"integrity, line {problems[0].line}: {problems[0].message}"
    return None


def snake(name: str) -> str:
    """``GetMinerIndex`` -> ``get_miner_index``; ``HTTPQuery`` -> ``http_query``."""
    text = re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", "_", name).lower()
    return f"{text}_" if keyword.iskeyword(text) else text


def output_paths(protocol_path: str) -> dict[str, str]:
    """Where the three files for ``<dir>/<stem>.py`` go (``<dir>/<stem>_v11*.py``)."""
    folder, name = posixpath.split(protocol_path)
    stem = name[:-3] if name.endswith(".py") else name
    if stem == "__init__":
        stem = posixpath.basename(folder) or "protocol"
    base = posixpath.join(folder, f"{stem}_v11")
    return {"models": f"{base}.py", "server": f"{base}_server.py", "client": f"{base}_client.py"}


def _marker(kind: str, source: str) -> str:
    return f"# {MARKER} {kind} from {source.replace(chr(10), ' ')}\n"


# --------------------------------------------------------------------------
# the models module
# --------------------------------------------------------------------------


def models_module(
    protocol_path: str, sources: Mapping[str, str], synapses: list[SynapseInfo]
) -> tuple[GeneratedFile, list[ScaffoldTask]]:
    """The request/response models for ``synapses`` (all defined in ``protocol_path``).

    ``sources`` holds the text of the protocol module and of every module a
    field or ``model_config`` of these Synapses comes from.
    """
    folder = posixpath.dirname(protocol_path)
    synapse_names = {s.name for s in synapses}
    copiers: dict[str, _Copier] = {}

    def copier(path: str) -> _Copier:
        if path not in copiers:
            copiers[path] = _Copier(sources[path], local=posixpath.dirname(path) == folder, synapses=synapse_names)
        return copiers[path]

    tasks: list[ScaffoldTask] = []
    blocks: list[str] = []
    uses_typing = False
    for synapse, route in route_names(synapses):
        about = {"source": protocol_path, "synapse": synapse.name, "route": route}
        where = f"{synapse.path}:{synapse.line}"
        config = None
        if synapse.config is not None:
            source, path, line = synapse.config
            reason = copier(path).take(_names_in_statement(source))
            if reason is None:
                config = source
            else:
                tasks.append(ScaffoldTask("unresolved-name", path, line,
                                          f"{synapse.name}.model_config was not copied: {reason}.", **about))
        request: list[str] = []
        response: list[str] = []
        for item in synapse.fields:
            line, bad = _field_line(item, copier(item.path))
            if bad is not None:
                uses_typing = True
                kind, reason = bad
                tasks.append(ScaffoldTask(kind, item.path, item.line,
                                          f"{synapse.name}.{item.name} is typed typing.Any: {reason}.", **about))
            sides = synapse.sides.get(item.name, frozenset())
            if not sides:
                tasks.append(ScaffoldTask(
                    "field-side", item.path, item.line,
                    f"Could not tell which side fills {synapse.name}.{item.name}; it is in "
                    f"{synapse.name}Request. Move it to {synapse.name}Response if the miner fills it.",
                    **about,
                ))
            if not sides or "request" in sides:
                request.append(line)
            if "response" in sides:
                response.append(line)
        for path, line, what in synapse.dropped:
            tasks.append(ScaffoldTask(
                "dropped", path, line,
                f"{what} of {synapse.name} is not carried into {output_paths(protocol_path)['models']}: copy "
                f"what it adds (fields, settings) into {synapse.name}Request or {synapse.name}Response by hand.",
                **about,
            ))
        blocks.append(_model(f"{synapse.name}Request", f"What the validator sends (bittensor 10: {synapse.name}, {where}).", config, request))
        blocks.append(_model(f"{synapse.name}Response", f"What the miner returns (bittensor 10: {synapse.name}, {where}).", config, response))
        tasks.extend(_method_tasks(synapse, about))
    if len(synapses) == 1:
        name = synapses[0].name
        exchange = f"For {name}, the validator sends a {name}Request and the miner answers with a {name}Response"
    else:
        names = ", ".join(s.name for s in synapses)
        exchange = f"For each of {names}, the validator sends a <Name>Request and the miner answers with a <Name>Response"
    header = [
        _marker("models", protocol_path),
        f'"""Request and response models replacing the bittensor 10 Synapse classes in {_doc(protocol_path)}.\n',
        "\n",
        *(f"{line}\n" for line in textwrap.wrap(
            f"bittensor 11.3 has no Synapse. {exchange}, as JSON bodies signed "
            "with bittensor.http_auth (see the _server and _client modules beside this one). "
            "Generated by `python3 -m auditor migrate apply --scaffold`; check each model "
            "against the scaffold tasks in its report.", width=88, break_on_hyphens=False,
        )),
        '"""\n',
    ]
    future = [line for c in copiers.values() for line in c.future_lines()]
    own = ["import pydantic"] + (["import typing"] if uses_typing else [])
    copied_imports = [line for c in copiers.values() for line in c.import_lines() if line not in own]
    statements = [block for c in copiers.values() for block in c.statement_blocks()]
    parts = header
    if future:
        parts += ["\n", *(f"{line}\n" for line in dict.fromkeys(future))]
    parts += ["\n", *(f"{line}\n" for line in own)]
    if copied_imports:
        parts += [*(f"{line}\n" for line in dict.fromkeys(copied_imports))]
    for block in dict.fromkeys(statements):
        parts += ["\n\n", block.rstrip("\n") + "\n"]
    for block in blocks:
        parts += ["\n\n", block]
    path = output_paths(protocol_path)["models"]
    return GeneratedFile(path, "models", protocol_path, "".join(parts)), tasks


def _field_line(item: FieldInfo, copier: _Copier) -> tuple[str, tuple[str, str] | None]:
    names = _names_in_expression(item.annotation, annotation=True)
    if item.default is not None:
        names |= _names_in_expression(item.default)
    reason = copier.take(names)
    if reason is None:
        text = f"    {item.name}: {item.annotation}"
        return (text + (f" = {item.default}" if item.default is not None else "")), None
    kind = "bittensor-type" if ("bittensor" in reason or "Synapse" in reason) else "unresolved-name"
    note = f"    # TODO(slra): was `{item.annotation.splitlines()[0]}`; {reason}\n"
    return note + f"    {item.name}: typing.Any" + ("" if item.required else " = None"), (
        kind, f"{item.annotation.splitlines()[0]} ({reason})"
    )


def _model(name: str, doc: str, config: str | None, lines: list[str]) -> str:
    body = [f'    """{doc}"""\n']
    if config is not None:
        body += ["\n", f"    {config.strip()}\n"]
    if lines:
        body += ["\n", *(f"{line}\n" for line in lines)]
    return f"class {name}(pydantic.BaseModel):\n" + "".join(body)


def _method_tasks(synapse: SynapseInfo, about: dict) -> list[ScaffoldTask]:
    tasks = []
    for name, path, line in synapse.methods:
        if name == "deserialize":
            tasks.append(ScaffoldTask(
                "deserialize", path, line,
                f"{synapse.name}.deserialize was not copied: query_{about['route']}() returns "
                f"{synapse.name}Response objects; port deserialize() as a function over them.",
                **about,
            ))
        else:
            tasks.append(ScaffoldTask(
                "method", path, line,
                f"{synapse.name}.{name} was not copied (validators and helpers are not carried over): "
                f"port it to {synapse.name}Request or {synapse.name}Response if it is still needed.",
                **about,
            ))
    if synapse.hash_fields:
        tasks.append(ScaffoldTask(
            "hash-fields", synapse.path, synapse.line,
            f"{synapse.name}.required_hash_fields is not needed: btauth/1 signs the whole request body.",
            **about,
        ))
    return tasks


# --------------------------------------------------------------------------
# which synapses are scaffolded
# --------------------------------------------------------------------------


def select_synapses(protocol: Protocol) -> tuple[dict[str, list[SynapseInfo]], list[ScaffoldTask]]:
    """The Synapses to scaffold, grouped by the module that defines them, and tasks for the rest.

    When the repository attaches any Synapse to an axon, only the attached ones
    are served (the others get a ``not-attached`` task); otherwise every concrete
    one is. Streaming Synapses are never scaffolded (``streaming`` task), and
    Synapses defined under test paths are left alone. Each ``axon.attach``
    argument whose Synapse could not be told becomes an ``attach`` task.
    """
    groups: dict[str, list[SynapseInfo]] = {}
    tasks: list[ScaffoldTask] = []
    for synapse in protocol.synapses:
        if synapse.in_tests:
            continue
        served = synapse.attached if protocol.attach_found else not synapse.is_base
        if synapse.streaming:
            if served or not synapse.is_base:
                tasks.append(ScaffoldTask(
                    "streaming", synapse.path, synapse.line,
                    f"{synapse.name} is a StreamingSynapse and was not scaffolded. bittensor 11.3 has "
                    "no streaming axon: serve it from your own HTTP route (for example a FastAPI "
                    "StreamingResponse) that reads the raw body and calls bittensor.http_auth.verify "
                    "on it before anything else, like the generated routes do.",
                    synapse=synapse.name,
                ))
            continue
        if served:
            groups.setdefault(synapse.path, []).append(synapse)
        elif not synapse.is_base:
            tasks.append(ScaffoldTask(
                "not-attached", synapse.path, synapse.line,
                f"No axon.attach call serves {synapse.name}, so no files were generated for it. "
                "If it is still sent or served, write its request and response models, route and "
                "query function by hand, following the generated ones.",
                synapse=synapse.name,
            ))
    for path, line, text in protocol.unresolved:
        tasks.append(ScaffoldTask(
            "attach", path, line,
            f"Could not tell which Synapse the axon.attach argument `{safe_snippet(text)}` serves, "
            "so it has no route; port it by hand.",
        ))
    return groups, tasks


def route_names(synapses: list[SynapseInfo]) -> list[tuple[SynapseInfo, str]]:
    """Each Synapse with its route name (unique within the module)."""
    seen: dict[str, int] = {}
    named = []
    for synapse in synapses:
        base = snake(synapse.name)
        seen[base] = seen.get(base, 0) + 1
        named.append((synapse, base if seen[base] == 1 else f"{base}_{seen[base]}"))
    return named


def _models_import(protocol_path: str, synapses: list[SynapseInfo], package: bool) -> str:
    stem = posixpath.basename(output_paths(protocol_path)["models"])[:-3]
    names = [n for s in synapses for n in (f"{s.name}Request", f"{s.name}Response")]
    head = f"from {'.' if package else ''}{stem} import "
    line = head + ", ".join(names)
    if len(line) <= 88:
        return line + "\n"
    return head + "(\n" + "".join(f"    {name},\n" for name in names) + ")\n"


def _doc(text: str) -> str:
    """``text`` made safe inside a triple-quoted docstring."""
    return text.replace("\\", "/").replace('"', "'")


def _where(handlers) -> str:
    return ", ".join(f"{h.path}:{h.line} {h.name}" for h in handlers)


# --------------------------------------------------------------------------
# the server module
# --------------------------------------------------------------------------


def server_module(
    protocol_path: str, synapses: list[SynapseInfo], *, package: bool
) -> tuple[GeneratedFile, list[ScaffoldTask]]:
    """A FastAPI router serving ``synapses``: every route verifies before it parses.

    ``package`` says whether the protocol module's directory has an ``__init__.py``
    (the models are then imported relatively).
    """
    paths = output_paths(protocol_path)
    named = route_names(synapses)
    tasks: list[ScaffoldTask] = []
    blacklists = [h for s in synapses for h in s.handlers if h.kind == "blacklist"]
    for synapse, route in named:
        about = {"source": protocol_path, "synapse": synapse.name, "route": route}
        forwards = [h for h in synapse.handlers if h.kind == "forward"]
        for handler in forwards:
            tasks.append(ScaffoldTask(
                "forward", handler.path, handler.line,
                f"Port {handler.name} into Handlers.{route} ({paths['server']}): it receives a "
                f"{synapse.name}Request and the verified caller, and returns a {synapse.name}Response.",
                **about,
            ))
        if not forwards:
            tasks.append(ScaffoldTask(
                "forward", synapse.path, synapse.line,
                f"No forward function was found for {synapse.name}: write Handlers.{route} "
                f"({paths['server']}) from the code that answered it in bittensor 10.",
                **about,
            ))
        for handler in synapse.handlers:
            if handler.kind == "blacklist":
                tasks.append(ScaffoldTask(
                    "blacklist", handler.path, handler.line,
                    f"Port {handler.name} into check_caller ({paths['server']}). check_caller already "
                    "refuses unregistered hotkeys and, unless require_validator_permit=False, hotkeys "
                    "without a validator permit; add any other rule it had (a minimum stake, an allow list).",
                    **about,
                ))
            elif handler.kind == "priority":
                tasks.append(ScaffoldTask(
                    "priority", handler.path, handler.line,
                    f"{handler.name} has no replacement: bittensor 11.3 has no request priority queue. "
                    "If it ranked callers by stake, limit concurrent requests in your server instead.",
                    **about,
                ))
            elif handler.kind == "verify":
                tasks.append(ScaffoldTask(
                    "verify-fn", handler.path, handler.line,
                    f"{handler.name} is replaced by the bittensor.http_auth.verify call in each route of "
                    f"{paths['server']}; port any extra check it made into check_caller.",
                    **about,
                ))

    out: list[str] = [
        _marker("server", protocol_path),
        f'"""bittensor 11.3 HTTP endpoint replacing the bittensor 10 axon for {_doc(protocol_path)}.\n',
        "\n",
        "Every route reads the raw request body, verifies its btauth/1 signature with\n",
        "bittensor.http_auth.verify, checks that the caller may call this miner, and only\n",
        "then parses the body and calls your handler. Keep that order: `python3 -m auditor\n",
        "migrate verify` reports a route that changes it. Mount the router without a\n",
        "prefix: the path each route verifies is the path the client signed.\n",
        "\n",
        "Usage, once your forward functions are ported into a Handlers class::\n",
        "\n",
        "    import asyncio\n",
        "    import uvicorn\n",
        "\n",
        "    app = create_app(\n",
        "        hotkey_ss58=wallet.hotkey.ss58_address,\n",
        "        get_metagraph=lambda: metagraph,  # keep it synced\n",
        "        handlers=MyHandlers(),\n",
        "    )\n",
        "    asyncio.run(publish_endpoint(wallet, network=\"finney\", netuid=NETUID, ip=PUBLIC_IP, port=8091))\n",
        "    uvicorn.run(app, host=\"0.0.0.0\", port=8091)\n",
        "\n",
        "Generated by `python3 -m auditor migrate apply --scaffold`.\n",
        '"""\n',
        "\n",
        "from typing import Callable, Mapping, Optional, Protocol\n",
        "\n",
        "import bittensor\n",
        "import pydantic\n",
        "from fastapi import APIRouter, FastAPI, Request, Response\n",
        "from fastapi.responses import JSONResponse\n",
        "\n",
        _models_import(protocol_path, synapses, package),
        "\n",
        "\n",
        "class Handlers(Protocol):\n",
        '    """Your miner\'s code: one method per route, called only for verified, allowed callers."""\n',
    ]
    for synapse, route in named:
        forwards = [h for h in synapse.handlers if h.kind == "forward"]
        doc = (f"Port of {_doc(_where(forwards))}." if forwards
               else f"Answers a {synapse.name}Request (bittensor 10: {synapse.name}).")
        out += [
            "\n",
            f"    async def {route}(self, request: {synapse.name}Request, caller: bittensor.http_auth.Caller) "
            f"-> {synapse.name}Response:\n",
            f'        """{doc}"""\n',
            "        ...\n",
        ]
    blacklist_doc = "".join(f"    {line}\n" for line in textwrap.wrap(
        f"Replaces the bittensor 10 blacklist functions ({_doc(_where(blacklists))}): port any other "
        "rule they had (a minimum stake, an allow list) here." if blacklists else
        "Add any other rule your miner needs (a minimum stake, an allow list) here.",
        width=84, break_on_hyphens=False, break_long_words=False,
    ))
    out += [
        "\n",
        "\n",
        "def check_caller(\n",
        "    metagraph: Optional[bittensor.Metagraph],\n",
        "    hotkey_ss58: str,\n",
        "    *,\n",
        "    require_validator_permit: bool = True,\n",
        ") -> Optional[str]:\n",
        '    """Why ``hotkey_ss58`` may not call this miner, or None if it may.\n',
        "\n",
        blacklist_doc,
        '    """\n',
        "    if metagraph is None:\n",
        '        return "metagraph not loaded"\n',
        "    neuron = metagraph.by_hotkey(hotkey_ss58)\n",
        "    if neuron is None:\n",
        '        return "hotkey is not registered on this subnet"\n',
        "    if require_validator_permit and not neuron.validator_permit:\n",
        '        return "hotkey has no validator permit"\n',
        "    return None\n",
        "\n",
        "\n",
        ROUTER_SIGNATURE,
        f'    """The routes for the Synapses of {_doc(protocol_path)}; each verifies the request first."""\n',
        "    # The default store lives in this process. A server with several worker\n",
        "    # processes needs one shared store, or a request replayed to another worker\n",
        "    # is accepted again. Each signature is checked under the scheme this server\n",
        "    # trusts for the claimed hotkey: sr25519, as bittensor 10 did, unless\n",
        "    # sender_crypto_types names another one for it (bittensor.CRYPTO_ED25519). The\n",
        "    # request's own scheme header is never trusted: a bare address does not say its\n",
        "    # scheme.\n",
        ROUTER_SETUP,
    ]
    # create_router and create_app come from integrity's template, which the integrity check compares with
    for synapse, route in named:
        out += ["\n", route_source(route, f"{synapse.name}Request")]
    out += [
        "\n",
        ROUTER_RETURN,
        "\n",
        "\n",
        CREATE_APP,
        "\n",
        "\n",
        "async def publish_endpoint(wallet: bittensor.Wallet, *, network: str, netuid: int, ip: str, port: int) -> None:\n",
        '    """Publish this miner\'s ip:port on chain (replaces bittensor 10\'s ``axon.serve``)."""\n',
        "    async with bittensor.Subtensor(network) as client:\n",
        "        result = await client.execute(bittensor.ServeAxon(netuid=netuid, ip=ip, port=port), wallet)\n",
        "    if not result.success:\n",
        "        raise RuntimeError(result.message)\n",
    ]
    return GeneratedFile(paths["server"], "server", protocol_path, "".join(out)), tasks


# --------------------------------------------------------------------------
# the client module
# --------------------------------------------------------------------------


def client_module(
    protocol_path: str, synapses: list[SynapseInfo], *, package: bool
) -> tuple[GeneratedFile, list[ScaffoldTask]]:
    """Functions that sign each request body for its receiving miner and send it."""
    paths = output_paths(protocol_path)
    named = route_names(synapses)
    tasks: list[ScaffoldTask] = []
    for synapse, route in named:
        for call in synapse.call_sites:
            timeout = safe_snippet(call.timeout) if call.timeout is not None else DEFAULT_TIMEOUT
            message = (
                f"Replace this dendrite call with `await query_{route}(wallet, neurons, "
                f"{synapse.name}Request(...), timeout={timeout})` from {paths['client']}; it returns "
                f"one {synapse.name}Response or None per neuron."
            )
            if call.deserialize:
                message += (f" The call passed deserialize=True: apply your port of {synapse.name}.deserialize "
                            "to each response.")
            tasks.append(ScaffoldTask("call-site", call.path, call.line, message, source=protocol_path,
                                      synapse=synapse.name, route=route))

    out: list[str] = [
        _marker("client", protocol_path),
        f'"""bittensor 11.3 client replacing the bittensor 10 dendrite for {_doc(protocol_path)}.\n',
        "\n",
        "Each query_<name> function signs the exact JSON body it sends with\n",
        "bittensor.http_auth.sign, bound to the receiving miner\'s hotkey, and posts it to\n",
        "the endpoint the miner published. A miner that cannot be reached, refuses the\n",
        "request or answers with something that is not a valid response gives None.\n",
        "`python3 -m auditor migrate verify` reports a send that is not signed this way.\n",
        "\n",
        "Generated by `python3 -m auditor migrate apply --scaffold`.\n",
        '"""\n',
        "\n",
        "import asyncio\n",
        "from typing import Optional, Sequence\n",
        "\n",
        "import bittensor\n",
        "import httpx\n",
        "import pydantic\n",
        "\n",
        _models_import(protocol_path, synapses, package),
        "\n",
        "# bittensor 10\'s dendrite default, in seconds\n",
        f"DEFAULT_TIMEOUT = {DEFAULT_TIMEOUT}\n",
    ]
    for synapse, route in named:
        request, response = f"{synapse.name}Request", f"{synapse.name}Response"
        out += [
            "\n",
            "\n",
            f"async def query_{route}(\n",
            "    wallet: bittensor.Wallet,\n",
            "    neurons: Sequence[bittensor.MetagraphNeuron],\n",
            f"    request: {request},\n",
            "    *,\n",
            "    timeout: float = DEFAULT_TIMEOUT,\n",
            f") -> list[Optional[{response}]]:\n",
            f'    """Send ``request`` to each neuron; one {response} or None per neuron, in order.\n',
            "\n",
            f"    Replaces ``dendrite(axons=..., synapse={synapse.name}(...))``.\n",
            '    """\n',
            "    body = request.model_dump_json().encode()\n",
            "    async with httpx.AsyncClient(timeout=timeout) as client:\n",
            f"        sends = (_send_{route}(client, wallet, neuron, body) for neuron in neurons)\n",
            "        return list(await asyncio.gather(*sends))\n",
            "\n",
            "\n",
            f"async def _send_{route}(\n",
            "    client: httpx.AsyncClient,\n",
            "    wallet: bittensor.Wallet,\n",
            "    neuron: bittensor.MetagraphNeuron,\n",
            "    body: bytes,\n",
            f") -> Optional[{response}]:\n",
            "    if neuron.axon is None:\n",
            "        return None\n",
            f'    headers = bittensor.http_auth.sign(wallet, method="POST", path="/{route}", body=body, '
            "receiver_ss58=neuron.hotkey)\n",
            '    headers["Content-Type"] = "application/json"\n',
            "    try:\n",
            f'        response = await client.post(f"http://{{neuron.axon}}/{route}", content=body, headers=headers)\n',
            "    except httpx.HTTPError:\n",
            "        return None\n",
            "    if response.status_code != 200:\n",
            "        return None\n",
            "    try:\n",
            f"        return {response}.model_validate_json(response.content)\n",
            "    except pydantic.ValidationError:\n",
            "        return None\n",
        ]
    return GeneratedFile(paths["client"], "client", protocol_path, "".join(out)), tasks



# --------------------------------------------------------------------------
# copying what the models need from the protocol module
# --------------------------------------------------------------------------


def _names_in_expression(source: str, *, annotation: bool = False) -> set[str]:
    try:
        tree = ast.parse(source.strip(), mode="eval")
    except SyntaxError:
        return {"<unparseable>"}
    names = _free_names(tree)
    return names | _string_refs(tree.body) if annotation else names


def _names_in_statement(source: str) -> set[str]:
    try:
        tree = ast.parse(source.strip())
    except SyntaxError:
        return {"<unparseable>"}
    names = _free_names(tree)
    for node in ast.walk(tree):
        for annotation in _annotations(node):
            names |= _string_refs(annotation)
    return names


def _statement_names(stmt: ast.stmt) -> set[str]:
    """Names a top-level statement reads from its module, its decorators and annotations included."""
    names = _free_names(stmt)
    for node in ast.walk(stmt):
        for annotation in _annotations(node):
            names |= _string_refs(annotation)
    return names


def _free_names(tree: ast.AST) -> set[str]:
    """Names a piece of code reads from its module (builtins and names it binds itself left out)."""
    loads: set[str] = set()
    bound: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            (loads if isinstance(node.ctx, ast.Load) else bound).add(node.id)
        elif isinstance(node, ast.arg):
            bound.add(node.arg)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            bound.add(node.name)
    return {name for name in loads - bound if name not in _BUILTINS}


def _annotations(node: ast.AST) -> list[ast.AST]:
    if isinstance(node, ast.AnnAssign):
        return [node.annotation]
    if isinstance(node, ast.arg) and node.annotation is not None:
        return [node.annotation]
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.returns is not None:
        return [node.returns]
    return []


def _string_refs(node: ast.AST) -> set[str]:
    """Names in forward-reference strings of an annotation (not in Literal values or metadata)."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        try:
            parsed = ast.parse(node.value.strip(), mode="eval")
        except SyntaxError:
            return set()
        return _free_names(parsed) | _string_refs(parsed.body)
    if isinstance(node, ast.Subscript):
        head = _last_name(node.value)
        if head == "Literal":
            return set()
        if head == "Annotated" and isinstance(node.slice, ast.Tuple) and node.slice.elts:
            return _string_refs(node.slice.elts[0])
    found: set[str] = set()
    for child in ast.iter_child_nodes(node):
        found |= _string_refs(child)
    return found


def _last_name(node: ast.AST) -> str:
    if isinstance(node, ast.Attribute):
        return node.attr
    return node.id if isinstance(node, ast.Name) else ""


def _top_bound(stmt: ast.stmt) -> list[str]:
    if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return [stmt.name]
    if isinstance(stmt, ast.Assign):
        return [t.id for t in stmt.targets if isinstance(t, ast.Name)]
    if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
        return [stmt.target.id]
    if isinstance(stmt, ast.Import):
        return [alias.asname or alias.name.split(".")[0] for alias in stmt.names]
    if isinstance(stmt, ast.ImportFrom):
        return [alias.asname or alias.name for alias in stmt.names if alias.name != "*"]
    return []


class _Copier:
    """Copies the top-level statements a set of names needs from one module."""

    def __init__(self, text: str, *, local: bool, synapses: set[str]) -> None:
        self.text = text
        self.local = local  # relative imports keep their meaning in the new file
        self.synapses = synapses
        try:
            self.tree = ast.parse(text)
        except SyntaxError:
            self.tree = ast.Module(body=[], type_ignores=[])
        self.top: dict[str, int] = {}
        for index, stmt in enumerate(self.tree.body):
            for name in _top_bound(stmt):
                self.top[name] = index
        self.imports: dict[int, set[str]] = {}
        self.statements: set[int] = set()

    def take(self, names: set[str]) -> str | None:
        """Record what ``names`` need, or say why they cannot be copied (nothing recorded)."""
        imports: dict[int, set[str]] = {}
        statements: set[int] = set()
        reason = self._plan(names, imports, statements, set())
        if reason is not None:
            return reason
        for index, needed in imports.items():
            self.imports.setdefault(index, set()).update(needed)
        self.statements |= statements
        return None

    def _plan(self, names: set[str], imports: dict[int, set[str]], statements: set[int], active: set[str]) -> str | None:
        for name in sorted(names):
            if name in active or name == "<unparseable>":
                if name == "<unparseable>":
                    return "its source could not be parsed"
                continue
            if name in self.synapses:
                return f"{name} is a bittensor 10 Synapse"
            index = self.top.get(name)
            if index is None:
                return f"{name} is not defined at the top level of the protocol module"
            stmt = self.tree.body[index]
            if isinstance(stmt, (ast.Import, ast.ImportFrom)):
                reason = self._import(stmt, name)
                if reason is not None:
                    return reason
                imports.setdefault(index, set()).add(name)
                continue
            if isinstance(stmt, ast.ClassDef) and self._is_synapse_class(stmt):
                return f"{name} is a bittensor 10 Synapse"
            if index not in statements:
                statements.add(index)
                inner = _statement_names(stmt)  # the node, so decorators count too
                reason = self._plan(inner, imports, statements, active | {name})
                if reason is not None:
                    return reason
        return None

    def _import(self, stmt: ast.Import | ast.ImportFrom, name: str) -> str | None:
        if isinstance(stmt, ast.ImportFrom):
            module = stmt.module or ""
            if stmt.level and not self.local:
                return f"{name} comes from a relative import in another directory"
        else:
            module = next(a.name for a in stmt.names if (a.asname or a.name.split(".")[0]) == name)
        if module == "bittensor" or module.startswith("bittensor.") or module.startswith("bittensor_"):
            return f"{name} comes from bittensor"
        return None

    def _is_synapse_class(self, stmt: ast.ClassDef) -> bool:
        return stmt.name in self.synapses

    def future_lines(self) -> list[str]:
        return [
            f"from __future__ import {', '.join(a.name for a in stmt.names)}"
            for stmt in self.tree.body
            if isinstance(stmt, ast.ImportFrom) and stmt.module == "__future__"
        ]

    def import_lines(self) -> list[str]:
        lines = []
        for index in sorted(self.imports):
            stmt = self.tree.body[index]
            needed = self.imports[index]
            if isinstance(stmt, ast.Import):
                aliases = [a for a in stmt.names if (a.asname or a.name.split(".")[0]) in needed]
                lines.append("import " + ", ".join(_alias(a) for a in aliases))
            else:
                aliases = [a for a in stmt.names if (a.asname or a.name) in needed]
                lines.append(f"from {'.' * stmt.level}{stmt.module or ''} import " + ", ".join(_alias(a) for a in aliases))
        return lines

    def statement_blocks(self) -> list[str]:
        blocks = []
        for index in sorted(self.statements):
            stmt = self.tree.body[index]
            start = min([stmt.lineno, *(d.lineno for d in getattr(stmt, "decorator_list", []))])
            lines = self.text.splitlines(keepends=True)[start - 1: stmt.end_lineno]
            blocks.append("".join(lines))
        return blocks


def _alias(alias: ast.alias) -> str:
    return alias.name + (f" as {alias.asname}" if alias.asname else "")
