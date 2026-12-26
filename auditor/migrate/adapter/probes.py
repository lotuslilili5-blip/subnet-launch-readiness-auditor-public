"""Ask a chain the same questions through the bittensor 10 API and write down the answers.

`migrate prove` runs this script twice at one block, under bittensor 10.5.0 and
under 11.3, and compares the two files it writes. Both runs import
`bittensor_v10` from this folder. Under 10.5.0 that module hands every name to
the installed SDK, so that run is answered by v10 itself.

It only reads. No wallet is opened and no key of yours is used.

    python probes.py --network local --netuid 2 --out v10.json
    python probes.py --network local --inputs v10.json --out v11.json
"""

import argparse
import ast
import asyncio
import contextlib
import dataclasses
import datetime
import hashlib
import importlib
import inspect
import io
import itertools
import json
import logging
import operator
import os
import re
import sys
import tempfile
import time
import typing
import warnings
from pathlib import Path

# A valid address nobody holds the key for: blake2b-256 of "slra: nobody".
NOBODY = "5DSp6Tq3Neby2p7V9XDTwB5nPS9msJtUNUXKeiQBegK6t4XJ"
MISSING_NETUID = 9999

# Helpers that take the client. They were written for the blocking one.
WITH_CLIENT = (
    "process_weights_for_netuid(np.arange(6), np.arange(6, dtype='float32'), netuid, client)",
    "process_weights_for_netuid(np.array([1, 3]), np.array([0.9, 0.1]), netuid, client, exclude_quantile=20000)",
    "process_weights_for_netuid(np.array([1, 3]), np.array([0.9, 0.1]), netuid, client, client.metagraph(netuid))",
    "process_weights_for_netuid(np.arange(6), np.zeros(6), netuid, client)",
    "grouped(client, netuid)",
)

# Every row is v10 code: a call on the client. The runner adds `block=block`.
# The names come from the inputs, which the first run picks and the second reuses.
READS = (
    # Any storage item, constant or runtime API, by name
    "get_hyperparameter('Tempo', netuid)",
    "get_hyperparameter('Kappa', netuid)",
    "get_hyperparameter('Tempo', missing)",
    "query_constant('Balances', 'ExistentialDeposit')",
    "query_constant('SubtensorModule', 'InitialTempo')",
    "query_map('SubtensorModule', 'Uids', [netuid])",
    "query_map('SubtensorModule', 'NetworksAdded')",
    "query_map_subtensor('Keys', [netuid])",
    "query_map_subtensor('Weights', [netuid])",
    "query_map_subtensor('Axons', [netuid])",
    "query_module('System', 'Account', [coldkey])",
    "query_module('Timestamp', 'Now')",
    "query_subtensor('Owner', [hotkey])",
    "query_subtensor('ValidatorTrust', [netuid])",
    "query_subtensor('SubnetTAO', [netuid])",
    "query_subtensor('Axons', [netuid, miner])",
    "query_subtensor('Uids', [netuid, nobody])",
    "query_subtensor('SubnetIdentitiesV3', [netuid])",
    "query_subtensor('TokenSymbol', [netuid])",
    "query_subtensor('SubnetMovingPrice', [netuid])",
    "query_runtime_api('SubnetInfoRuntimeApi', 'get_subnet_state', [netuid])",
    "query_runtime_api('NeuronInfoRuntimeApi', 'get_neuron_lite', [netuid, uid])",
    "state_call('SubnetRegistrationRuntimeApi_get_network_registration_cost', '0x')",
    # Neurons and registration
    "neurons(netuid)",
    "neurons(missing)",
    "neurons_lite(netuid)",
    "neurons_lite(missing)",
    "neuron_for_uid(uid, netuid)",
    "neuron_for_uid(miner_uid, netuid)",
    "neuron_for_uid(None, netuid)",
    "neuron_for_uid(999, netuid)",
    "get_neuron_for_pubkey_and_subnet(hotkey, netuid)",
    "get_neuron_for_pubkey_and_subnet(nobody, netuid)",
    "get_uid_for_hotkey_on_subnet(hotkey, netuid)",
    "get_uid_for_hotkey_on_subnet(nobody, netuid)",
    "get_netuids_for_hotkey(hotkey)",
    "get_netuids_for_hotkey(nobody)",
    "is_hotkey_registered(hotkey)",
    "is_hotkey_registered(nobody)",
    "is_hotkey_registered(hotkey, netuid)",
    "is_hotkey_registered(nobody, netuid)",
    "is_hotkey_registered_any(hotkey)",
    "is_hotkey_registered_on_subnet(hotkey, netuid)",
    "is_hotkey_registered_on_subnet(nobody, netuid)",
    "is_hotkey_delegate(hotkey)",
    "is_hotkey_delegate(nobody)",
    "does_hotkey_exist(hotkey)",
    "does_hotkey_exist(nobody)",
    "get_hotkey_owner(hotkey)",
    "get_hotkey_owner(nobody)",
    "get_owned_hotkeys(coldkey)",
    "get_owned_hotkeys(nobody)",
    "get_neuron_certificate(hotkey, netuid)",
    "get_all_neuron_certificates(netuid)",
    "query_identity(coldkey)",
    "query_identity(second_coldkey)",
    "query_identity(nobody)",
    # Weights, bonds and epochs
    "weights(netuid)",
    "weights(netuid, 1)",
    "weights(missing)",
    "bonds(netuid)",
    "bonds(netuid, 1)",
    "blocks_since_last_step(netuid)",
    "blocks_since_last_update(netuid, uid)",
    "blocks_since_last_update(netuid, miner_uid)",
    "blocks_until_next_epoch(netuid)",
    "get_next_epoch_start_block(netuid)",
    "get_last_epoch_block(netuid)",
    "get_pending_epoch_at(netuid)",
    "get_subnet_epoch_index(netuid)",
    "get_epoch_schedule_state(netuid)",
    "get_admin_freeze_window()",
    "is_in_admin_freeze_window(netuid)",
    "is_in_admin_freeze_window(0)",
    "get_last_bonds_reset(netuid, hotkey)",
    "get_last_commitment_bonds_reset_block(netuid, uid)",
    "get_timelocked_weight_commits(netuid)",
    "commit_reveal_enabled(netuid)",
    "get_subnet_reveal_period_epochs(netuid)",
    "weights_rate_limit(netuid)",
    "min_allowed_weights(netuid)",
    "max_weight_limit(netuid)",
    "max_weight_limit(missing)",
    "get_mechanism_count(netuid)",
    "get_mechanism_emission_split(netuid)",
    "get_mechanism_emission_split(other_netuid)",
    # Subnets
    "subnet(netuid)",
    "subnet(0)",
    "subnet(missing)",
    "all_subnets()",
    "subnet_exists(netuid)",
    "subnet_exists(missing)",
    "subnetwork_n(netuid)",
    "is_subnet_active(netuid)",
    "is_subnet_active(other_netuid)",
    "get_subnet_info(netuid)",
    "get_subnet_info(missing)",
    "get_all_subnets_info()",
    "get_all_subnets_netuid()",
    "get_total_subnets()",
    "get_subnet_hyperparameters(netuid)",
    "get_subnet_hyperparameters(missing)",
    "get_subnet_owner_hotkey(netuid)",
    "get_subnet_validator_permits(netuid)",
    "get_subnet_price(netuid)",
    "get_subnet_price(0)",
    "get_subnet_prices()",
    "get_subnet_burn_cost()",
    "get_start_call_delay()",
    "get_metagraph_info(netuid)",
    "get_metagraph_info(netuid, 1)",
    "get_metagraph_info(netuid, 0, [0, 2, 52, 53, 54])",
    "get_metagraph_info(missing)",
    "get_all_metagraphs_info()",
    "get_all_metagraphs_info(True)",
    "tempo(netuid)",
    "tempo(missing)",
    "difficulty(netuid)",
    "recycle(netuid)",
    "immunity_period(netuid)",
    "tx_rate_limit()",
    "get_activity_cutoff_factor_milli(netuid)",
    "get_max_activity_cutoff_factor_milli()",
    "get_min_activity_cutoff_factor_milli()",
    "get_max_tempo()",
    "get_min_tempo()",
    "get_max_epochs_per_block()",
    "get_owner_hyperparam_rate_limit()",
    "get_ema_tao_inflow(netuid)",
    "get_all_ema_tao_inflow()",
    # Stake, balances and delegates
    "get_balance(coldkey)",
    "get_balance(nobody)",
    "get_balances(coldkey, nobody)",
    "get_existential_deposit()",
    "get_stake(coldkey, hotkey, netuid)",
    "get_stake(nobody, hotkey, netuid)",
    "get_stake_for_coldkey_and_hotkey(coldkey, hotkey)",
    "get_stake_info_for_coldkey(coldkey)",
    "get_stake_info_for_coldkey(nobody)",
    "get_stake_info_for_coldkeys([coldkey, nobody])",
    "get_stake_for_hotkey(hotkey, netuid)",
    "get_hotkey_stake(hotkey, netuid)",
    "get_stake_weight(netuid)",
    "get_staking_hotkeys(coldkey)",
    "get_staking_hotkeys(nobody)",
    "get_auto_stakes(coldkey)",
    "get_stake_availability_for_coldkeys([coldkey, nobody])",
    "get_stake_availability_for_coldkeys([coldkey], [netuid])",
    "get_stake_add_fee(tao, netuid)",
    "get_unstake_fee(netuid, alpha)",
    "get_stake_movement_fee(netuid, other_netuid, alpha)",
    "sim_swap(0, netuid, tao)",
    "sim_swap(netuid, 0, alpha)",
    "sim_swap(netuid, other_netuid, alpha)",
    "get_children(hotkey, netuid)",
    "get_children(second, netuid)",
    "get_children(nobody, netuid)",
    "get_children_pending(hotkey, netuid)",
    "get_children_pending(second, netuid)",
    "get_parents(hotkey, netuid)",
    "get_parents(miner, netuid)",
    "get_delegates()",
    "get_delegated(coldkey)",
    "get_delegate_by_hotkey(hotkey)",
    "get_delegate_by_hotkey(nobody)",
    "get_delegate_identities()",
    "get_delegate_take(hotkey)",
    "get_delegate_take(second)",
    "get_delegate_take(nobody)",
    # Commitments
    "get_commitment(netuid, uid)",
    "get_commitment(netuid, miner_uid)",
    "get_commitment_metadata(netuid, miner)",
    "get_commitment_metadata(netuid, nobody)",
    "get_all_commitments(netuid)",
    "get_revealed_commitment(netuid, uid)",
    "get_revealed_commitment_by_hotkey(netuid, hotkey)",
    "get_all_revealed_commitments(netuid)",
    # Blocks
    "get_block_info()",
    "get_timestamp()",
    "filter_netuids_by_registered_hotkeys([netuid, 0, other_netuid], [netuid], [])",
)
# Calls that take no block or name it themselves.
PLAIN = (
    "get_block_hash(block)",
    "get_block_hash(block + 10_000_000)",
    "determine_block_hash(block)",
    "get_minimum_required_stake()",
    "is_fast_blocks()",
)
METAGRAPHS = (
    "metagraph(netuid)",
    "metagraph(netuid, lite=False)",
    "metagraph(netuid, mechid=1, lite=False)",
    "metagraph(missing)",
)
METAGRAPH_FIELDS = (
    "netuid mechid network lite n block version uids S AS TS C T I E D Tv B W weights bonds stake "
    "alpha_stake tao_stake total_stake ranks trust consensus validator_trust incentive emission "
    "dividends active last_update validator_permit hotkeys coldkeys addresses axons neurons name "
    "symbol network_registered_at num_uids max_uids identities identity pruning_score "
    "block_at_registration tao_dividends_per_hotkey alpha_dividends_per_hotkey last_step tempo "
    "blocks_since_last_step owner_hotkey owner_coldkey hparams pool emissions mechanism_count "
    "emissions_split"
).split()
# Too much data for one question on a public chain; asked with --all.
HEAVY = frozenset(
    ("get_all_metagraphs_info()", "get_all_metagraphs_info(True)", "get_delegates()")
    + ("is_hotkey_delegate(hotkey)", "is_hotkey_delegate(nobody)")
)

