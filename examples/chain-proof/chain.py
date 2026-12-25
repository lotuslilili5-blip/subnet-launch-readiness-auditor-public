"""Fills a fresh local test chain with bittensor 10.5.0, so that there is something to read and write.

    VENV10/bin/python chain.py WALLETS [--network ws://127.0.0.1:9944]

It is for the official local chain only: everything is signed with development keys that
everybody knows (`//Alice` owns the money and the admin rights there). WALLETS is a new
folder for their key files. Four subnets are left behind:

    2  ten neurons with stakes, weights in two mechanisms, bonds, identities, addresses,
       child keys and commitments; weights are written openly
    3  weights are committed first and revealed later
    4  neurons for the example miners and validators
    5  hardly anybody in it, and a registration costs the same at any time

There are accounts besides that only pay. Each SDK has its own ones for each of its clients,
and all begin with the same money.
"""

import argparse
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import bittensor as bt

from common import EXAMPLE, EXAMPLES, FIXED, NETWORK, OPEN, PRICE, PRICED, ROOT_PRICE, SEALED, SEALERS
from common import TEAM, purses

SUBNETS = {OPEN: 20, SEALED: 60, EXAMPLE: 10, PRICED: 20}  # and how many blocks an epoch has there

STAKES = {"owner": 40, "val": 150, "m1": 3, "m3": 17.5, "m4": 1.234567891, "m6": 60}
IDENTITY = {
    "name": "Validator \u2713",
    "url": "https://example.com/validator",
    "github_repo": "0x30783431",  # the text "0x41", which bittensor 10 shows as "A"
    "image": "",
    "discord": "validator#1",
    "description": "A test validator",
    "additional": "",
}
SUBNET_IDENTITY = {
    "subnet_name": "Demo subnet",
    "github_repo": "https://example.com/repo",
    "subnet_contact": "someone@example.com",
    "subnet_url": "https://example.com",
    "discord": "demo#1",
    "description": "Only a local test",
    "logo_url": "0x3078343142",  # the text "0x41B"
    "additional": "more",
}
SOON = {"wait_for_inclusion": True, "wait_for_finalization": False}


def wallet(name: str, folder: str) -> bt.Wallet:
    return bt.Wallet(name=name, hotkey="default", path=folder)


def make_wallet(name: str, folder: str) -> bt.Wallet:
    """A test key: its secret is its name, so never use it anywhere else."""
    made, uri = wallet(name, folder), "//" + name.capitalize()
    cold, hot = bt.Keypair.create_from_uri(uri), bt.Keypair.create_from_uri(uri + "//hk")
    made.set_coldkey(cold, encrypt=False)
    made.set_coldkeypub(cold, encrypt=False)
    made.set_hotkey(hot, encrypt=False)
    return made


