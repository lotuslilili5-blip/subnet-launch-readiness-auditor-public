"""The v10→v11 rule catalogue: every reference must exist in the pinned SDK indexes."""

from __future__ import annotations

import json
import re
import unittest

from auditor.migrate.rules import (
    CHANGED_MEMBERS,
    GUIDE_ONLY_METHODS,
    METAGRAPH_ATTRS,
    METAGRAPH_REFS,
    MODULE_ADVICE,
    MOVED_SYMBOLS,
    NAME_ADVICE,
    NEURON_STACK,
    NEURON_TARGETS,
    REMOVED_RULES,
    RULES,
    SUBTENSOR_METHODS,
    SUPERSEDED_PACKAGES,
    WALLET_PACKAGE,
    WALLET_SYMBOLS,
    wallet_entry,
)
from auditor.migrate.sdkindex import DATA_DIR, SdkIndex
from auditor.secrets import safe_snippet

IDX10 = SdkIndex.load("10.5.0")
IDX11 = SdkIndex.load("11.3.16")

MUST_HAVE = (
    "metagraph get_current_block set_weights get_uid_for_hotkey_on_subnet get_commitment "
    "set_commitment query_subtensor get_block_hash is_hotkey_registered get_metagraph_info "
    "sign_and_send_extrinsic get_hotkey_owner get_balance get_stake substrate chain_endpoint"
).split()