# No chain needed. `tmp` is an empty folder; key material is the public //Alice test key.
OBJECTS = (
    "Balance(1_500_000_000)",
    "Balance(1.5)",
    "Balance.from_tao(1.5)",
    "Balance.from_tao(0.1 + 0.2)",
    "Balance.from_float(1.25, netuid=3)",
    "Balance.from_rao(7)",
    "Balance.from_rao(7, netuid=2)",
    "Balance.from_rao(-5)",
    "tao(1.5)",
    "rao(7)",
    "str(Balance.from_tao(1234567.891))",
    "repr(Balance.from_tao(0))",
    "str(Balance.from_tao(1.5).set_unit(1))",
    "str(Balance.from_rao(1).set_unit(64))",
    "[Balance.get_unit(n) for n in range(0, 130)]",
    "Balance.from_tao(1.5).tao",
    "Balance.from_tao(1.5).rao",
    "int(Balance.from_tao(1.5))",
    "float(Balance.from_tao(1.5))",
    "bool(Balance(0))",
    "Balance.from_tao(1) + Balance.from_rao(5)",
    "Balance.from_tao(1) + 5",
    "5 + Balance.from_tao(1)",
    "Balance.from_tao(1) - Balance.from_tao(3)",
    "5 - Balance.from_tao(1)",
    "Balance.from_tao(1) * 1.5",
    "2 * Balance.from_tao(1)",
    "Balance.from_tao(1) * Balance.from_rao(2)",
    "Balance.from_tao(1) / 3",
    "Balance.from_tao(1) / Balance.from_tao(4)",
    "3 / Balance.from_rao(2)",
    "Balance.from_tao(1) // 3",
    "10_000_000_000 // Balance.from_tao(3)",
    "-Balance.from_tao(1)",
    "+Balance.from_tao(1)",
    "abs(Balance.from_rao(-5))",
    "Balance.from_tao(1) == 1_000_000_000",
    "Balance.from_tao(1) == Balance.from_tao(1).set_unit(5)",
    "Balance.from_tao(1) == None",
    "Balance.from_tao(1) != 'x'",
    "Balance.from_tao(1) < Balance.from_tao(2)",
    "Balance.from_tao(1) >= 1_000_000_000",
    "Balance.from_tao(1) > 0.5",
    "Balance.from_tao(1) + Balance.from_rao(1, netuid=2)",
    "[[compare(Balance.from_rao(5), other) for compare in COMPARE] for other in (4, 5, 6, 5.5)]",
    "[[compare(Balance.from_rao(5), Balance.from_rao(other)) for compare in COMPARE] for other in (4, 5, 6)]",
    "[[outcome(compare, Balance.from_rao(5), other) for compare in COMPARE] for other in ('x', None, [1])]",
    "[outcome(compare, Balance.from_rao(5), Balance.from_rao(5, netuid=2)) for compare in COMPARE]",
    "[outcome(compute, Balance.from_rao(7), other) for compute in COMPUTE for other in (2, 2.5, 0, 'x', None)]",
    "[outcome(compute, other, Balance.from_rao(7)) for compute in COMPUTE for other in (20, 2.5, 'x', None)]",
    "[outcome(compute, Balance.from_rao(7, 2), Balance.from_rao(2, 2)) for compute in COMPUTE]",
    "[outcome(compute, Balance.from_rao(7), Balance.from_rao(0)) for compute in COMPUTE]",
    "[Balance.get_unit(netuid) for netuid in (0, 1, 2, len(UNITS) - 1, len(UNITS), len(UNITS) + 1, 2 * len(UNITS), 5000)]",
    "Balance.from_tao(1) + 'x'",
    "sum([Balance.from_tao(1), Balance.from_tao(2)], Balance(0))",
    "max(Balance.from_tao(1), Balance.from_tao(2))",
    "sorted([Balance.from_rao(3), Balance.from_rao(1)])",
    "Balance.from_tao(1).to_dict()",
    "f'{Balance.from_tao(1)}'",
    "check_balance_amount(1.5)",
    "check_balance_amount(None)",
    "utils.u16_normalized_float(32767)",
    "utils.u64_normalized_float(2**63)",
    "utils.ss58_to_vec_u8(ALICE)",
    "utils.strtobool('yes')",
    "utils.strtobool('0')",
    "utils.strtobool('maybe')",
    "utils.is_valid_ss58_address(ALICE)",
    "utils.is_valid_ss58_address(ALICE[:-1] + 'x')",
    "utils.is_valid_ss58_address('')",
    "utils.is_valid_bittensor_address_or_public_key(ALICE)",
    "utils.is_valid_bittensor_address_or_public_key('nope')",
    "utils.is_valid_bittensor_address_or_public_key(b'\\x01' * 32)",
    "utils.get_mechid_storage_index(5, 0)",
    "utils.get_mechid_storage_index(5, 1)",
    "utils.hex_to_bytes('0x0102')",
    "utils.get_hash('x')",
    "utils.get_hash('é', encoding='latin-1')",
    "utils.ss58_address_to_bytes(ALICE)",
    "utils.ss58_to_hex(ALICE)",
    "utils.hex_to_ss58('0x' + '11' * 32)",
    "utils.float_to_u64(0.25)",
    "utils.float_to_u64(1)",
    "utils.float_to_u64(1.5)",
    "utils.get_netuid_and_mechid_by_storage_index(4101)",
    "utils.get_mechid_storage_index(5, 99)",
    "utils.decode_hex_identity_dict({'name': '0x6162', 'web': b'cd', 'info': {'Raw3': 'xyz'}})",
    "utils.get_explorer_url_for_network('finney', '0xab', settings.NETWORK_EXPLORER_MAP)",
    "utils.validate_chain_endpoint('ws://x:1')",
    "utils.validate_chain_endpoint('http://x:1')",
    "utils.validate_max_attempts(0, ExtrinsicResponse(False, 'n'))",
    "utils.determine_chain_endpoint_and_network('archive')",
    "utils.determine_chain_endpoint_and_network('local')",
    "utils.determine_chain_endpoint_and_network('nonsense')",
    "utils.format_error_message({'type': 'Module', 'name': 'TooFast', 'docs': ['Too fast.']})",
    "utils.format_error_message({'code': 1010, 'message': 'Invalid Transaction', 'data': 'x'})",
    "utils.format_error_message({'code': 1010, 'message': 'Invalid', 'data': 'Custom error: 6'})",
    "utils.format_error_message(ValueError('odd'))",
    "utils.format_error_message('text')",
    "utils.determine_chain_endpoint_and_network('finney')",
    "utils.determine_chain_endpoint_and_network('test')",
    "utils.determine_chain_endpoint_and_network('ws://127.0.0.1:9944')",
    "utils.determine_chain_endpoint_and_network('10.0.0.1:9944')",
    "utils.determine_chain_endpoint_and_network(None)",
    "utils.networking.int_to_ip(134744072)",
    "utils.networking.int_to_ip(42540766411282592856903984951653826561)",
    "utils.networking.ip_to_int('8.8.8.8')",
    "utils.networking.ip_to_int('2001:db8::1')",
    "utils.networking.ip_version('8.8.8.8')",
    "utils.networking.ip_version('2001:db8::1')",
    "utils.networking.ip__str__(4, '8.8.8.8', 80)",
    "utils.networking.ip_to_int('nope')",
    "utils.networking.get_formatted_ws_endpoint_url('127.0.0.1:9944')",
    "utils.weight_utils.normalize_max_weight(np.array([0.1, 0.2, 0.7], dtype=np.float32), 0.4)",
    "utils.weight_utils.normalize_max_weight(np.zeros(3, dtype=np.float32), 0.4)",
    "utils.weight_utils.normalize_max_weight(np.arange(50, dtype=np.float32), 0.05)",
    "utils.weight_utils.convert_weights_and_uids_for_emit(np.array([0, 3]), np.array([0.2, 0.8]))",
    "utils.weight_utils.convert_weights_and_uids_for_emit(np.array([0, 3]), np.array([-1.0, 1]))",
    "utils.weight_utils.convert_weights_and_uids_for_emit(np.array([0]), np.array([0.2, 0.8]))",
    "utils.weight_utils.convert_weights_and_uids_for_emit([0, 1, 2], [0, 0.5, 0.25])",
    "utils.weight_utils.generate_weight_hash(alice.ss58_address, 2, [0, 3], [10, 65535], 7, [1, 2])",
    "utils.weight_utils.generate_weight_hash(alice.ss58_address, 2, [0, 3], [0.2, 0.8], 7, [1, 2])",
    "utils.weight_utils.generate_weight_hash(alice.ss58_address, 2, [0, 3], [1, 65536], 7, [1, 2])",
    "utils.weight_utils.generate_weight_hash(alice.ss58_address, 2, list(range(100)), [5] * 100, 7, [1])",
    "utils.weight_utils.convert_weight_uids_and_vals_to_tensor(5, [0, 3], [10, 30])",
    "utils.weight_utils.convert_bond_uids_and_vals_to_tensor(5, [0, 3], [10, 30])",
    "utils.weight_utils.convert_root_weight_uids_and_vals_to_tensor(4, [0, 2], [10, 30], [0, 1, 2])",
    "utils.weight_utils.process_weights(np.arange(6), np.array([0, 1, 2, 3, 4, 5], dtype=np.float32), 6, 1, 1.0)",
    "utils.weight_utils.process_weights(np.arange(6), np.array([0, 1, 2, 3, 4, 5], dtype=np.float32), 6, 1, 0.3, 13107)",
    "utils.weight_utils.process_weights(np.arange(3), np.zeros(3, dtype=np.float32), 6, 1, 0.5)",
    "utils.weight_utils.process_weights(np.arange(3), np.array([0, 0, 1], dtype=np.float32), 6, 2, 0.5)",
    "utils.weight_utils.convert_and_normalize_weights_and_uids([0, 1], [0.2, 0.6])",
    "utils.weight_utils.convert_and_normalize_weights_and_uids(np.array([4, 1]), np.array([2, 6]))",
    "utils.weight_utils.generate_weight_hash(ALICE, 2, [0, 1], [10, 65535], 10005000, [1, 2])",
    "utils.weight_utils.convert_maybe_split_to_u16([1, 3])",
    "utils.weight_utils.convert_maybe_split_to_u16([])",
    "settings.version_as_int",
    "settings.NETWORKS",
    "settings.NETWORK_MAP",
    "settings.REVERSE_NETWORK_MAP",
    "settings.DEFAULT_PERIOD",
    "settings.DEFAULT_NETWORK",
    "settings.FINNEY_ENTRYPOINT",
    "settings.BLOCKTIME",
    "settings.TAO_SYMBOL",
    "settings.RAO_SYMBOL",
    "settings.TAO_APP_BLOCK_EXPLORER",
    "settings.ROOT_TAO_STAKE_WEIGHT",
    "settings.DEFAULTS",
    "settings.TYPE_REGISTRY",
    "get_transfer_fn_params(Balance.from_tao(1.5), ALICE, True), get_transfer_fn_params(Balance(7), ALICE, False)",
    "get_transfer_fn_params(None, ALICE, True), get_transfer_fn_params(None, ALICE, False)",
    "Keypair.create_from_uri('//Alice').ss58_address",
    "Keypair.create_from_uri('//Alice').public_key",
    "Keypair.create_from_uri('//Alice').crypto_type",
    "Keypair.create_from_uri('//Alice').ss58_format",
    "str(Keypair.create_from_uri('//Alice'))",
    "Keypair(ss58_address=ALICE).public_key",
    "Keypair(ss58_address=ALICE).ss58_address",
    "Keypair(public_key='0x' + '11' * 32).ss58_address",
    "Keypair(ss58_address='nope')",
    "Keypair(ALICE).ss58_address",
    "Keypair(ALICE, '0x' + '11' * 32).ss58_address",
    "Keypair(public_key='11' * 32).public_key",
    "Keypair()",
    "Keypair(private_key='0x' + '33' * 32)",
    "Keypair(ss58_address='')",
    "Keypair(public_key='11' * 31)",
    "Keypair(public_key=b'1' * 32)",
    "Keypair(ALICE, crypto_type=0).crypto_type",
    "Keypair.create_from_uri('//Alice', 0).ss58_address",
    "Keypair.create_from_uri('nonsense')",
    "Keypair.create_from_mnemonic('a b')",
    "Keypair.create_from_mnemonic(WORDS, 42)",
    "Keypair.create_from_seed(b'2' * 32)",
    "Keypair.create_from_private_key('0x33')",
    "Keypair.generate_mnemonic(13)",
    "alice.private_key",
    "alice.seed_hex",
    "bool(alice), alice == alice, hash(alice) == hash(Keypair.create_from_uri('//Alice'))",
    "alice.verify(bytearray(b'text'), bytearray(alice.sign(bytearray(b'text'))))",
    "alice.verify('text', alice.sign('<Bytes>text</Bytes>'))",
    "alice.verify('text', alice.sign('text').hex())",
    "alice.verify('text', b'short')",
    "alice.verify('text', None)",
    "alice.verify('text', '0xzz')",
    "alice.verify(5, alice.sign('text'))",
    "alice.sign(5)",
    "alice.sign('0xzz')",
    "alice.encrypt(b'x')",
    "Keypair.create_from_uri('//Alice', 0).decrypt(Keypair.create_from_uri('//Alice', 0).encrypt(b'x'))",
    "Keypair.create_from_uri('//Bob', 0).decrypt(Keypair.encrypt_for(Keypair.create_from_uri('//Bob', 0).ss58_address, b'x'))",
    "Keypair.create_from_mnemonic(WORDS).ss58_address",
    "Keypair.create_from_seed('0x' + '22' * 32).ss58_address",
    "Keypair.create_from_uri(WORDS + '//hard/soft').ss58_address",
    "len(Keypair.generate_mnemonic().split())",
    "len(Keypair.generate_mnemonic(24).split())",
    "type(alice.sign('text')).__name__, len(alice.sign('text'))",
    "alice.verify('text', alice.sign('text'))",
    "alice.verify('text', '0x' + alice.sign('text').hex())",
    "alice.verify(b'text', alice.sign('text'))",
    "alice.verify('0x74657874', alice.sign(b'text'))",
    "alice.verify('other', alice.sign('text'))",
    "alice.verify('text', SIGNED_BY_V10)",
    "Keypair(ss58_address=ALICE).verify('text', '0x' + SIGNED_BY_V10.hex())",
    "Keypair(ss58_address=ALICE).sign('text')",
    "alice == Keypair.create_from_uri('//Alice')",
    "AxonInfo(0, '8.8.8.8', 80, 4, 'hot', 'cold')",
    "str(AxonInfo(0, '8.8.8.8', 80, 4, 'hot', 'cold'))",
    "AxonInfo(0, '8.8.8.8', 80, 4, 'hot', 'cold').is_serving",
    "AxonInfo(0, '0.0.0.0', 80, 4, 'hot', 'cold').is_serving",
    "AxonInfo(0, '8.8.8.8', 80, 4, 'hot', 'cold').ip_str()",
    "AxonInfo(0, '8.8.8.8', 80, 4, 'hot', 'cold').to_string()",
    "AxonInfo.from_string(AxonInfo(0, '8.8.8.8', 80, 4, 'hot', 'cold').to_string())",
    "AxonInfo(0, '8.8.8.8', 80, 4, 'h', 'c') == AxonInfo(9, '8.8.8.8', 80, 4, 'h', 'c')",
    "NeuronInfo.get_null_neuron()",
    "NeuronInfoLite.get_null_neuron()",
    "bool(ExtrinsicResponse(True, 'done'))",
    "list(ExtrinsicResponse(True, 'done'))",
    "ExtrinsicResponse(False, 'no')[1]",
    "ExtrinsicResponse(False, 'no') == (False, 'no')",
    "len(ExtrinsicResponse(True, 'done'))",
    "str(ExtrinsicResponse(True, 'done'))",
    "ExtrinsicResponse(True, 'done').as_dict()",
    "ExtrinsicResponse(True, 5)",
    "[response(**{name: 1}) == response() for name in RESPONSE]",
    "[response(**{name: 1}) == response(**{name: 1}) for name in RESPONSE]",
    "[response() == other for other in ((True, ''), [True, ''], (False, ''), (True, 'x'), (True,), 'x', None)]",
    "[outcome(response().__getitem__, index) for index in (0, 1, 2, -1)]",
    "issubclass(errors.NotDelegateError, errors.StakeError)",
    "issubclass(errors.StakeError, errors.ChainError)",
    "[c.__name__ for c in errors.ChainError.__mro__[:3]]",
    "errors.ChainError.from_error({'name': 'TxRateLimitExceeded', 'docs': ['Slow down.']})",
    "errors.ChainError.from_error({'name': 'Unheard', 'docs': ['Odd.']})",
    "utils.epoch_schedule.blocks_until_next_auto_epoch(1000, 360, 1010)",
    "utils.epoch_schedule.blocks_until_next_auto_epoch(1000, 0, 1010)",
    "utils.epoch_schedule.is_in_admin_freeze_window(tempo=360, pending_epoch_at=0, last_epoch_block=1000, block_number=1355, admin_freeze_window=10)",
    "str(Wallet())",
    "repr(Wallet(name='c', hotkey='h', path=tmp))",
    "Wallet('c', 'h', tmp).to_string()",
    "Wallet().path, Wallet(path='~/abc').path",
    "Wallet('x', 'y', '~/abc').coldkey_file.path",
    "Wallet('x', 'y', 'near').hotkeypub_file.path",
    "Wallet('a/b', 'h', tmp).coldkey_file.path",
    "Wallet(name='c', hotkey='h', path=tmp).coldkeypub.ss58_address",
    "Wallet(name='c', hotkey='h', path=tmp).coldkeypub.sign('x')",
    "Wallet(name='c', hotkey='h', path=tmp).hotkey.ss58_address",
    "Wallet(name='c', hotkey='h', path=tmp).coldkey.ss58_address",
    "Wallet(name='c', hotkey='h', path=tmp).get_coldkey().ss58_address",
    "Wallet(name='c', hotkey='h', path=tmp).unlock_hotkey().ss58_address",
    "Wallet(config=config('--wallet.name', 'c', '--wallet.hotkey', 'h', '--wallet.path', tmp)).hotkey_str",
    "str(Wallet('own', config=config('--wallet.name', 'c', '--wallet.path', tmp)))",
    "str(Wallet(config=Config()))",
    "Wallet('missing', 'h', tmp).hotkey",
    "Wallet('missing', 'h', tmp).coldkeypub",
    "Wallet('missing', 'h', tmp).get_hotkey()",
    "Wallet('missing', 'h', tmp).unlock_hotkey()",
    "Wallet('missing', 'h', tmp).unlock_coldkey()",
    "Wallet('missing', 'h', tmp).hotkey_file.get_keypair()",
    "Wallet('missing', 'h', tmp).hotkey_file.data",
    "str(Wallet('missing', 'h', tmp).hotkey_file)",
    "str(Wallet('c', 'h', tmp).coldkey_file)",
    "made('n1', 'create_new_coldkey', use_password=False, suppress=True)",
    "made('n2', 'create_new_hotkey', use_password=False, suppress=True)",
    "made('n3', 'create_new_hotkey', n_words=13, suppress=True)",
    "made('n4', 'create_if_non_existent', False, False, suppress=True)",
    "made('n4', 'create_if_non_existent', False, False, suppress=True)",
    "made('n5', 'create_coldkey_from_uri', '//Bob', use_password=False)",
    "Wallet('n5', 'h', tmp).coldkeypub.ss58_address",
    "made('n6', 'create_hotkey_from_uri', '//Bob')",
    "made('n7', 'regenerate_hotkey', mnemonic=WORDS, suppress=True)",
    "Wallet('n7', 'h', tmp).hotkey.ss58_address",
    "made('n8', 'regenerate_coldkey', mnemonic=WORDS, use_password=False, suppress=True)",
    "Wallet('n8', 'h', tmp).coldkey.ss58_address",
    "made('n9', 'regenerate_coldkeypub', ss58_address=ALICE)",
    "made('n9', 'regenerate_hotkeypub', public_key='0x' + '11' * 32)",
    "made('n9', 'regenerate_hotkey')",
    "made('p1', 'set_coldkey', alice, encrypt=False)",
    "made('p1', 'set_coldkey', alice, encrypt=False)",
    "made('p1', 'set_hotkey', alice)",
    "made('p1', 'set_hotkey', alice, overwrite=True)",
    "Keyfile(tmp + '/one/key').set_keypair(alice, encrypt=False), Keyfile(tmp + '/one/key').keypair.ss58_address",
    "Keyfile(tmp + '/one/key').is_readable(), Keyfile(tmp + '/one/key').is_writable()",
    "Keyfile('~/some/key').path",
    "config()",
    "config('--wallet.name', 'me', '--logging.debug', '--subtensor.network', 'test', '--axon.port', '9')",
    "config('--netuid', '7').netuid",
    "config('--wallet.name', 'me').wallet.name",
    "config().is_set('wallet.name')",
    "config('--wallet.name', 'me').is_set('wallet.name')",
    "config('--wallet.name', 'me').to_dict()['wallet']",
    "str(config('--wallet.name', 'me'))",
    "said('info', 'a', 'b', 'c')",
    "said('warning', '[red]hot[/red] :white_heavy_check_mark:')",
    "said('error', 'x', prefix='P', suffix='S')",
    "said('success', {'a': 1})",
    "said('critical', 'x')",
    "said('debug', 'x')",
    "said('debug', 'x', level='debug')",
    "said('trace', 'x', level='trace')",
    "said('info', 'x', level='warning')",
    "said('exception', 'x')",
    "said('info', 'multi\\nline')",
    "said('info', None)",
    "said('success', 'x', prefix='[blue]P[/blue]')",
    "said('debug', 'x', level='trace')",
    "said('error', 'x', level='warning')",
    "levels()",
    "errors.SynapseDendriteNoneException().message",
    "errors.StakeError('x').args",
    "utils.format_error_message({'type': 'Module', 'name': 'NotRegistered'})",
    "chain_data.utils.decode_revealed_commitment(('0x0c616263', 9))",
    "chain_data.utils.decode_metadata({'info': {'fields': [{'Raw3': '0x616263'}]}})",
    "chain_data.utils.process_stake_data([(ALICE, 5)])",
    "UnlockStatus(True, 'x')",
    "SelectiveMetagraphIndex.all_indices()[:3], SelectiveMetagraphIndex(5)",
    "logging.get_config()",
    "logging.current_state_value",
    # Limits, addresses, folders and formats
    "RAOPERTAO, U16_MAX, U32_MAX, U64_MAX, GLOBAL_MAX_SUBNET_COUNT, SS58_FORMAT, SS58_ADDRESS_LENGTH",
    "DEFAULT_PERIOD, DEFAULT_MEV_PROTECTION, READ_ONLY, V_7_2_0, ALLOWED_DELTA, NANOSECONDS_IN_SECOND, BT_DOCS_LINK",
    "DEFAULT_ENDPOINT, FINNEY_TEST_ENTRYPOINT, ARCHIVE_ENTRYPOINT, LATENT_LITE_ENTRYPOINT, LOCAL_ENTRYPOINT",
    "[str(folder) for folder in (HOME_DIR, USER_BITTENSOR_DIR, WALLETS_DIR, MINERS_DIR)]",
    "units is UNITS, UNITS",
    "DENDRITE_ERROR_MAPPING, DENDRITE_DEFAULT_ERROR",
    "METAGRAPH_STATE_DICT_NDARRAY_KEYS, SELECTIVE_METAGRAPH_COMMITMENTS_OFFSET",
    "BITTENSOR_LOGGER_NAME, DATE_FORMAT, BASE_LOG_FORMAT, TRACE_LOG_FORMAT, DEFAULT_LOG_FORMAT, DEFAULT_TRACE_FORMAT",
    "DEFAULT_LOG_FILE_NAME, DEFAULT_LOG_BACKUP_COUNT, DEFAULT_MAX_ROTATING_LOG_FILE_SIZE",
    "LOG_FORMATS, LOG_TRACE_FORMATS, SUCCESS_LEVEL_NUM, TRACE_LEVEL_NUM, emoji_map, color_map, log_level_color_prefix",
    # Which `except` catches what, and what a class holds
    "bases(ChainError, ChainConnectionError, ChainTransactionError, ChainQueryError, BlacklistedException)",
    "bases(DelegateTakeTooHigh, DelegateTakeTooLow, DelegateTxRateLimitExceeded, DuplicateChild, HotKeyAccountNotExists)",
    "bases(IdentityError, InvalidChild, MetadataError, NominationError, NonAssociatedColdKey, NotDelegateError)",
    "bases(NotEnoughStakeToSetChildkeys, NotRegisteredError, NotVerifiedException, PriorityException, ProportionOverflow)",
    "bases(RegistrationError, RegistrationNotPermittedOnRootSubnet, RunException, StakeError, SubnetNotExists, TakeError)",
    "bases(TooManyChildren, TransferError, TxRateLimitExceeded, UnknownSynapseError, UnstakeError, InternalServerError)",
    "bases(SynapseException, SynapseParsingError, SynapseDendriteNoneException, PostProcessException)",
    "bases(InvalidRequestNameError, MaxAttemptsException, MaxSuccessException, BalanceTypeError, BalanceUnitMismatchError)",
    "bases(ChainFeatureDisabledWarning, ExternalIPNotFound, InvalidConfigFile, DefaultMunch, Certificate)",
    "bases(ConfigurationError, KeyFileError, PasswordError, WalletError)",
    "bases(BlockNotFound, ExtrinsicNotFound, MaxRetriesExceeded, StateDiscardedError, StorageFunctionNotFound)",
    "bases(SubstrateRequestException)",
    "fields(AxonInfo, PrometheusInfo, NeuronInfo, NeuronInfoLite, StakeInfo, SubnetInfo, SubnetState, IPInfo)",
    "fields(DelegateInfo, DelegatedInfo, DelegateInfoLite, DynamicInfo, ChainIdentity, SubnetIdentity, WeightCommitInfo)",
    "fields(SubnetHyperparameters, MetagraphInfo, SimSwapResult, BlockInfo, ExtrinsicResponse, EpochScheduleState)",
    "fields(CommitmentOfResponse, DynamicInfoResponse, NeuronCertificateResponse, SubnetIdentityResponse)",
    "LoggingConfig._fields, FixedPoint.__name__, AxonServeCallParams.__name__, PrometheusServeCallParams.__name__",
    # Small helpers
    "Certificate('0xab'), Certificate({'algorithm': 1, 'public_key': '0xab'})",
    "DefaultMunch(None, {'a': {'b': 1}}).a.b, DefaultMunch(None, {'a': 1}).c, DefaultMunch(5).c",
    "cast_int('7'), cast_int(None), cast_float('0.5'), cast_float(None)",
    "cast_shape(None), cast_shape([2, 3]), cast_shape('[2, 3]')",
    "cast_shape(5)",
    "get_size({'a': [1, 2]}) > get_size({}) > 0",
    "decode_block(bytes([1, 2, 0, 0]))",
    "decode_revealed_commitment_with_hotkey((ALICE, [('0x0c616263', 5), ('0x1068657921', 6)]))",
    "get_selective_metagraph_commitments({'commitments': [(ALICE, tuple(b'fourteen bytes then text'))]})",
    "get_selective_metagraph_commitments({})",
    "process_nested([{'a': 1}, None], str), process_nested({'a': 1}, str), process_nested((), str), process_nested(5, str)",
    "chain_error_from_substrate_exception(SubstrateRequestException({'code': 1010, 'data': 'Custom error: 6'}))",
    "chain_error_from_substrate_exception(SubstrateRequestException({'code': 1010, 'data': 'Custom error: 9999'}))",
    "chain_error_from_substrate_exception(SubstrateRequestException('text'))",
    "ss58_decode(ALICE), ss58_encode(ss58_decode(ALICE), 42), ss58_encode('0x' + '01' * 32)",
    "ss58_decode('nope')",
    "unlock_key(Wallet('c', 'h', tmp), 'hotkey'), unlock_key(Wallet('c', 'h', tmp)), unlock_key(Wallet('no', 'h', tmp))",
    "unlock_key(Wallet('c', 'h', tmp), 'nope')",
    "warned(deprecated_message, 'old', 'use new'), warned(deprecated_message, 'old', category=FutureWarning)",
    "get_function_name(), get_caller_name(1)",
    "allowed_nonce_window_ns(10**18, 3.5), allowed_nonce_window_ns(10**18), calculate_diff_seconds(10**18, 3.5, 10**17)",
    "fixed_to_float({'bits': 3 << 62}), fixed_to_float({'bits': 3 << 30}, 32), fixed_to_float({'bits': -(1 << 62)})",
    "convert_uids_and_weights([1, 2], [0.5, 1]), convert_uids_and_weights(np.array([1]), np.array([0.5]))",
    "get_save_dir('finney', 1), get_save_dir('finney', 1, ['/', 'x'])",
    "latest_block_path(tmp)",
    "no_parse_cli(), event_loop_is_running()",
    "'bittensor' in set(all_logger_names()), any(one.name == 'bittensor' for one in all_loggers())",
    "get_max_logger_name_length() > 8",
    # How everything is called: the names, the order and the defaults of all arguments
    "declared('function')",
    "declared('client')",
    "declared('class')",
    # At the edges
    "[outcome(ss58_encode, bytes(range(32)), n) for n in (0, 45, 46, 47, 48, 63, 64, 65, 255, 256, 16383, 16384, -1)]",
    "[outcome(ss58_encode, bytes(range(1, n + 1))) for n in (0, 1, 2, 3, 4, 5, 8, 16, 31, 32, 33, 34)]",
    "[outcome(ss58_decode, ss58_encode(bytes(range(32)), n), given) for n in (0, 42, 64, 255, 16383) for given in (None, 42, n)]",
    "[outcome(ss58_decode, ss58_encode(bytes(range(1, n + 1)))) for n in (1, 2, 4, 8, 32, 33)]",
    "[outcome(ss58_decode, address(size, check)) for size in (*range(3, 19), 35, 36, 37) for check in range(1, 9) if check < size - 1]",
    "[outcome(ss58_decode, text) for text in ('1', '', '0OIl', ALICE[:-1], ALICE[1:], '0x' + '11' * 32, ALICE + '1')]",
    "[outcome(utils.is_valid_bittensor_address_or_public_key, given) for given in (5, None, '', b'', bytes(32), '0x' + '11' * 32, '11' * 32, '11' * 33)]",
    "[outcome(alice.verify, 'text', SIGNED_BY_V10[:n]) for n in (0, 63, 64)], outcome(alice.verify, 'text', SIGNED_BY_V10 + b'x')",
    "[outcome(Keypair.create_from_uri('//Alice', 0).verify, 'text', bytes(n)) for n in (63, 64, 65)]",
    "Config(default=None).toDict(), Config(default={}).toDict(), Config(default={'a': {'b': 1}}).a.b",
    "[outcome(cast_shape, given) for given in ([], '', '[]', '2', ['a'], '[2, a]')]",
    "[utils.weight_utils.normalize_max_weight(np.array(x), n) for x in ([.5, .25, .25], [.6, .3, .1], [1., 0, 0]) for n in (.4, .5, .6)]",
    "[utils.weight_utils.convert_weight_uids_and_vals_to_tensor(3, [0, 2], given) for given in ([0, 0], [0, .5], [1, 0], [1, 3])]",
    "[is_in_admin_freeze_window(**dict(zip(WINDOW, given))) for given in itertools.product((0, 1, 5), (0, 1, 9), (0, 1, 7), (0, 1, 8), (0, 1, 3))]",
    "asyncio.run(within(event_loop_is_running))",
    # Wallets again: what a second call does, and what stands in the files already
    "[fails(made, 'e1', 'regenerate_coldkeypub', ss58_address=ALICE, **more) for more in ({}, {}, {'overwrite': True})]",
    "[outcome(Keyfile(tmp + '/two/key').set_keypair, one, encrypt=False) for one in (alice, alice)]",
    "made('e2', 'regenerate_coldkeypub', ss58_address=ALICE), made('e2', 'create_if_non_existent', False, suppress=True)",
    "forgotten(Wallet('c', 'h', tmp).coldkey_file)",
    "[read_again(kind, first) for kind in ('hotkey', 'coldkey', 'coldkeypub', 'hotkeypub') for first in (None, 'get', 'unlock', 'set')]",
    "words_of('create'), words_of('recreate'), words_of('create_new_hotkey', n_words=24, use_password=False)",
    # Logging again
    "[(getattr(logging, 'set_' + one)(), logging.__trace_on__) for one in ('info', 'trace', 'info')]",
    "[called(config=config(), **{one: value}) for one in ('trace', 'debug', 'info') for value in (True, False)]",
    "[called(config=config('--logging.' + one)) for one in ('trace', 'debug', 'info')]",
    "[called(**given) for given in ({'trace': True}, {'debug': True}, {'info': True}, {'record_log': False}, {})]",
    "[on_console(one) for one in ('debug', 'info', 'success', 'warning', 'error', 'critical')]",
    "[said('error', response(message='why').with_log(one).message) for one in ('trace', 'info', 'warning', 'success')]",
    "[logged(lambda: response(message='why').with_log(one)) for one in ('trace', 'debug', 'info', 'warning', 'error', 'success')]",
    "logged(lambda: ExtrinsicResponse.unlock_wallet(Wallet('no', 'h', tmp))), logged(lambda: ExtrinsicResponse.unlock_wallet(Wallet('c', 'h', tmp)))",
    # Records made by hand
    "[one.as_dict() for one in (call_params(), call_params().copy())], call_params() == call_params().copy()",
    "AxonInfo(1, '1.2.3.4', 80, 4, object(), ALICE).to_string(), AxonInfo.from_string('{'), AxonInfo.from_string('{}')",
    "[pool(netuid=netuid, tao_in=tao_in, alpha_in=alpha_in) for netuid in (0, 1, 2) for tao_in in (0, 5) for alpha_in in (0, 10)]",
    "[outcome(getattr(pool(tao_in=n, alpha_in=n + 7), name), given) for name in SWAPS for n in (0, 10**10) for given in (0, 1, .5, Balance(3))]",
    "[outcome(getattr(pool(netuid=0), name), 2) for name in SWAPS]",
    "[outcome(getattr(pool(tao_in=10**10, alpha_in=10**11), name), 3, True) for name in SWAPS if 'slippage' in name]",
    "neuron(stake=[]), neuron(stake=[(ALICE, 5)]), neuron(stake=[(ALICE, 5), (ALICE[::-1], 6)])",
    "DelegateInfoLite.from_dict({'delegate_ss58': ALICE, 'take': 65535, 'nominators': 2, 'owner_ss58': ALICE, 'registrations': [1], 'validator_permits': [], 'return_per_1000': 7})",
    "SubnetHyperparameters.from_dict(RULES), dict(SubnetHyperparameters.from_dict(RULES).hyperparameters)",
    "[[name in SubnetHyperparameters.from_dict(RULES), outcome(SubnetHyperparameters.from_dict(RULES).get, name, 'none')] for name in (*RULES, 'nope', 'tempo', 'rho')]",
    "[outcome(operator.getitem, SubnetHyperparameters.from_dict(RULES), name) for name in (*RULES, 'nope', 'tempo', 'rho')]",
    "[outcome(operator.eq, neuron(stake=[]).axon_info, other) for other in (None, 5, 'x', neuron(stake=[]).axon_info)]",
    "[outcome(operator.eq, call_params(), other) for other in (None, 5, call_params(), call_params().copy())]",
    "repr(response(message='why')), list(response(message='why')), response(message='why')[0], len(response(message='why'))",
    "[outcome(ExtrinsicResponse.from_exception, given, ValueError('why')) for given in (False, True)]",
    "[outcome(utils.weight_utils.convert_weights_and_uids_for_emit, np.array(uids), np.array(x)) for uids in ([0, 1], [-1, 1]) for x in ([0, 1.], [0, 0.], [1., 1e-9], [.5, .1])]",
    "[outcome(utils.weight_utils.convert_maybe_split_to_u16, x) for x in ([1, 1], [1, 1, 1], [0, 1], [0, 0], [-1, 2], [1] * 7, ['a'], np.array([1, 2]))]",
    "[utils.networking.get_formatted_ws_endpoint_url(x) for x in (None, '', 'ws://a', 'wss://a', 'ws:/a', 'http://a')]",
    "[options_of(one, prefix) for one in (logging, Wallet, Subtensor) for prefix in (None, 'my')]",
    "WeightCommitInfo.from_vec_u8_v2((bytes(32), 5, bytes(4), 6)), WeightCommitInfo.from_vec_u8((bytes(32), bytes(4), 6))",
    "[process_stake_data(given) for given in ([], [(bytes(32), 5)])]",
    # bittensor 10's chain in memory. Its answers about uids and weights come from a MagicMock, so nobody can compare them.
    "mocked().network, mocked().chain_endpoint, str(mocked()), mocked().get_block_hash(3)",
    "mocked().neurons(1)",
    "mocked().neuron_for_uid(1, 1), mocked().neuron_for_uid(None, 1), mocked().neuron_for_uid(7, 1), mocked().neuron_for_uid(0, 9)",
    "mocked().neurons_lite(1)",
    "mocked().neuron_for_uid_lite(None, 1), mocked().neuron_for_uid_lite(7, 1)",
    "mocked().get_balance('ck'), mocked().get_balance('nobody'), mocked().get_balance('ck', 0)",
    "mocked().get_balance('ck', 99)",
    "mocked().create_subnet(1)",
    "mocked().set_difficulty(1, 5), mocked().set_difficulty(9, 5)",
    "mocked().force_register_neuron(1, 'hk1', 'ck')",
    "mocked().force_register_neuron(9, 'hk1', 'ck')",
    "mocked().force_register_neuron(netuid=1, hotkey='hk9', coldkey='ck')",
    "mocked().force_register_neuron(1, 'hk9', 'ck', stake=Balance.from_tao(3), balance=0.5), mocked().sudo_force_set_balance('hk9', 7)",
    "mocked().query_subtensor('Tempo', params=[1]), mocked().query_subtensor('Stake', params=['nobody'])",
    "mocked().query_map_subtensor('Tempo').records, list(mocked().query_map_subtensor('Uids', params=[1]))",
    "mocked().query_map_subtensor('Uids')",
    "mocked().query_constant('Balances', 'ExistentialDeposit'), mocked().query_constant('Balances', 'Other')",
    "mocked().get_transfer_fee(None, ALICE, 1), mocked().min_required_stake(), mocked().do_set_weights(None, 1, 0, [1], 1)",
    "mocked().do_serve_axon(None, None), mocked().do_serve_prometheus(None, None)",
    "MockSubtensor().block, mocked().get_current_block(), MockSubtensor().get_current_block()",
    "bool(MockSubtensor().subnet_exists(1)), isinstance(MockSubtensor(), Subtensor), MockSubtensor.reset(), MockSubtensor().block",
    "AxonInfoDict.default(), PrometheusInfoDict.default(), dict(AxonInfoDict.default()), MockMapResult([(1, 2)]).records",
    "bases(InfoDict, AxonInfoDict, PrometheusInfoDict, MockSubtensorValue)",
    "[outcome(mocked().query_constant, 'Balances', 'ExistentialDeposit', block) for block in (0, 1, 2)]",
    "[outcome(mocked().get_balance, 'ck', block) for block in (0, 1, 2)]",
    "stored(mocked())",
    "[outcome(mocked().do_transfer, Wallet('c', 'h', tmp), 'ck', Balance(n)) for n in (0, 1, 10**18)], asyncio.run(mocked_step())",
)

