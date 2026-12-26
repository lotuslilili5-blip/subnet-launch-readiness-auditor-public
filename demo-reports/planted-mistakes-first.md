# Planted mistakes: the first run

This is what the checks noticed before we added questions. The later result is in
[planted-mistakes.md](planted-mistakes.md).

**120 of 200 noticed (60%).** One small mistake at a time was planted at a random place of the adapter, out of 3,022 places, and the published checks ran on it until one of them noticed.

| Check | Noticed first by it |
|---|---:|
| questions without a chain (`migrate prove --no-chain --all`, seconds) | 64 |
| messages between miners and validators (`interop.py`, seconds) | 6 |
| the local chain (`chain-proof/run.py`, minutes) | 50 |
| nobody noticed | 80 |

Before that, all checks ran on 20 copies without a mistake, and none of them raised a false alarm.

| Kind of mistake | Planted | Noticed |
|---|---:|---:|
| a lost result | 67 | 47 |
| a comparison | 43 | 31 |
| a number one too high | 41 | 14 |
| true / false | 23 | 8 |
| and / or | 12 | 9 |
| arithmetic | 8 | 7 |
| a lost not | 6 | 4 |

## Not noticed (80)

| Where | Was | Planted |
|---|---|---|
| `_SubtensorRecipes.get_metagraph_info` | `0` | `1` |
| `ss58_decode` | `0b0011_1111` | `64` |
| `_SubtensorRecipes.wait_for_block` | `True` | `None` |
| `__getattr__` | `not _ON_V10` | `bool(_ON_V10)` |
| `_async_block` | `1` | `2` |
| `register_limit_extrinsic` | `False` | `True` |
| `LoggingMachine.__call__` | `trace is not None` | `(trace is None)` |
| `is_in_admin_freeze_window` | `0` | `1` |
| `serve_extrinsic` | `True` | `False` |
| `commit_timelocked_weights_extrinsic` | `ExtrinsicResponse.from_exception(raise_error=raise_error, error=error)` | `None` |
| `MockSubtensor.force_register_neuron` | `self._get_most_recent_storage(subtensor_state["TotalStake"]) + stake.rao` | `(self._get_most_recent_storage(subtensor_state["TotalStake"]) - stake.rao)` |
| `normalize_max_weight` | `estimation.max() <= limit` | `(estimation.max() < limit)` |
| `LoggingMachine.__trace_on__` | `self.current_state_value == "Trace"` | `None` |
| `cast_shape` | `0` | `1` |
| `DynamicInfo.tao_to_alpha` | `0` | `1` |
| `Wallet.regenerate_coldkeypub` | `False` | `True` |
| `Config.__init__` | `default or DEFAULTS` | `(default and DEFAULTS)` |
| `_load` | `there` | `None` |
| `AxonMiddleware.synapse_to_response` | `synapse.axon.status_code == 200 and (not synapse.axon.status_message)` | `(synapse.axon.status_code == 200 or not synapse.axon.status_message)` |
| `_print_wrapper` | `wrapper` | `None` |
| `ExtrinsicResponse.with_log` | `level == "info"` | `(level != "info")` |
| `AxonMiddleware.dispatch` | `400` | `401` |
| `ss58_decode` | `8` | `9` |
| `SubnetHyperparameters.__contains__` | `item in self.hyperparameters` | `(item not in self.hyperparameters)` |
| `MockSubtensor.force_set_balance` | `0` | `1` |
| `Wallet.recreate` | `12` | `13` |
| `ss58_decode` | `2` | `3` |
| `BittensorConsole.info` | `3` | `4` |
| `Subtensor.__init__` | `False` | `True` |
| `_MetagraphRecipes._process_root_weights` | `0` | `1` |
| `register_limit_extrinsic` | `False` | `True` |
| `DynamicInfo.tao_to_alpha_with_slippage` | `(tao, Balance.from_rao(0))` | `None` |
| `DynamicInfo._from_dict` | `0` | `1` |
| `root_register_extrinsic` | `True` | `False` |
| `ScaleType.__index__` | `self.value` | `None` |
| `_ClientRecipes._external_ip` | `asyncio.get_running_loop().run_in_executor(None, get_external_ip) if self._awaits else get ...` | `None` |
| `_Adapter.__getattribute__` | `name != "__version__"` | `(name == "__version__")` |
| `Wallet.create_if_non_existent` | `self.coldkey_file.exists_on_device() or self.coldkeypub_file.exists_on_device()` | `(self.coldkey_file.exists_on_device() and self.coldkeypub_file.exists_on_device())` |
| `SubtensorApi.neurons` | `self._neurons` | `None` |
| `Keyfile.set_keypair` | `False` | `True` |
| `_SubtensorRecipes.get_timelocked_weight_commits` | `0` | `1` |
| `MockSubtensor.query_constant` | `self.block_number < block` | `(self.block_number <= block)` |
| `publish_metadata_extrinsic` | `True` | `False` |
| `Wallet._get` | `action == "read"` | `(action != "read")` |
| `_SubtensorRecipes.serve_axon` | `True` | `False` |
| `ss58_encode` | `ss58_format < 64` | `(ss58_format <= 64)` |
| `ExtrinsicResponse.unlock_wallet` | `not unlock.success` | `bool(unlock.success)` |
| `Keyfile.remove_password_from_env` | `known` | `None` |
| `MockSubtensor.create_subnet` | `1000` | `1001` |
| `_MetagraphRecipes._process_root_weights` | `0` | `1` |
| `_SubtensorRecipes.is_in_admin_freeze_window` | `0` | `1` |
| `Keypair.verify` | `1` | `2` |
| `MockSubtensor._get_axon_info` | `result` | `None` |
| `_is_valid_ed25519_pubkey` | `64` | `65` |
| `_SubtensorRecipes.reveal_weights` | `5` | `6` |
| `commit_weights_extrinsic` | `False` | `True` |
| `is_valid_bittensor_address_or_public_key` | `False` | `None` |
| `_async_block` | `1` | `None` |
| `AxonServeCallParams.copy` | `self.__class__( self.version, self.ip, self.port, self.ip_type, self.netuid, self.hotkey,  ...` | `None` |
| `_reason` | `{**error, "docs": said[error["name"]]}` | `None` |
| `_SubtensorRecipes.transfer` | `True` | `False` |
| `LoggingMachine.__call__` | `debug is not None` | `(debug is None)` |
| `MockSubtensor.do_serve_prometheus` | `False` | `True` |
| `SubtensorApi.__enter__` | `self` | `None` |
| `publish_metadata_extrinsic` | `False` | `True` |
| `NonTorchMetagraph.__init__` | `0` | `1` |
| `MockSubtensor.do_transfer` | `True` | `False` |
| `_Chain.get_metadata_call_function` | `None if parameters is None else _CallFunction(parameters)` | `None` |
| `Synapse.body_hash` | `len(required_hash_fields) == len(required_hash_fields)` | `(len(required_hash_fields) != len(required_hash_fields))` |
| `ss58_encode` | `47` | `48` |
| `Keyfile.__init__` | `False` | `True` |
| `convert_weight_uids_and_vals_to_tensor` | `0` | `1` |
| `event_loop_is_running` | `True` | `None` |
| `AxonInfo.to_string` | `0` | `1` |
| `_find` | `inside == "bittensor"` | `(inside != "bittensor")` |
| `ss58_encode` | `1` | `2` |
| `NeuronInfo._from_dict` | `0` | `1` |
| `WeightCommitInfo.from_vec_u8_v2` | `(account_id, commit_block, commit_hex, round_number)` | `None` |
| `DelegateInfoLite._from_dict` | `DelegateInfoLite( delegate_ss58=decoded["delegate_ss58"], take=u16_normalized_float(decode ...` | `None` |
| `MockSubtensor.commit` | `uid is None` | `(uid is not None)` |

It says how good the checks are at noticing small mistakes in the adapter. It does not say how many mistakes are in it, and nothing about a subnet's own code. [`examples/planted-mistakes/run.py`](../examples/planted-mistakes/run.py) does it again; every mistake is in [`planted-mistakes-first.json`](planted-mistakes-first.json).

## What ran

- bittensor 10.5.0 against the adapter on bittensor 11.3.16, seed 20261226
- `bittensor_v10.py`: SHA-256 `e2105ea68fb050d9459beab1ce7ec08e66775508861f126add72b11c70ade6e6`
- `bittensor_v10_net.py`: SHA-256 `d05413c0a596ad9ea730e1e319069421a976a1e868e75b4d410cf6437b468ea9`
