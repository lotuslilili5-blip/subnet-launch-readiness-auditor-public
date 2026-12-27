# Planted mistakes: would the checks notice a wrong adapter?

**157 of 200 noticed (78%).** One small mistake at a time was planted at a random place of the adapter, out of 3,028 places, and the published checks ran on it until one of them noticed.

| Check | Noticed first by it |
|---|---:|
| questions without a chain (`migrate prove --no-chain --all`, seconds) | 115 |
| messages between miners and validators (`interop.py`, seconds) | 2 |
| the local chain (`chain-proof/run.py`, minutes) | 40 |
| nobody noticed | 43 |

Before that, all checks ran on 20 copies without a mistake, and none of them raised a false alarm.

| Kind of mistake | Planted | Noticed |
|---|---:|---:|
| a lost result | 63 | 47 |
| a comparison | 46 | 36 |
| a number one too high | 41 | 32 |
| true / false | 22 | 19 |
| and / or | 10 | 7 |
| a lost not | 9 | 8 |
| arithmetic | 9 | 8 |

## Not noticed (43)

Each of these was read by hand. Some change nothing that a caller can see; the others are real blind spots.

| Where | Was | Planted | Why nobody noticed |
|---|---|---|---|
| `DendriteMixin.__repr__` | `self.__str__()` | `None` | Blind spot: only the text that Python shows for a dendrite; `str()` of it is asked about, `repr()` is not. |
| `LoggingMachine.before_enable_info` | `logger.name in self._primary_loggers` | `(logger.name not in self._primary_loggers)` | Blind spot: which other programs' loggers become louder with `logging.set_info()`. |
| `_open_substrate` | `(addons.RetryAsyncSubstrate if awaits else addons.RetrySyncSubstrate)( **options, fallback ...` | `None` | Blind spot: the raw client with fallback or archive endpoints. The local chain has one endpoint. |
| `_block_log` | `1` | `2` | Blind spot: an entry without data in a block's header, as after an upgrade of the chain. No compared block had one. |
| `MockSubtensor._get_prometheus_info` | `PrometheusInfoDict.default()` | `None` | Blind spot: this path of `MockSubtensor`, the chain in memory for tests, is not asked about. |
| `_refusal` | `receipt is not None` | `(receipt is None)` | Blind spot: how the refusal of a call that got into a block is worded when bittensor 11 gives no receipt. |
| `Tensor.serialize` | `Tensor(buffer=data_buffer, shape=shape, dtype=dtype)` | `None` | Blind spot: `Tensor.serialize`, called by its name. `bt.tensor(...)`, which programs use, is asked about. |
| `MockSubtensor.set_difficulty` | `netuid not in subtensor_state["NetworksAdded"]` | `(netuid in subtensor_state["NetworksAdded"])` | Blind spot: this path of `MockSubtensor`, the chain in memory for tests, is not asked about. |
| `get_async_subtensor` | `sub` | `None` | Blind spot: the shortcut `get_async_subtensor`. The proof makes its clients with `AsyncSubtensor`. |
| `_Receipt.__str__` | `f"{'Async' * isinstance(self, _AsyncReceipt)}ExtrinsicReceipt({self.extrinsic_hash}), " f" ...` | `None` | Blind spot: only the text of a receipt. |
| `MetagraphMixin.__deepcopy__` | `key == "subtensor"` | `(key != "subtensor")` | Blind spot: a deep copy of a metagraph; the copy is not looked at. |
| `_is_valid_ss58_address` | `False` | `True` | Blind spot: whether `is_valid_ss58_address` says no to text that starts with 0x. |
| `_MetagraphRecipes.sync` | `300` | `301` | Nothing to notice: from which age on a warning about old blocks is logged, 300 or 301. |
| `_Group.__getattr__` | `name in _LEFT_OUT and name in _GROUPS[self._group].split()` | `(name in _LEFT_OUT or name in _GROUPS[self._group].split())` | Blind spot: the words of the error for a call that the adapter does not have, in the grouped client. |
| `transfer_extrinsic` | `0` | `1` | Nothing changes: 0 or 1 rao of 10**9, for the check before a transfer that may empty the account. |
| `_as_v10` | `SubstrateRequestException(str(error))` | `None` | Blind spot: errors of bittensor 11 that have no class of their own in bittensor 10. None came up. |
| `BtFileFormatter.formatTime` | `s` | `None` | Blind spot: the time in a log file's lines. It is another one in each run, so it is left out of the comparison. |
| `DendriteMixin.forward` | `streaming != is_streaming_subclass` | `(streaming == is_streaming_subclass)` | Blind spot: a warning in the log about the `streaming` argument. |
| `MockSubtensor._get_axon_info` | `netuid not in subtensor_state["Axons"]` | `(netuid in subtensor_state["Axons"])` | Blind spot: this path of `MockSubtensor`, the chain in memory for tests, is not asked about. |
| `get_max_logger_name_length` | `len(name) > max_length` | `(len(name) >= max_length)` | Nothing changes: the longest name is as long as itself. |
| `SubtensorMixin._check_and_log_network_settings` | `self.network == "finney"` | `(self.network != "finney")` | Blind spot: a line in the log of a client that is made with `log_verbose`. |
| `Wallet.create_new_hotkey` | `False` | `True` | Blind spot: a default. The wallets of bittensor 10 do not say theirs, so they are not compared by their arguments. |
| `ScaleType.__le__` | `self.value <= getattr(other, "value_serialized", other)` | `None` | Blind spot: `<=` between a raw value from the chain and a number. |
| `_load` | `importlib.import_module(name)` | `None` | Nothing to notice where bittensor is installed: the line is for programs that put another module in its place. |
| `_MetagraphRecipes._get_all_stakes_from_chain` | `subnet_state` | `None` | Blind spot: what an inner step of `metagraph.sync` returns on subnet 0. The fields that it fills are compared. |
| `ExtrinsicResponse.unlock_wallet` | `"pub" not in nonce_key` | `("pub" in nonce_key)` | Blind spot: a transfer whose nonce belongs to the hotkey while the coldkey signs. |
| `Keypair.generate_mnemonic` | `18` | `19` | Blind spot: that a mnemonic of 18 words can be made. |
| `MockSubtensor.get_commitment` | `block or self.block_number` | `(block and self.block_number)` | Blind spot: this path of `MockSubtensor`, the chain in memory for tests, is not asked about. |
| `PriorityThreadPoolExecutor.submit` | `0` | `1` | Nothing to notice: a random priority where a request has none. |
| `_SubtensorRecipes.get_stake_info_for_coldkey` | `0` | `1` | Nothing to notice on this chain: a stake of exactly 1 rao, which the async client would hide. |
| `_Chain.get_metadata_call_function` | `None if parameters is None else _CallFunction(parameters)` | `None` | Blind spot: `get_metadata_call_function` of the raw client. |
| `_SubtensorRecipes.get_commitment` | `""` | `None` | Blind spot: `get_commitment` for a uid that does not exist. |
| `AxonInfo.__repr__` | `self.__str__()` | `None` | Blind spot: only the text that Python shows for an `AxonInfo`. |
| `_block_log` | `0` | `1` | Blind spot: an entry of the kind Other in a block's header. No compared block had one. |
| `MockSubtensor.do_transfer` | `dest_bal + transfer_balance` | `(dest_bal - transfer_balance)` | Blind spot: what the receiver has after a transfer in `MockSubtensor` when the account had money before. |
| `_open_substrate` | `True` | `False` | Blind spot: an option of the raw client with fallback or archive endpoints. The local chain has one endpoint. |
| `SubtensorApi.__aenter__` | `not self.is_async` | `bool(self.is_async)` | Blind spot: `async with SubtensorApi(...)`. |
| `_SubtensorRecipes.get_metagraph_info` | `0` | `1` | Blind spot: `get_metagraph_info` with a choice of fields that leaves out the first one. |
| `_block_log` | `kind or log` | `(kind and log)` | Blind spot: an entry without data in a block's header, as after an upgrade of the chain. No compared block had one. |
| `_SubtensorRecipes.set_weights` | `1` | `2` | Blind spot: how often `set_weights` tries again after a refusal. |
| `MockSubtensor.query_map_subtensor` | `MockMapResult([])` | `None` | Blind spot: this path of `MockSubtensor`, the chain in memory for tests, is not asked about. |
| `Wallet._regenerated` | `Keypair.create_from_seed(seed, crypto_type)` | `None` | Blind spot: a wallet made again from a seed. The questions make one again from a mnemonic. |
| `_awaiting_at` | `block_hash is not None` | `(block_hash is None)` | Blind spot: an async read at a `block_hash`, which would be answered for the newest block; there the answer was the same. |

## The run before this one

With the questions we had then, 120 of 200 (60%) were noticed: [all of them](planted-mistakes-first.md), seed 20261226. We read the others, added questions of the same kinds, and drew new mistakes for this run, which nobody had seen when the questions were written. The new questions also found two real mistakes in the adapter, now fixed ([changelog](../CHANGELOG.md)).

It says how good the checks are at noticing small mistakes in the adapter. It does not say how many mistakes are in it, and nothing about a subnet's own code. [`examples/planted-mistakes/run.py`](../examples/planted-mistakes/run.py) does it again; every mistake is in [`planted-mistakes.json`](planted-mistakes.json).

## What ran

- bittensor 10.5.0 against the adapter on bittensor 11.3.16, seed 20270103
- `bittensor_v10.py`: SHA-256 `b498592730eebc908d6b386d2899eeff6b80ae09e101ee1c65da7c4e3bc2f4a8`
- `bittensor_v10_net.py`: SHA-256 `d05413c0a596ad9ea730e1e319069421a976a1e868e75b4d410cf6437b468ea9`