# Every one of these derives a key from a password, which takes seconds.
PASSWORDS = (
    "made('p2', 'set_coldkey', alice, coldkey_password='pw')",
    "Wallet('p2', 'h', tmp).coldkey_file.is_encrypted()",
    "Keyfile(tmp + '/s1/key').set_keypair(alice, password='pw'), Keyfile(tmp + '/s1/key').remove_password_from_env()",
    "Keyfile(tmp + '/s2/key', 'key', True).set_keypair(alice, password='pw'), Keyfile(tmp + '/s2/key').remove_password_from_env()",
    "Wallet('p2', 'h', tmp).coldkey_file.data[:5]",
    "Wallet('p2', 'h', tmp).get_coldkey('pw').ss58_address",
    "Wallet('p2', 'h', tmp).get_coldkey('no')",
    "Wallet('p2', 'h', tmp).coldkey_file.get_keypair('no')",
    "Wallet('p2', 'h', tmp).coldkey_file.decrypt('no')",
    "with_password('p2', 'pw', 'unlock_coldkey')",
    "with_password('p2', 'pw', 'coldkey')",
    "with_password('p2', 'no', 'unlock_coldkey')",
    "with_password('p2', 'no', 'coldkey')",
    "Wallet('p2', 'h', tmp).coldkey_file.decrypt('pw'), Wallet('p2', 'h', tmp).coldkey.ss58_address",
    "Wallet('p2', 'h', tmp).coldkey_file.encrypt('new'), Wallet('p2', 'h', tmp).get_coldkey('new').ss58_address",
)

