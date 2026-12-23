#!/usr/bin/env python3
"""Runtime check: the migrated example's miner answers its validator under bittensor 11.3.

Usage::

    python3 examples/v10-subnet-demo/run_demo.py --keep DIR
    pip install -r DIR/work/requirements.txt      # in a throwaway virtual environment; installs 11.3.16
    python3 examples/v10-subnet-demo/runtime_check.py DIR/work

No chain is involved. The miner's metagraph is built by hand from bittensor 11.3's
own types. The miner's generated server runs under uvicorn on the loopback
interface, and the validator's code queries it with the generated client and
scores the answer. Wallets are made in a temporary folder; no key is printed.

Not covered: connecting to a chain, publish_endpoint, client.execute (setting
weights on chain), metagraph sync and the external IP lookup.
"""

from __future__ import annotations

import argparse
import asyncio
import importlib.metadata
import importlib.util
import os
import platform
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest import mock

CHECKS = (
    "versions",
    "miner --help",
    "validator --help",
    "signed request answered",
    "unregistered caller refused",
    "caller without validator permit refused",
    "listed ed25519 caller answered",
    "wrong signature scheme refused",
    "SetWeights intent builds",
)
REQUIREMENTS = ("bittensor", "fastapi", "httpx", "pydantic", "uvicorn")


def _version(package: str) -> str | None:
    try:
        return importlib.metadata.version(package)
    except importlib.metadata.PackageNotFoundError:
        return None


def needs_message(version: str | None) -> str:
    """What to print when bittensor 11.3 is not the version installed."""
    found = f"found {version}" if version else "not installed"
    return f"needs bittensor 11.3 ({found}; see README: Runtime check)"


def _bittensor_ready() -> bool:
    version = _version("bittensor")
    if version is None or not version.startswith("11.3."):
        return False
    try:
        import bittensor  # noqa: F401
    except Exception:  # a broken install counts as missing
        return False
    return True


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _last_line(text: str) -> str:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return lines[-1] if lines else ""


class _Checks:
    def __init__(self) -> None:
        self.results: list[bool] = []

    def record(self, name: str, ok: bool, detail: str = "") -> None:
        self.results.append(bool(ok))
        print(f"{'PASS' if ok else 'FAIL'}  {name}" + ("" if ok or not detail else f"  ({detail})"))

    def guarded(self, name: str, check) -> None:
        try:
            ok, detail = check()
        except Exception as exc:  # report the check as failed, keep going
            ok, detail = False, f"{type(exc).__name__}: {exc}"
        self.record(name, ok, detail)