class Chain:
    def __init__(self, subtensor: bt.Subtensor, folder: str) -> None:
        self.subtensor = subtensor
        names = ("alice", *TEAM, *SEALERS, *EXAMPLES, *purses())
        self.wallets = {name: make_wallet(name, folder) for name in names}

    def address(self, name: str) -> str:
        return self.wallets[name].hotkey.ss58_address

    def do(self, what: str, result) -> None:
        """Every step has to work: the chain's answer, or for admin calls the answer inside it."""
        if not result.success:
            raise SystemExit(f"{what} failed: {result.message}")
        for event in result.extrinsic_receipt.triggered_events if result.extrinsic_receipt else ():
            event = event.get("event", event)
            if event["event_id"] == "Sudid" and "Err" in str(event["attributes"]):
                raise SystemExit(f"{what} failed: {event['attributes']}")

    def call(self, function: str, module: str = "SubtensorModule", /, **params):
        return self.subtensor.compose_call(module, function, params)

    def send(self, what: str, signer: str, call, key: str = "coldkey") -> None:
        wallet = self.wallets[signer]
        self.do(what, self.subtensor.sign_and_send_extrinsic(call, wallet, sign_with=key, **SOON))

    def together(self, calls: list):
        return self.call("batch_all", "Utility", calls=[call.value for call in calls])

    def admin(self, what: str, *calls) -> None:
        self.send(what, "alice", self.call("sudo", "Sudo", call=self.together(calls).value))

    def fund(self) -> None:
        named = {**dict.fromkeys((*TEAM, *SEALERS, *EXAMPLES), 2_000), "owner": 100_000, **purses()}
        money = {self.wallets[name].coldkeypub.ss58_address: amount for name, amount in named.items()}
        # The first payment to an address opens an account, so this one is made here.
        money[bt.Keypair.create_from_uri(FIXED).ss58_address] = 1
        calls = [
            self.call("transfer_keep_alive", "Balances", dest=to, value=bt.Balance.from_tao(amount).rao)
            for to, amount in money.items()
        ]
        self.send("funding", "alice", self.together(calls))

    def subnets(self) -> None:
        s, owner = self.subtensor, self.wallets["owner"]
        self.admin(
            "opening the network",
            self.call("sudo_set_network_rate_limit", "AdminUtils", rate_limit=0),
            self.call("sudo_set_admin_freeze_window", "AdminUtils", window=0),
        )
        for netuid in SUBNETS:
            self.do(f"registering subnet {netuid}", s.register_subnet(owner, **SOON))
        found = sorted(s.get_all_subnets_netuid())
        if found[-len(SUBNETS) :] != list(SUBNETS):
            raise SystemExit(f"the chain is not fresh: it has the subnets {found}")
        lowest, fixed = {"min_burn": PRICE}, {"burn_increase_mult": {"bits": 1 << 64}}  # that is 1.0
        settings = [
            # A registration never costs more than the least: demand does not raise the price.
            self.call("sudo_set_min_burn", "AdminUtils", netuid=PRICED, **lowest),
            self.call("sudo_set_burn_increase_mult", "AdminUtils", netuid=PRICED, **fixed),
            self.call("sudo_set_burn_half_life", "AdminUtils", netuid=PRICED, burn_half_life=1),
            # On the root network demand always does, but not above the most, which is one unit more than the
            # least. The next block takes that one off again.
            self.call("sudo_set_max_burn", "AdminUtils", netuid=0, max_burn=ROOT_PRICE + 1),
            self.call("sudo_set_min_burn", "AdminUtils", netuid=0, min_burn=ROOT_PRICE),
        ]
        for netuid in (0, *SUBNETS):  # as many registrations as there are tests, also on the root network
            settings += [
                self.call(function, "AdminUtils", netuid=netuid, **{name: 50})
                for function, name in (
                    ("sudo_set_max_registrations_per_block", "max_registrations_per_block"),
                    ("sudo_set_target_registrations_per_interval", "target_registrations_per_interval"),
                )
            ]
        for netuid, tempo in SUBNETS.items():
            settings += [
                self.call(function, "AdminUtils", netuid=netuid, **{name: value})
                for function, name, value in (
                    ("sudo_set_tempo", "tempo", tempo),
                    ("sudo_set_weights_set_rate_limit", "weights_set_rate_limit", 0),
                    ("sudo_set_serving_rate_limit", "serving_rate_limit", 0),
                    ("sudo_set_commit_reveal_weights_enabled", "enabled", netuid == SEALED),
                )
            ]
        self.admin("setting up the subnets", *settings)
        s.wait_for_block(s.get_current_block() + 11)  # a subnet cannot start right away
        for netuid in SUBNETS:
            self.do(f"starting subnet {netuid}", s.start_call(owner, netuid, **SOON))

    def join(self, name: str, netuid: int, stake: float = 0) -> None:
        """The owner's key is neuron 0 of each subnet from the start."""
        s, key = self.subtensor, self.wallets[name]
        if name != "owner":
            self.do(f"registering {name}", s.burned_register(key, netuid, **SOON))
        if stake:
            amount = bt.Balance.from_tao(stake)
            self.do(f"staking for {name}", s.add_stake(key, netuid, self.address(name), amount, **SOON))

    def neurons(self) -> None:
        for name in TEAM:
            self.join(name, OPEN, STAKES.get(name, 0))
        for name in SEALERS:
            self.join(name, SEALED, 20)
        for name in EXAMPLES:
            self.join(name, EXAMPLE, 100 if name.startswith("val") else 0)

    def serve(self, name: str, netuid: int, ip: str, port: int) -> None:
        axon = SimpleNamespace(external_ip=ip, external_port=port, wallet=self.wallets[name])
        self.do(f"address of {name}", self.subtensor.serve_axon(netuid, axon, **SOON))

    def activity(self) -> None:
        """What people and neurons leave on a chain."""
        s, owner, val = self.subtensor, self.wallets["owner"], self.wallets["val"]
        self.admin(
            "second mechanism, child keys and root stakes",
            self.call("sudo_trim_to_max_allowed_uids", "AdminUtils", netuid=OPEN, max_n=64),
            self.call("sudo_set_mechanism_count", "AdminUtils", netuid=OPEN, mechanism_count=2),
            self.call(
                "sudo_set_mechanism_emission_split", "AdminUtils", netuid=OPEN, maybe_split=[45875, 19660]
            ),
            self.call("sudo_set_subtoken_enabled", "AdminUtils", netuid=0, subtoken_enabled=True),
            self.call("set_pending_childkey_cooldown", cooldown=1),
        )
        uids = list(range(10))
        first = [0.0, 0.31, 0.27, 0.0, 0.11, 0.05, 0.2, 0.0, 0.03, 0.0]
        second = [(uid * 7 % 5) / 3 for uid in uids]
        self.do("weights of the owner", s.set_weights(owner, OPEN, uids, first, **SOON))
        self.do("weights of the validator", s.set_weights(val, OPEN, uids[1:], second[1:], **SOON))
        self.do(
            "weights in the second mechanism",
            s.set_weights(owner, OPEN, [1, 2, 5], [0.2, 0.3, 0.5], mechid=1, **SOON),
        )
        self.do(
            "a commitment", s.set_commitment(self.wallets["m1"], OPEN, '{"model": "example/one"}', **SOON)
        )
        self.do(
            "a sealed commitment",
            s.set_reveal_commitment(self.wallets["m6"], OPEN, "for later", blocks_until_reveal=2400, **SOON),
        )
        self.serve("m3", OPEN, "2001:db8::1", 8093)
        self.serve("m7", OPEN, "8.8.4.4", 8094)
        self.serve("silent", EXAMPLE, "127.0.0.2", 9)  # nobody answers there
        about = {"netuid": OPEN, "version": 10005000, "ip_type": 4}
        self.send(
            "a metrics address",
            "m4",
            self.call("serve_prometheus", ip=134744072, port=9100, **about),
            "hotkey",
        )
        self.send(
            "an address with a certificate",
            "m5",
            self.call(
                "serve_axon_tls",
                ip=16843009,
                port=8095,
                protocol=4,
                placeholder1=0,
                placeholder2=0,
                certificate=bytes([1]) + bytes(range(64, 96)),
                **about,
            ),
            "hotkey",
        )
        hotkey = self.address("val")
        shares = [(0.25, self.address("m1")), (0.1, self.address("m2"))]
        self.do("child keys", s.set_children(val, OPEN, hotkey, shares, **SOON))
        self.send("a take", "val", self.call("decrease_take", hotkey=hotkey, take=5898))
        self.send("an identity", "val", self.call("set_identity", **IDENTITY))
        self.do("a root stake", s.add_stake(val, 0, hotkey, bt.Balance.from_tao(120), **SOON))
        self.do("a root registration", s.root_register(val, **SOON))
        self.send(
            "the subnet's identity",
            "owner",
            self.call("set_subnet_identity", netuid=OPEN, **SUBNET_IDENTITY),
        )
        self.send(
            "automatic stakes",
            "owner",
            self.call("set_coldkey_auto_stake_hotkey", netuid=OPEN, hotkey=hotkey),
        )

    def epochs(self) -> None:
        """Bonds, dividends and validator permits come with the epochs after all that."""
        s = self.subtensor
        s.wait_for_block(s.get_current_block() + 65)
        for name, netuid in (("val10", EXAMPLE), ("val11", EXAMPLE), *((name, SEALED) for name in SEALERS)):
            if not s.get_neuron_for_pubkey_and_subnet(self.address(name), netuid).validator_permit:
                raise SystemExit(f"{name} has no validator permit in subnet {netuid}")
        for netuid, right in ((PRICED, PRICE), (0, ROOT_PRICE)):
            if (price := s.recycle(netuid)).rao != right:
                raise SystemExit(f"a registration in subnet {netuid} costs {price}, not {right / 1e9} TAO")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("wallets", type=Path)
    parser.add_argument("--network", default=NETWORK)
    args = parser.parse_args()
    started = time.time()
    with bt.Subtensor(args.network) as subtensor:
        chain = Chain(subtensor, str(args.wallets))
        for step in (chain.fund, chain.subnets, chain.neurons, chain.activity, chain.epochs):
            step()
            block = subtensor.get_current_block()
            print(f"{step.__name__}: done at block {block}, {time.time() - started:.0f} s", flush=True)


if __name__ == "__main__":
    sys.exit(main())