# What a miner and a validator put on the wire. These need aiohttp, fastapi and uvicorn.
MESSAGES = (
    "Echo(text='hi', numbers=[1, 2]).to_headers()",
    "filled().to_headers()",
    "Synapse().to_headers()",
    "Echo(text='hi', numbers=[1, 2]).body_hash",
    "Echo(text='other', numbers=[1, 2]).body_hash",
    "Synapse().body_hash",
    "[asyncio.run(replied(code, message)) for code in (None, 200, 404) for message in (None, '', 'said')]",
    "Hashed(prompt='x', extra='counts').body_hash",
    "Hashed(prompt='x').body_hash",
    "Hashed(prompt='x').required_hash_fields",
    "Echo.from_headers(filled().to_headers())",
    "Echo.from_headers({**filled().to_headers(), 'bt_header_axon_ip': 'nonsense'})",
    "Echo.from_headers({'bt_header_input_obj_text': 'not base64'})",
    "Echo.from_headers({})",
    "Synapse.from_headers({'timeout': '3', 'name': 'Echo', 'bt_header_dendrite_nonce': '5'})",
    "Synapse.parse_headers_to_inputs({'bt_header_axon_status_code': '200', 'bt_header_dendrite_version': '7'})",
    "Echo(text='hi').model_dump()",
    "filled().model_dump()",
    "Echo(text='hi').deserialize()",
    "Echo()",
    "Echo(text=5)",
    "Echo(text='hi', timeout='3').timeout",
    "Echo(text='hi', timeout='soon')",
    "Echo(text='hi', dendrite={'ip': '1.2.3.4', 'port': '80', 'status_code': '200'}).dendrite",
    "Echo(text='hi', total_size='5').total_size",
    "[getattr(Echo(text='hi'), name) for name in STATES]",
    "[[getattr(with_status(code), name) for name in STATES] for code in (200, 401, 403, 408, 500, None)]",
    "TerminalInfo()",
    "TerminalInfo(status_code='200', process_time='0.1', nonce='5', version='7', port='80')",
    "TerminalInfo(status_code='x')",
    "[blamed(error, code) for error in BLAMED for code in (None, 100, 200, 429)]",
    "[blamed(error, None, given=504) for error in BLAMED]",
    "blamed(ValueError('x'), None, bare=True), blamed(errors.PriorityException('x'), None, bare=True)",
    "[flags(one) for one in SERVERS], [flags(one, 'my') for one in SERVERS]",
    "served(), served(external_port=2000), served(port=3000), served(port=3000, external_port=2000, ip='1.2.3.4', external_ip='5.6.7.8')",
    "served(max_workers=3), served(external_ip='::1')",
    "[outcome(served, **given) for given in ({'port': 1024}, {'port': 1025}, {'port': 65534}, {'port': 65535})]",
    "[outcome(served, external_port=port) for port in (1024, 1025, 65534, 65535)]",
    "[config_served(*given) for given in ((), ('--axon.port', '3000'), ('--axon.external_port', '2000'), ('--axon.ip', '1.1.1.1'))]",
    "asked_without_loop()",
    "[errors.BlacklistedException().message, errors.NotVerifiedException().message, errors.PriorityException().message]",
    "errors.BlacklistedException('no', filled()).synapse.text",
    "[e.__name__ for e in errors.UnknownSynapseError.__mro__[:3]]",
)