def _help(work: Path, script: str) -> tuple[bool, str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(filter(None, (str(work), env.get("PYTHONPATH"))))
    done = subprocess.run([sys.executable, str(work / "neurons" / script), "--help"], cwd=work, env=env,
                          capture_output=True, text=True, timeout=120)
    ok = done.returncode == 0 and "--wallet.name" in done.stdout
    return ok, "" if ok else (_last_line(done.stderr) or f"exit code {done.returncode}")


def _serve(app, port: int):
    import uvicorn

    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(200):
        if server.started:
            return server, thread
        time.sleep(0.05)
    raise RuntimeError("the miner's server did not start")


def _network_checks(work: Path, checks: _Checks, keys: str) -> None:
    import bittensor
    import httpx
    from bittensor.balance import Balance

    miner_module = _load("slra_runtime_miner", work / "neurons" / "miner.py")
    validator_module = _load("slra_runtime_validator", work / "neurons" / "validator.py")

    def wallet(name: str, crypto_type: int = bittensor.CRYPTO_SR25519) -> bittensor.Wallet:
        made = bittensor.Wallet(name, "hot", path=keys)
        made.create_new_hotkey(suppress=True, crypto_type=crypto_type)
        return made

    miner_wallet, validator_wallet, stranger, no_permit, mislabelled = (
        wallet(name) for name in ("miner", "validator", "stranger", "nopermit", "mislabelled"))
    edwards = wallet("edwards", bittensor.CRYPTO_ED25519)

    def neuron(uid: int, owner: bittensor.Wallet, permit: bool, axon: str | None = None):
        zero = Balance(0)
        return bittensor.MetagraphNeuron(
            uid=uid, hotkey=owner.hotkey.ss58_address, coldkey="", active=True, validator_permit=permit,
            last_update=0, block_at_registration=0, rank=0.0, trust=0.0, consensus=0.0, incentive=0.0,
            dividends=0.0, pruning_score=0.0, emission=zero, alpha_stake=zero, tao_stake=zero,
            total_stake=zero, axon=axon, identity=None, commitment=None,
        )

    port = _free_port()
    miner_neuron = neuron(0, miner_wallet, False, f"127.0.0.1:{port}")
    metagraph = bittensor.Metagraph(
        netuid=1, mechid=0, name="runtime-check", symbol="r", block=1, tempo=360, last_step=0,
        blocks_since_last_step=0, owner_hotkey="", owner_coldkey="", network_registered_at=0, num_uids=5,
        max_uids=256, price=None, moving_price=None, identity=None,
        neurons=[miner_neuron, neuron(1, validator_wallet, True), neuron(2, no_permit, False),
                 neuron(3, edwards, True), neuron(4, mislabelled, True)],
        commitments={}, unregistered_commitments={}, raw={},
    )

    argv = ["miner.py", "--wallet.name", "miner", "--wallet.hotkey", "hot", "--wallet.path", keys,
            "--axon.port", str(port)]
    with mock.patch.object(sys, "argv", argv):
        config = miner_module.get_config()
    miner = miner_module.Miner(config)
    miner.metagraph = metagraph
    # bittensor 11.3 checks a signature only under the scheme the server names for the sender:
    # sr25519 unless listed here. The last one is listed as ed25519 and signs with sr25519.
    app = miner_module.create_app(hotkey_ss58=miner.wallet.hotkey.ss58_address,
                                  get_metagraph=lambda: miner.metagraph, handlers=miner,
                                  sender_crypto_types={caller.hotkey.ss58_address: bittensor.CRYPTO_ED25519
                                                       for caller in (edwards, mislabelled)})
    server, thread = _serve(app, port)
    try:
        asyncio.run(_queries(checks, validator_module, validator_wallet, stranger, no_permit, edwards, mislabelled,
                             miner_neuron, miner.wallet.hotkey.ss58_address, port, bittensor, httpx))
    finally:
        server.should_exit = True
        thread.join(timeout=10)

    def set_weights() -> tuple[bool, str]:
        weights = bittensor.SetWeights(netuid=config.netuid, uids=[0], weights=[1.0])
        ok = isinstance(weights, bittensor.SetWeights) and weights.netuid == config.netuid
        return ok, repr(weights)

    checks.guarded("SetWeights intent builds", set_weights)


async def _queries(checks, validator, validator_wallet, stranger, no_permit, edwards, mislabelled, miner_neuron,
                   miner_hotkey, port, bittensor, httpx) -> None:
    async def answered(caller) -> tuple[bool, str]:
        text = validator.random_text()
        [response] = await validator.query_reverse(caller, [miner_neuron],
                                                   validator.ReverseRequest(text=text), timeout=12)
        reply = validator.deserialize(response)
        score = validator.reward(text, reply)
        return reply == text[::-1] and score == 1.0, f"reply {reply!r}, reward {score}"

    async def refused(caller, status: int, reason: str) -> tuple[bool, str]:
        body = validator.ReverseRequest(text="abc").model_dump_json().encode()
        headers = bittensor.http_auth.sign(caller, method="POST", path="/reverse", body=body,
                                           receiver_ss58=miner_hotkey)
        headers["Content-Type"] = "application/json"
        async with httpx.AsyncClient(timeout=12) as client:
            response = await client.post(f"http://127.0.0.1:{port}/reverse", content=body, headers=headers)
        ok = response.status_code == status and reason in response.text
        return ok, f"{response.status_code} {response.text[:80]}"

    for name, check in (
        ("signed request answered", lambda: answered(validator_wallet)),
        ("unregistered caller refused", lambda: refused(stranger, 403, "not registered")),
        ("caller without validator permit refused", lambda: refused(no_permit, 403, "validator permit")),
        ("listed ed25519 caller answered", lambda: answered(edwards)),
        ("wrong signature scheme refused", lambda: refused(mislabelled, 401, "signature scheme")),
    ):
        try:
            ok, detail = await check()
        except Exception as exc:
            ok, detail = False, f"{type(exc).__name__}: {exc}"
        checks.record(name, ok, detail)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="runtime_check.py",
        description="Run the migrated example's miner and validator code under bittensor 11.3, "
                    "with a hand-built metagraph and no chain.",
    )
    parser.add_argument("work_dir", type=Path, metavar="WORK_DIR",
                        help="the migrated example: DIR/work after run_demo.py --keep DIR")
    args = parser.parse_args(argv)
    work = args.work_dir.resolve()
    if not _bittensor_ready():
        print(needs_message(_version("bittensor")))
        return 2
    if not (work / "neurons" / "miner.py").is_file():
        print(f"{work.name}/neurons/miner.py not found: pass DIR/work after run_demo.py --keep DIR")
        return 2

    checks = _Checks()
    versions = {package: _version(package) for package in REQUIREMENTS}
    print(f"Python {platform.python_version()}, "
          + ", ".join(f"{package} {version or 'missing'}" for package, version in versions.items()))
    missing = [package for package, version in versions.items() if version is None]
    checks.record("versions", not missing, f"missing: {', '.join(missing)}")
    if missing:
        for name in CHECKS[1:]:
            checks.record(name, False, "skipped: install the example's requirements first")
    else:
        checks.guarded("miner --help", lambda: _help(work, "miner.py"))
        checks.guarded("validator --help", lambda: _help(work, "validator.py"))
        sys.path.insert(0, str(work))
        with tempfile.TemporaryDirectory(prefix="slra-runtime-") as keys:
            try:
                _network_checks(work, checks, keys)
            except Exception as exc:
                for name in CHECKS[len(checks.results):]:
                    checks.record(name, False, f"{type(exc).__name__}: {exc}")
    passed = sum(checks.results)
    print(f"{passed}/{len(CHECKS)} checks passed")
    return 0 if passed == len(CHECKS) else 1


if __name__ == "__main__":
    sys.exit(main())
