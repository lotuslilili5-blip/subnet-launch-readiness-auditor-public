"""Facts about the real bittensor 10.5.0 and 11.3 SDKs, read from the committed indexes.

Each assertion was checked by hand against the wheel sources; if a
regenerated index disagrees, the builder is wrong, not the fact.
"""

from __future__ import annotations

import unittest

from auditor.migrate.sdkindex import DATA_DIR, PINNED, SdkIndex


class SdkFactsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.v10 = SdkIndex.load("10.5.0")
        cls.v11 = SdkIndex.load("11.3.16")

    def test_headers_match_the_pinned_wheels_and_stay_scannable(self) -> None:
        for idx, version in ((self.v10, "10.5.0"), (self.v11, "11.3.16")):
            self.assertEqual((idx.version, idx.sha256, idx.license), (version, *PINNED[version]))
            # auditor.files.MAX_BYTES: larger files are skipped by the auditor itself.
            self.assertLess((DATA_DIR / f"bittensor-{version}.json").stat().st_size, 1_000_000)

    def test_v11_client_surface(self) -> None:
        v11 = self.v11
        self.assertEqual(
            v11.resolve("bittensor.subtensor").qualname, v11.resolve("bittensor.Subtensor").qualname
        )
        self.assertEqual(v11.resolve("bittensor.Subtensor.block").kind, "property")
        self.assertEqual(
            v11.resolve("bittensor.Subtensor.subnets.metagraph").params[0].name, "netuid"
        )
        self.assertEqual(
            [p.name for p in v11.resolve("bittensor.set_weights").params],
            ["netuid", "weights", "uids", "wallet", "hotkey", "mechid", "version_key", "network", "retries"],
        )
        self.assertIn(
            "self_hotkey_ss58", [p.name for p in v11.resolve("bittensor.http_auth.verify").params]
        )
        self.assertEqual([p.name for p in v11.resolve("bittensor.Wallet").params], ["name", "hotkey", "path"])

    def test_v11_metagraph_keys_and_removed_names(self) -> None:
        v11 = self.v11
        self.assertEqual(v11.resolve("bittensor.Metagraph.hotkeys").kind, "property")
        self.assertIsNone(v11.resolve("bittensor.Metagraph.S"))
        self.assertEqual(v11.resolve("bittensor.sp_core.Keypair").kind, "external")
        self.assertIsNone(v11.resolve("bittensor.logging"))
        self.assertFalse(v11.is_module("bittensor.core"))
        self.assertTrue(
            {"AsyncSubtensor", "axon", "Synapse", "logging", "Config", "Keypair"}
            <= set(v11.removed_v10())
        )

    def test_v11_names_created_at_import_time(self) -> None:
        v11 = self.v11
        # bittensor/__init__.py: globals().update({cls.__name__: cls for every @register intent})
        for name, module in (
            ("SetWeights", "weights"), ("CommitWeights", "weights"),
            ("ServeAxon", "serving"), ("ResetAxon", "serving"),
        ):
            found = v11.resolve(f"bittensor.{name}")
            self.assertEqual((found.kind, found.qualname), ("class", f"bittensor.intents.{module}.{name}"))
        self.assertIsNone(v11.resolve("bittensor.Nonexistent"))
        # bittensor/keyfiles.py: a module __getattr__ re-exports Wallet lazily
        self.assertEqual(v11.resolve("bittensor.keyfiles.Wallet").kind, "dynamic")

    def test_attributes_set_by_tuple_unpacking(self) -> None:
        # 11.3.16 client.py: self.network, self.endpoint = resolve_endpoint(network)
        for name in ("network", "endpoint"):
            self.assertEqual(self.v11.resolve(f"bittensor.Client.{name}").kind, "attribute", name)
        # 10.5.0: self.network, self.chain_endpoint = determine_chain_endpoint_and_network(network)
        for owner in ("Subtensor", "AsyncSubtensor"):
            for name in ("network", "chain_endpoint"):
                found = self.v10.resolve(f"bittensor.{owner}.{name}")
                self.assertEqual(found and found.kind, "attribute", f"{owner}.{name}")

    def test_a_submodule_behind_a_same_named_alias_still_resolves(self) -> None:
        # 11.3.16 __init__.py runs `from .wallet import Wallet` and later `wallet = Wallet`:
        # the attribute bittensor.wallet is the class, yet `from bittensor.wallet import
        # Wallet` (the migration guide's own form) imports the module.
        self.assertEqual(self.v11.resolve("bittensor.wallet").kind, "class")
        wallet = self.v11.resolve("bittensor.wallet.Wallet")
        self.assertIsNotNone(wallet)
        self.assertEqual((wallet.kind, wallet.qualname), ("class", "bittensor.wallet.Wallet"))
        self.assertIsNone(self.v11.resolve("bittensor.wallet.add_args"))

    def test_v10_surface(self) -> None:
        v10 = self.v10
        self.assertEqual(
            v10.resolve("bittensor.core.subtensor.Subtensor.get_uid_for_hotkey_on_subnet").kind,
            "method",
        )
        self.assertEqual(
            [
                p.name
                for p in v10.resolve(
                    "bittensor.utils.btlogging.loggingmachine.LoggingMachine.info"
                ).params
            ],
            ["msg", "prefix", "suffix", "args", "stacklevel", "kwargs"],
        )
        self.assertTrue(v10.is_module("bittensor.core.axon"))
        self.assertEqual(v10.removed_v10(), {})