ALICE = "5GrwvaEF5zXb26Fz9rcQpDWS57CtERHpNehXCPcNoHGKutQY"
WORDS = "bottom drive obey lake curtain smoke basket hold race lonely fit walk"
# //Alice over b"text", made by bittensor-wallet 4.1.0.
SIGNED_BY_V10 = bytes.fromhex(
    "dafa1412a58acd9aac93f109756d88680e4087f206b37df64bcb4c96fdd4135e"
    "c44b50f6d808c0f9f87c8066e4dc177218c7d7bb05725b948f8df8fd1f5aa089"
)


def describe(value, depth=0):
    """A value as JSON that keeps what a caller can see: class, unit, dtype, exact floats."""
    kind = type(value).__name__
    if value is None or isinstance(value, (bool, str)):
        return value
    if depth > 12:
        return {"deep": kind}
    module = type(value).__module__.partition(".")[0]
    if module == "numpy":
        if hasattr(value, "shape") and value.shape != ():
            return {
                "array": str(value.dtype),
                "shape": list(value.shape),
                "values": [describe(item, depth + 1) for item in value.tolist()],
            }
        return {"numpy": str(value.dtype), "value": describe(value.item(), depth + 1)}
    if kind == "Balance":
        return {"Balance": int(value.rao), "unit": value.unit, "netuid": value.netuid}
    if isinstance(value, int):
        return value if type(value) is int else {kind: int(value)}
    if isinstance(value, float):
        return {"float": repr(value)}
    if isinstance(value, (bytes, bytearray)):
        return {"bytes": bytes(value).hex()}
    if isinstance(value, datetime.datetime):
        return {"datetime": value.isoformat()}
    if isinstance(value, dict):
        items = [[describe(k, depth + 1), describe(v, depth + 1)] for k, v in value.items()]
        return {"dict": items} if type(value) is dict else {"dict": items, "class": kind}
    if isinstance(value, (list, tuple, set, frozenset)):
        items = sorted(value, key=repr) if isinstance(value, (set, frozenset)) else value
        items = [describe(item, depth + 1) for item in items]
        return items if type(value) is list else {kind: items}
    if isinstance(value, type):
        return {"class": value.__name__}
    if hasattr(value, "value_serialized"):  # what a storage query returns
        return {"value": describe(value.value, depth + 1)}
    if hasattr(value, "records") and hasattr(value, "__iter__"):  # what a map query returns
        return {"map": [describe(pair, depth + 1) for pair in value]}
    if dataclasses.is_dataclass(value):
        names = [field.name for field in dataclasses.fields(value)]
        extra = [name for name in getattr(value, "__dict__", {}) if name not in names]
        return {
            "object": kind,
            "fields": {n: describe(getattr(value, n), depth + 1) for n in names + sorted(extra)},
        }
    if hasattr(value, "ss58_address"):
        return {"object": kind, "address": value.ss58_address}
    shown = getattr(value, "__dict__", None)
    if shown:
        shown = {k: describe(v, depth + 1) for k, v in shown.items() if not k.startswith("_")}
        return {"object": kind, "fields": shown}
    return {"object": kind, "text": str(value)}