class RuleCatalogueTests(unittest.TestCase):
    def test_every_reference_resolves(self) -> None:
        for rule in RULES.values():
            self.assertEqual(rule.id[0], rule.tier, rule.id)
            if rule.v10_ref:
                self.assertIsNotNone(IDX10.resolve(rule.v10_ref), rule.id)
            if rule.v11_ref and rule.v11_ref.startswith("removed:"):
                self.assertIn(rule.v11_ref[8:], IDX11.removed_v10(), rule.id)
            elif rule.v11_ref:
                self.assertIsNotNone(IDX11.resolve(rule.v11_ref), rule.id)
            if rule.tier == "A":
                self.assertTrue(rule.v10_ref and rule.v11_ref, rule.id)

    def test_method_maps(self) -> None:
        for name in MUST_HAVE:
            self.assertIn(name, SUBTENSOR_METHODS)
        for name, mapping in SUBTENSOR_METHODS.items():
            self.assertIn(IDX10.resolve(mapping.v10_ref).kind, ("method", "attribute"), name)
            self.assertIsNone(IDX11.resolve(f"bittensor.Subtensor.{name}"), name)
            if mapping.v11_ref:
                self.assertIsNotNone(IDX11.resolve(mapping.v11_ref), name)
            else:
                self.assertTrue(mapping.v11 is None and mapping.note, name)

    def test_rows_quoted_from_the_guide_name_their_source(self) -> None:
        # their arguments and results were not compared with 10.x, so they cite the guide
        for name in GUIDE_ONLY_METHODS:
            mapping = SUBTENSOR_METHODS[name]
            self.assertTrue(mapping.note.startswith("The migration guide "), name)
            self.assertIsNone(mapping.v11, name)
            if mapping.v11_ref is None:
                self.assertTrue(mapping.suggestion, name)

    def test_changed_members_exist_in_both_versions(self) -> None:
        for name, mapping in CHANGED_MEMBERS.items():
            self.assertEqual(IDX10.resolve(mapping.v10_ref).kind, "method", name)
            self.assertIsNotNone(IDX11.resolve(f"bittensor.Subtensor.{name}"), name)
            self.assertIsNotNone(IDX11.resolve(mapping.v11_ref), name)
            self.assertNotIn(name, SUBTENSOR_METHODS)

    def test_a_template_passes_its_arguments_to_its_11_target(self) -> None:
        # the scanner checks a call's arguments against v11_ref before it fills {args}
        for name, mapping in {**SUBTENSOR_METHODS, **CHANGED_MEMBERS}.items():
            if mapping.v11 is None or "{args}" not in mapping.v11:
                continue
            self.assertIsNotNone(mapping.v11_ref, name)
            callee = mapping.v11_ref.rsplit(".", 1)[1]
            self.assertIn(f".{callee}({{args}}", mapping.v11, name)
            self.assertEqual(IDX11.resolve(mapping.v11_ref).kind, "method", name)

    def test_metagraph_attrs_are_v10_only(self) -> None:
        self.assertNotIn("hotkeys", METAGRAPH_ATTRS)
        self.assertNotIn("coldkeys", METAGRAPH_ATTRS)
        for attr in METAGRAPH_ATTRS:
            self.assertIsNone(IDX11.resolve(f"bittensor.Metagraph.{attr}"), attr)
            self.assertIsNotNone(IDX10.resolve(f"bittensor.Metagraph.{attr}"), attr)

    def test_moved_symbols_resolve(self) -> None:
        for old, (new, note) in MOVED_SYMBOLS.items():
            self.assertIsNotNone(IDX10.resolve(old), old)
            self.assertIsNotNone(IDX11.resolve(new), new)
            if IDX11.resolve(new).kind == "external":
                self.assertIn("bittensor-core", note)

    def test_every_removed_v11_name_has_a_rule(self) -> None:
        self.assertEqual(set(REMOVED_RULES), set(IDX11.removed_v10()))
        for name, rule_id in REMOVED_RULES.items():
            self.assertIn(rule_id, RULES, name)

    def test_wallet_symbols_resolve(self) -> None:
        # bittensor_wallet names map to an 11.3 path, or to no single path and a note
        for old, (new, note) in WALLET_SYMBOLS.items():
            self.assertTrue(old.startswith(f"{WALLET_PACKAGE}."), old)
            if new is None:
                self.assertTrue(note, old)
            else:
                self.assertIsNotNone(IDX11.resolve(new), new)

    def test_every_wallet_name_10_5_0_reaches_has_an_entry(self) -> None:
        data = json.loads((DATA_DIR / "bittensor-10.5.0.json").read_text(encoding="utf-8"))
        reached = {
            entry["ref"]
            for module in data["modules"]
            for entry in module["names"]
            if entry["kind"] == "external"
            and entry["ref"].startswith(f"{WALLET_PACKAGE}.")
            and not entry["ref"].startswith(f"{WALLET_PACKAGE}.{WALLET_PACKAGE}.")  # native module
        }
        self.assertIn("bittensor_wallet.keypair.Keypair", reached)
        for target in sorted(reached):
            self.assertIsNotNone(wallet_entry(target.split(".")), target)

    def test_no_catalogue_text_is_redacted(self) -> None:
        # findings pass messages through the secret redactor; a note that looks secret
        # (a dev key URI, say) would reach the reader as <redacted>
        texts = [rule.suggestion for rule in RULES.values()]
        texts += [mapping.note for mapping in SUBTENSOR_METHODS.values()]
        texts += [mapping.note for mapping in CHANGED_MEMBERS.values()]
        texts += [note for _target, note in MOVED_SYMBOLS.values()]
        texts += [note for _target, note in WALLET_SYMBOLS.values()]
        texts += list(SUPERSEDED_PACKAGES.values())
        texts += list(MODULE_ADVICE.values())
        texts += [advice for _target, advice in NAME_ADVICE.values()]
        for text in texts:
            self.assertNotEqual(safe_snippet(text, limit=len(text) + 1), "<redacted>", text)

    def test_advice_for_a_name_leads_to_names_that_11_has(self) -> None:
        for old, (target, advice) in NAME_ADVICE.items():
            self.assertIsNotNone(IDX10.resolve(old), old)
            self.assertIsNone(IDX11.resolve(old), old)
            self.assertNotIn(old, MOVED_SYMBOLS)
            named = [target] if target else []
            named += re.findall(r"\bbittensor(?:\.\w+)+", advice)
            named += [f"bittensor.Subtensor{path}" for path in re.findall(r"\bsubtensor((?:\.\w+)+)", advice)]
            for name in named:
                self.assertIsNotNone(IDX11.resolve(name), f"{old}: {name}")

    def test_module_advice_names_dead_10_modules(self) -> None:
        for module in MODULE_ADVICE:
            self.assertTrue(IDX10.is_module(module), module)
            self.assertIsNone(IDX11.resolve(module), module)

    def test_neuron_and_metagraph_refs_exist(self) -> None:
        self.assertEqual(set(NEURON_TARGETS), set(NEURON_STACK))
        for name, ref in NEURON_TARGETS.items():
            if ref is not None:
                self.assertIsNotNone(IDX11.resolve(ref), name)
        for name, ref in METAGRAPH_REFS.items():
            self.assertIn(name, METAGRAPH_ATTRS)
            self.assertIsNotNone(IDX11.resolve(ref), name)
        per_neuron = {name for name, text in METAGRAPH_ATTRS.items() if text.startswith("[n.")}
        self.assertLessEqual(per_neuron, set(METAGRAPH_REFS))