def failure(error):
    text = str(error).splitlines()
    return {"error": type(error).__name__, "message": text[0][:300] if text else ""}


def answer(value):
    kind = type(value).__name__
    if hasattr(value, "value_serialized"):
        kind = "ScaleType"  # bittensor 10 numbers the classes of these: scale_info::43
    if isinstance(value, dict) and "jsonrpc" in value:
        value = {name: part for name, part in value.items() if name != "id"}  # a random id
    return {"type": kind, "value": describe(value)}


def pick_inputs(subtensor, netuid, block):
    """Addresses that make the questions worth asking, taken from the subnet itself."""
    neurons = subtensor.neurons_lite(netuid, block=block)
    if not neurons:
        raise SystemExit(f"netuid {netuid} has no neurons at block {block}")
    ranked = sorted(neurons, key=lambda n: (-n.dividends, -n.total_stake.rao, n.uid))
    first, second = ranked[0], ranked[1 % len(ranked)]
    serving = [n for n in neurons if n.axon_info.is_serving and n.uid not in (first.uid, second.uid)]
    miner = (serving or ranked[::-1])[0]
    others = [n for n in subtensor.get_all_subnets_netuid(block=block) if n not in (0, netuid)]
    return {
        "netuid": netuid,
        "other_netuid": others[0] if others else 0,
        "missing": MISSING_NETUID,
        "uid": first.uid,
        "hotkey": first.hotkey,
        "coldkey": first.coldkey,
        "second": second.hotkey,
        "second_coldkey": second.coldkey,
        "miner_uid": miner.uid,
        "miner": miner.hotkey,
        "nobody": NOBODY,
    }


def scope_of(bt, inputs, block):
    alpha = bt.Balance.from_tao(2).set_unit(inputs["netuid"])
    return dict(inputs, block=block, tao=bt.Balance.from_tao(1), alpha=alpha)


def ask(client, call, scope):
    """Run one row. The text comes from the tables above, never from outside."""
    return eval(f"client.{call}", {"client": client, "__builtins__": {}}, dict(scope))


def at_block(call, by_hash=False):
    place = "block_hash=block_hash)" if by_hash else "block=block)"
    return call[:-1] + (place if call.endswith("()") else f", {place}")


def chain_rows(everything, by_hash=False):
    for call in READS:
        if everything or call not in HEAVY:
            yield call, at_block(call, by_hash)
    for call in PLAIN:
        yield call, call


def metagraph_rows(call, metagraph):
    for name in METAGRAPH_FIELDS:
        try:
            yield f"{call}.{name}", answer(getattr(metagraph, name))
        except Exception as error:
            yield f"{call}.{name}", failure(error)


def run_blocking(bt, options, scope):
    results = {}
    with bt.Subtensor(options.network) as subtensor:
        for call, text in chain_rows(options.all):
            try:
                results[call] = answer(ask(subtensor, text, scope))
            except Exception as error:
                results[call] = failure(error)
        for call in METAGRAPHS:
            try:
                metagraph = ask(subtensor, at_block(call), scope)
            except Exception as error:
                results[call] = failure(error)
            else:
                results.update(metagraph_rows(call, metagraph))
        import numpy

        results.update(run_rows(bt, WITH_CLIENT, {**scope, "np": numpy, "client": subtensor, "grouped": grouped(bt)}))
    return results


def grouped(bt):
    """The client that has its methods in groups: what it opens as, and one read of each group."""

    def ask_each(client, netuid):
        block = client.get_current_block() - 2
        with bt.SubtensorApi(client.chain_endpoint) as api:
            return [
                type(api).__name__, str(api), api.is_async,
                api.neurons.neuron_for_uid(0, netuid, block=block) == client.neuron_for_uid(0, netuid, block=block),
                api.subnets.subnet_exists(netuid),
                api.subnets.tempo(netuid, block=block) == client.tempo(netuid, block=block),
                api.wallets.does_hotkey_exist(NOBODY), api.wallets.get_balance(NOBODY),
                api.chain.get_block_hash(block) == client.get_block_hash(block),
                api.queries.query_subtensor("Tempo", params=[netuid]) == client.tempo(netuid),
                api.metagraphs.metagraph(netuid, block=block).n.item() == client.metagraph(netuid, block=block).n.item(),
                api.staking.get_minimum_required_stake(), api.delegates.is_hotkey_delegate(NOBODY),
                api.commitments.get_commitment(netuid, 0, block=block) == client.get_commitment(netuid, 0, block=block),
            ]

    return ask_each


async def run_async(bt, options, scope):
    async def drain(value):
        if hasattr(value, "records") and hasattr(value, "__aiter__"):
            return {"map": [describe(pair) async for pair in value]}
        return None

    async def one(call, text):
        try:
            value = await ask(subtensor, text, scope)
            pairs = await drain(value)
            if pairs is not None:
                return call, {"type": "QueryMapResult", "value": pairs}
            return call, answer(value)
        except Exception as error:
            return call, failure(error)

    results = {}
    async with bt.AsyncSubtensor(options.network) as subtensor:
        scope["block_hash"] = await subtensor.get_block_hash(scope["block"])
        for call, text in chain_rows(options.all, options.by_hash):
            if call.startswith("sim_swap("):  # the one read that never took a block number here
                text = at_block(call, by_hash=True)
            results.update([await one(call, text)])
        for call in METAGRAPHS:
            try:
                metagraph = await ask(subtensor, at_block(call), scope)
            except Exception as error:
                results[call] = failure(error)
            else:
                results.update(metagraph_rows(call, metagraph))
    return results


# Not compared by their arguments. Wallets of bittensor 10 are made by Rust, with None for "as usual"; the adapter
# names the usual value. It does not take `coldkey_crypto_type` and `hotkey_crypto_type`.
UNDECLARED = {
    "AsyncSubtensor.get_revealed_commitment_by_hotkey", "AsyncSubtensor.get_subnet_reveal_period_epochs",
    "AsyncSubtensor.query_runtime_api", "AsyncSubtensor.sim_swap",
    "Config", "ConfigurationError", "KeyFileError", "Keyfile", "PasswordError", "WalletError", "Wallet.create",
    "Wallet.create_if_non_existent", "Wallet.create_new_coldkey", "Wallet.create_new_hotkey", "Wallet.debug_string",
    "Wallet.recreate", "Wallet.regenerate_coldkeypub", "Wallet.regenerate_hotkeypub",
}
RULES = {"rho": 10, "Tempo": {"U16": 360}, "tempo": 5, "on": {"Bool": True}, "off": {"Bool": 0}, "share": {"bits": 3 << 31},
         "fixed": {"I64F64": {"bits": 3 << 63}}, "plain": {"I32F32": 3 << 31}, "text": {"Other": "x"}, "two": {"a": 1, "b": 2}}
SWAPS = ("tao_to_alpha", "alpha_to_tao", "tao_to_alpha_with_slippage", "alpha_to_tao_with_slippage")
WINDOW = ("tempo", "pending_epoch_at", "last_epoch_block", "block_number", "admin_freeze_window")
# What a program calls on `bt.logging`; the rest belongs to the state machine below it.
LOGS = {"add_args", "check_config", "config", "critical", "debug", "error", "exception", "get_level", "get_queue", "info",
        "off", "on", "register_primary_logger", "set_config", "set_console", "set_debug", "set_default", "set_info",
        "set_trace", "set_warning", "setLevel", "success", "trace", "warning"}


def outcome(function, *args, **options):
    """What it gives, or how it fails, so that one failure does not hide the other answers of a list."""
    try:
        return answer(function(*args, **options))
    except Exception as error:
        return failure(error)


def object_scope(bt, tmp):
    import numpy

    alice = bt.Keypair.create_from_uri("//Alice")
    first = bt.Wallet(name="c", hotkey="h", path=tmp)
    first.set_coldkey(alice, encrypt=False, overwrite=True)
    first.set_coldkeypub(alice, encrypt=False, overwrite=True)
    first.set_hotkey(bt.Keypair.create_from_uri("//Alice//h"), encrypt=False, overwrite=True)

    def made(name, method, *args, **kwargs):
        """What one writing call returns and which files the wallet then has."""
        result = getattr(bt.Wallet(name, "h", tmp), method)(*args, **kwargs)
        root = Path(tmp, name)
        files = sorted(str(path.relative_to(root)) for path in root.rglob("*") if path.is_file())
        return type(result).__name__, files

    def with_password(name, password, member):
        """A key read with a password from the environment."""
        file = bt.Wallet(name, "h", tmp).coldkey_file
        file.save_password_to_env(password)
        try:
            key = getattr(bt.Wallet(name, "h", tmp), member)
            return (key() if callable(key) else key).ss58_address
        finally:
            file.remove_password_from_env()

    def config(*argv):
        parser = argparse.ArgumentParser()
        parser.add_argument("--netuid", type=int, default=1)
        bt.Wallet.add_args(parser)
        bt.Subtensor.add_args(parser)
        bt.logging.add_args(parser)
        return bt.Config(parser, args=list(argv))

    def said(method, *args, level="info", **kwargs):
        """What one logging call prints, with the time and place masked."""
        stream = io.StringIO()
        bt.logging.on()
        getattr(bt.logging, f"set_{level}")()
        time.sleep(0.02)  # a listener thread does the printing
        with contextlib.redirect_stdout(stream):
            handler = bt.logging._handlers[0]
            old = handler.setStream(stream)
            try:
                getattr(bt.logging, method)(*args, **kwargs)
                time.sleep(0.02)
            finally:
                handler.setStream(old)
                bt.logging.set_info()
        text = re.sub(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d{3}", "<time>", stream.getvalue())
        return re.sub(r"\S+\.py:\d+", "<place>", text)

    def bases(*classes):
        """What catches or accepts an instance of each class."""
        return [[base.__name__ for base in one.__mro__] for one in classes]

    def fields(*classes):
        """The names of what an instance of each class holds."""
        found = []
        for one in classes:
            if dataclasses.is_dataclass(one):
                found.append([one.__name__, *(field.name for field in dataclasses.fields(one))])
            else:
                found.append([one.__name__, *sorted(one.__required_keys__ | one.__optional_keys__)])
        return found

    def warned(function, *args, **kwargs):
        """The warnings one call gives."""
        with warnings.catch_warnings(record=True) as seen:
            function(*args, **kwargs)
        return [(one.category.__name__, str(one.message)) for one in seen]

    def levels():
        seen = []
        for name in ("set_debug", "set_trace", "set_warning", "set_info", "set_default", "off", "on"):
            getattr(bt.logging, name)()
            seen.append((name, bt.logging.get_level(), bt.logging.current_state_value))
        bt.logging.set_info()
        return seen

    def mocked():
        """A new chain in memory with one subnet, two neurons and one more block."""
        bt.MockSubtensor.reset()
        chain = bt.MockSubtensor()
        chain.create_subnet(1)
        chain.force_register_neuron(1, "hk0", "ck", stake=100000, balance=100000)
        chain.do_block_step()
        chain.force_register_neuron(1, "hk1", "ck", stake=2.5, balance=1.5)
        return chain

    def stored(chain):
        """All that the chain in memory holds, but for what a MagicMock put there."""
        state = chain.chain_state["SubtensorModule"]
        return {name: state[name] for name in sorted(state)}

    async def mocked_step():
        return (await mocked().async_block()) if hasattr(bt.MockSubtensor, "async_block") else None

    def plain(default):
        """A default as text that is the same in every process."""
        kind = type(default)
        return kind.__name__ if kind.__repr__ is object.__repr__ or isinstance(default, type) else f"{kind.__name__} {default}"

    def arguments(function):
        try:
            found = inspect.signature(function).parameters.values()
        except (TypeError, ValueError):  # made by Rust, and it does not say
            return None
        return [[one.name, one.kind.name, *([] if one.default is one.empty else [plain(one.default)])]
                for one in found if one.name != "self"]

    def declared(what):
        """The arguments of everything that is public. What the adapter leaves out is not asked."""
        found = {}
        for name in sorted(bt.V10_PATHS):
            one = getattr(bt, name)
            client = isinstance(one, type) and issubclass(one, (bt.Subtensor, bt.AsyncSubtensor))
            if what != ("client" if client else "class" if isinstance(one, type) else "function"):
                continue
            if name not in UNDECLARED and callable(one):
                found[name] = arguments(one)
            for member in sorted(vars(object).keys() ^ set(dir(one))) if isinstance(one, type) else ():
                full = f"{name}.{member}"
                if member.startswith("_") or full in UNDECLARED or (client and member in bt._LEFT_OUT):
                    continue
                if name == "LoggingMachine" and member not in LOGS:
                    continue
                if callable(value := inspect.getattr_static(one, member)) or isinstance(value, (classmethod, staticmethod)):
                    found[full] = arguments(getattr(one, member))
        return found

    def options_of(one, prefix):
        parser = argparse.ArgumentParser(add_help=False)
        one.add_args(parser, prefix) if prefix else one.add_args(parser)
        return [(action.option_strings, plain(action.default)) for action in parser._actions]

    def fails(function, *args, **options):
        """Whether it fails; bittensor 10 words some of these errors wrongly."""
        return "error" in outcome(function, *args, **options)

    def call_params():
        return bt.AxonServeCallParams(1, 16909060, 80, 4, 5, ALICE, ALICE, 4, 0, 1, None)

    def address(size, check):
        """An address of this many bytes, `check` of them its checksum."""
        body = bytes([42, *range(1, size - check)])
        number = int.from_bytes(body + hashlib.blake2b(b"SS58PRE" + body).digest()[:check], "big")
        text = ""
        while number:
            number, digit = divmod(number, 58)
            text = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"[digit] + text
        return text

    async def within(function):
        return function()

    def pool(**changes):
        """What the chain says about one subnet."""
        numbers = ("alpha_out alpha_out_emission alpha_in_emission tao_in_emission pending_alpha_emission "
                   "pending_root_emission subnet_volume emission tempo last_step blocks_since_last_step "
                   "network_registered_at")
        given = {name: number for number, name in enumerate(numbers.split(), 1)}
        given |= {"netuid": 1, "token_symbol": b"x", "subnet_name": b"name", "owner_hotkey": ALICE, "owner_coldkey": ALICE}
        given |= {"tao_in": 10**10, "alpha_in": 3 * 10**10, "moving_price": {"bits": 3 << 31}, "subnet_identity": None}
        return bt.DynamicInfo.from_dict({**given, **changes})

    def neuron(**changes):
        numbers = "consensus dividends emission incentive last_update netuid pruning_score rank trust uid validator_trust"
        given = {name: number for number, name in enumerate(numbers.split(), 1)}
        ends = {"block": 1, "version": 2, "ip": 16909060, "port": 80, "ip_type": 4, "protocol": 4}
        given |= {"coldkey": ALICE, "hotkey": ALICE, "active": True, "validator_permit": False, "bonds": [(1, 2)]}
        given |= {"weights": [(3, 4)], "prometheus_info": ends, "axon_info": {**ends, "placeholder1": 0, "placeholder2": 0}}
        return bt.NeuronInfo.from_dict({**given, **changes})

    def forgotten(file):
        """Whether a password was in the environment before it is taken out."""
        file.save_password_to_env("x")
        return [file.remove_password_from_env(), file.remove_password_from_env()]

    def read_again(kind, first):
        """Which key a wallet uses after its file has changed: the one it keeps, or the new one."""
        wallet, other = bt.Wallet("again", "h", tmp), bt.Wallet("again", "h", tmp)
        bob = bt.Keypair.create_from_uri("//Bob")
        getattr(other, f"set_{kind}")(alice, encrypt=False, overwrite=True)
        seen = [getattr(wallet, kind).ss58_address]
        if first == "set":
            getattr(wallet, f"set_{kind}")(alice, encrypt=False, overwrite=True)
        elif first:
            getattr(wallet, f"{first}_{kind}")()
        getattr(other, f"set_{kind}")(bob, encrypt=False, overwrite=True)
        seen += [getattr(wallet, kind).ss58_address, getattr(wallet, f"get_{kind}")().ss58_address]
        return [*seen, getattr(wallet, kind).ss58_address]

    def words_of(method, **options):
        """How many words each new key has that is printed."""
        given = options or {"coldkey_use_password": False, "hotkey_use_password": False, "overwrite": True}
        with contextlib.redirect_stdout(io.StringIO()) as said:
            getattr(bt.Wallet("w" + method, "h", tmp), method)(**given)
        text = re.sub(r"\x1b\[[\d;]*m", "", said.getvalue())
        return [len(line.split()) for line in re.findall(r"(?:[a-z]+ ){11,}[a-z]+", text)]

    def called(**options):
        """The level after `bt.logging(debug=True)` and the like."""
        bt.logging.on()
        bt.logging.set_info()
        bt.logging(**options)
        seen = [bt.logging.current_state_value, bt.logging.get_level()]
        bt.logging.set_info()
        return seen

    def logged(action):
        """All that is logged while this runs."""
        seen = []

        class Listener(logging.Handler):
            def emit(self, record):
                seen.append([record.levelname, str(record.msg)])

        listener = Listener(1)
        logger = logging.getLogger("bittensor")
        logger.addHandler(listener)
        bt.logging.on()
        bt.logging.set_trace()
        try:
            action()
        finally:
            logger.removeHandler(listener)
            bt.logging.set_info()
        return seen

    def on_console(method):
        """`bt.logging.console.info` prints in a level of its own and gives the old one back."""
        bt.logging.on()
        bt.logging.set_warning()
        seen = logged_places(lambda: getattr(bt.logging.console, method)("hello"))
        return [seen, bt.logging.get_level()]

    def logged_places(action):
        seen = []

        class Listener(logging.Handler):
            def emit(self, record):
                seen.append([record.levelname, str(record.msg), record.filename, record.funcName])

        listener = Listener(1)
        logger = logging.getLogger("bittensor")
        logger.addHandler(listener)
        try:
            action()
        finally:
            logger.removeHandler(listener)
        return seen

    def response(**changes):
        return bt.ExtrinsicResponse(**{"success": True, "message": "", **changes})

    return {
        "COMPARE": (operator.eq, operator.ne, operator.lt, operator.le, operator.gt, operator.ge),
        "COMPUTE": (operator.add, operator.sub, operator.mul, operator.truediv, operator.floordiv),
        "RESPONSE": [field.name for field in dataclasses.fields(bt.ExtrinsicResponse)],
        "outcome": outcome, "response": response, "declared": declared, "stored": stored, "mocked_step": mocked_step,
        "forgotten": forgotten, "fails": fails, "options_of": options_of, "operator": operator,
        "RULES": RULES, "call_params": call_params, "address": address, "within": within,
        "pool": pool, "neuron": neuron, "itertools": itertools, "SWAPS": SWAPS, "WINDOW": WINDOW,
        "read_again": read_again, "words_of": words_of, "called": called, "logged": logged,
        "on_console": on_console, "asyncio": asyncio, "logging": bt.logging,
        "np": numpy, "tmp": tmp, "mocked": mocked, "ALICE": ALICE, "WORDS": WORDS,
        "SIGNED_BY_V10": SIGNED_BY_V10, "alice": alice, "made": made, "with_password": with_password,
        "config": config, "said": said, "levels": levels, "bases": bases, "fields": fields, "warned": warned,
    }


def message_scope(bt):
    class Echo(bt.Synapse):
        text: str
        numbers: list = []

    class Hashed(bt.Synapse):
        prompt: str = ""
        extra: str = ""
        required_hash_fields: typing.ClassVar[typing.Tuple[str, ...]] = ("prompt",)

    def filled():
        """A message as it travels: both ends known, every header set."""
        end = {"ip": "1.2.3.4", "port": 80, "version": 7, "nonce": 5, "uuid": "u", "hotkey": ALICE}
        sender = {**end, "signature": "0x" + "ab" * 64, "status_code": 200, "process_time": 0.5}
        return Echo(text="hi", numbers=[1], timeout=3, dendrite=sender, axon=end)

    async def replied(code, message):
        """How a server sends a message back that has this status."""
        synapse = Echo(text="hi", axon={"status_code": code, "status_message": message})
        response = await bt.AxonMiddleware.synapse_to_response(synapse, start_time=time.time())
        body = json.loads(response.body)
        body["axon"].pop("process_time")
        skipped = ("content-length", "bt_header_axon_process_time")  # they hold how long it took
        return response.status_code, body, {k: v for k, v in response.headers.items() if k not in skipped}

    def with_status(code):
        return Echo(text="hi", dendrite={"status_code": code}, axon={"status_code": code})

    class Wallet:
        """What an Axon and a Dendrite read of a wallet."""

        hotkey = coldkey = coldkeypub = bt.Keypair.create_from_uri("//Alice")

        def __init__(self):
            self.name, self.hotkey_str, self.path = "w", "h", "~"

    def served(**options):
        """How a server with these options announces itself; it is not started."""
        axon = bt.Axon(wallet=Wallet(), **{"external_ip": "9.9.9.9", **options})
        kept = [axon.ip, axon.port, axon.external_ip, axon.external_port, axon.full_address, axon.config().axon.port]
        return [*kept, axon.thread_pool._max_workers, axon.started, axon.info(), list(axon.forward_class_types)]

    def config_served(*argv):
        parser = argparse.ArgumentParser()
        bt.Axon.add_args(parser)
        config = bt.Config(parser, args=list(argv))
        return [served(config=config), served(config=config, port=4000, external_port=5000, ip="2.2.2.2")]

    def flags(one, prefix=None):
        """The options that a class adds to a program."""
        parser = argparse.ArgumentParser(add_help=False)
        one.add_args(parser, prefix)
        one.add_args(parser, prefix)  # a second time it says nothing
        return [(action.option_strings, action.default, action.type) for action in parser._actions]

    def blamed(error, code, given=None, bare=False):
        """How a server marks a request that failed with this error, after it had this status."""
        message = Echo(text="hi", axon=None if bare else {"status_code": code})
        found = bt.log_and_handle_error(message, error, given, time.time() - 5)
        text = re.sub(r"#[0-9a-f-]{36}", "#<id>", str(found.axon.status_message))
        return [found.axon.status_code, text, 4 < float(found.axon.process_time) < 9]

    def asked_without_loop():
        """`Dendrite.query`, for a program with no event loop: its answer, and what it leaves behind."""
        seen = []
        nobody = bt.AxonInfo(1, "127.0.0.1", 1, 4, ALICE, ALICE)
        for closed in (False, True):
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            if closed:
                loop.close()
            dendrite = bt.Dendrite(wallet=Wallet().hotkey)
            found = dendrite.query(nobody, Echo(text="hi"), timeout=2, deserialize=False)
            seen.append([found.dendrite.status_code, dendrite._session is None, asyncio.get_event_loop().is_closed()])
        return seen

    errors = bt.errors
    known = ("PriorityException", "UnknownSynapseError", "BlacklistedException", "NotVerifiedException")
    known += ("InvalidRequestNameError", "SynapseParsingError", "RunException", "PostProcessException")
    blame = [getattr(errors, name)("why") for name in known] + [ValueError("why")]

    states = ("is_success", "is_failure", "is_timeout", "is_blacklist", "failed_verification")
    return {"Echo": Echo, "Hashed": Hashed, "filled": filled, "replied": replied, "asyncio": asyncio,
            "with_status": with_status, "STATES": states,
            "outcome": outcome, "served": served, "config_served": config_served, "flags": flags, "blamed": blamed, "BLAMED": blame,
            "asked_without_loop": asked_without_loop, "SERVERS": (bt.Axon, bt.PriorityThreadPoolExecutor)}


def without_sizes(value):
    """Sizes in bytes of Python objects change with the version of Python."""
    if isinstance(value, dict):
        if set(value) == {"dict"}:
            return {"dict": [[k, 0 if k in ("header_size", "total_size") else without_sizes(v)] for k, v in value["dict"]]}
        return {k: 0 if k in ("header_size", "total_size") else without_sizes(v) for k, v in value.items()}
    return [without_sizes(item) for item in value] if isinstance(value, list) else value


def run_rows(bt, rows, own):
    results = {}
    for number, row in enumerate(rows):
        try:
            names = {n.id for n in ast.walk(ast.parse(row)) if isinstance(n, ast.Name)}
            sdk = {n: getattr(bt, n) for n in names - set(own) if hasattr(bt, n)}
            found = answer(eval(row, {**sdk, **own}))
        except Exception as error:
            found = failure(error)
        results[row if row not in results else f"{row} #{number}"] = found
    return results


def run_objects(bt, everything):
    with tempfile.TemporaryDirectory() as tmp:
        results = run_rows(bt, OBJECTS + PASSWORDS if everything else OBJECTS, object_scope(bt, tmp))
        return json.loads(json.dumps(results).replace(tmp, "<tmp>"))


def run_messages(bt):
    return {row: without_sizes(found) for row, found in run_rows(bt, MESSAGES, message_scope(bt)).items()}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.partition("\n")[0])
    parser.add_argument("--network", default="finney", help="network name or ws:// address")
    parser.add_argument("--netuid", type=int)
    parser.add_argument("--block", type=int, help="default: two blocks behind the head")
    parser.add_argument("--inputs", type=Path, help="reuse block and inputs of an earlier output")
    parser.add_argument("--client", choices=("blocking", "async"), default="blocking")
    parser.add_argument("--by-hash", action="store_true", help="give the async client the block's hash")
    parser.add_argument("--module", default="bittensor_v10", help=argparse.SUPPRESS)
    parser.add_argument("--all", action="store_true", help="also ask the slow questions")
    parser.add_argument("--no-chain", action="store_true", help="only the checks that need no chain")
    parser.add_argument("--no-objects", action="store_true", help="only the checks on the chain")
    parser.add_argument("--messages", action="store_true", help="also the messages between miners and validators")
    parser.add_argument("--out", type=Path, required=True)
    options = parser.parse_args(argv)

    os.environ["BT_NO_PARSE_CLI_ARGS"] = "0"
    sys.argv = sys.argv[:1]
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    bt = importlib.import_module(options.module)
    started = time.monotonic()
    earlier = json.loads(options.inputs.read_text()) if options.inputs else {}
    block = options.block or earlier.get("block")
    inputs = earlier.get("inputs")
    results = {} if options.no_objects else run_objects(bt, options.all)
    if options.messages:
        results.update(run_messages(bt))
    if not options.no_chain:
        if inputs is None:
            if options.netuid is None:
                parser.error("--netuid or --inputs is needed")
            with bt.Subtensor(options.network) as subtensor:
                block = block or subtensor.get_current_block() - 2
                inputs = pick_inputs(subtensor, options.netuid, block)
        scope = scope_of(bt, inputs, block)
        if options.client == "async":
            results.update(asyncio.run(run_async(bt, options, scope)))
        else:
            results.update(run_blocking(bt, options, scope))
    home = json.dumps(os.path.expanduser("~"))[1:-1]  # each run has its own
    results = json.loads(json.dumps(results).replace(home, "<home>"))
    report = {
        "sdk": bt.__version__,
        "python": ".".join(map(str, sys.version_info[:3])),
        "client": options.client,
        "network": options.network,
        "block": block,
        "inputs": inputs,
        "seconds": round(time.monotonic() - started, 1),
        "results": results,
    }
    options.out.write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n")
    failed = sum("error" in row for row in results.values())
    print(f"{report['sdk']}: {len(results)} answers, {failed} of them errors, {report['seconds']} s")


if __name__ == "__main__":
    main()
