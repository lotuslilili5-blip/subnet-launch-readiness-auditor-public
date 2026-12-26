# Bittensor 11 migration scan: before

bittensor 10.5.0 → 11.3.16 · 263 findings in 22 files (35 Python files scanned) · 46% of A–C findings are automatic rewrites

> Mappings come from the bittensor 10.5.0 and 11.3.16 sources and were checked against the official migration guide (docs/migration.mdx in RaoFoundation/subtensor at commit a6f6ac7f, 2026-12-21); where the two disagree, findings follow the source. A finding that says "The migration guide maps it to" repeats the guide's target, which 11.3.16 has, without comparing its arguments or result with 10.x.

| Tier | Meaning | Findings | Files |
|---|---|---:|---:|
| A | automatic rewrite | 120 | 13 |
| B | task with an exact v11 target | 117 | 16 |
| C | structural: scaffold and tasks | 26 | 11 |
| U | uncertain: dynamic access | 0 | 0 |

## Dependencies

No bittensor requirement found.

### A-LOG-CALL — bittensor logging call with one message (101)

logger.<level>(message). Use a standard library logger (logger = logging.getLogger(__name__)) and pair the change with the logging-configuration task, so levels that bt.logging setters switched on still show.

- `docs/stream_tutorial/miner.py:27` `bt.logging.info(self.config)  # TODO: duplicate print?` → `logger.info(self.config)`
  bittensor.logging is not in 11.3; the SDK says: "use the standard `logging` module; the SDK logs under the 'bittensor' logger namespace".
- `docs/stream_tutorial/miner.py:36` `bt.logging.info(f"Wallet {self.wallet}")` → `logger.info(f"Wallet {self.wallet}")`
- `docs/stream_tutorial/miner.py:40` `bt.logging.info(f"Subtensor: {self.subtensor}")` → `logger.info(f"Subtensor: {self.subtensor}")`
- `docs/stream_tutorial/miner.py:41` `bt.logging.info(` → `logger.info( … )`
- `docs/stream_tutorial/miner.py:47` `bt.logging.info(f"Metagraph: {self.metagraph}")` → `logger.info(f"Metagraph: {self.metagraph}")`
- `docs/stream_tutorial/miner.py:50` `bt.logging.error(` → `logger.error( … )`
- `docs/stream_tutorial/miner.py:59` `bt.logging.info(f"Running miner on uid: {self.my_subnet_uid}")` → `logger.info(f"Running miner on uid: {self.my_subnet_uid}")`
- `docs/stream_tutorial/miner.py:66` `bt.logging.info(f"Attaching forward function to axon.")` → `logger.info(f"Attaching forward function to axon.")`
- `docs/stream_tutorial/miner.py:71` `bt.logging.info(f"Axon created: {self.axon}")` → `logger.info(f"Axon created: {self.axon}")`
- `docs/stream_tutorial/miner.py:150` `bt.logging.error(` → `logger.error( … )`
- `docs/stream_tutorial/miner.py:158` `bt.logging.info(` → `logger.info( … )`
- `docs/stream_tutorial/miner.py:164` `bt.logging.info(` → `logger.info( … )`
- `docs/stream_tutorial/miner.py:171` `bt.logging.info(f"Miner starting at block: {self.last_epoch_block}")` → `logger.info(f"Miner starting at block: {self.last_epoch_block}")`
- `docs/stream_tutorial/miner.py:174` `bt.logging.info(f"Starting main loop")` → `logger.info(f"Starting main loop")`
- `docs/stream_tutorial/miner.py:212` `bt.logging.info(log)` → `logger.info(log)`
- `docs/stream_tutorial/miner.py:224` `bt.logging.error(traceback.format_exc())` → `logger.error(traceback.format_exc())`
- `docs/stream_tutorial/miner.py:232` `bt.logging.debug("Starting miner in background thread.")` → `logger.debug("Starting miner in background thread.")`
- `docs/stream_tutorial/miner.py:237` `bt.logging.debug("Started")` → `logger.debug("Started")`
- `docs/stream_tutorial/miner.py:244` `bt.logging.debug("Stopping miner in background thread.")` → `logger.debug("Stopping miner in background thread.")`
- `docs/stream_tutorial/miner.py:248` `bt.logging.debug("Stopped")` → `logger.debug("Stopped")`
- … and 81 more (see --json)

### A-LOG-LEVEL — bittensor logging level the standard library lacks (14)

trace() becomes logger.debug() and success() becomes logger.info(). Use a standard library logger (logger = logging.getLogger(__name__)) and pair the change with the logging-configuration task, so levels that bt.logging setters switched on still show.

- `docs/stream_tutorial/miner.py:219` `bt.logging.success("Miner killed by keyboard interrupt.")` → `logger.info("Miner killed by keyboard interrupt.")`
  bittensor.logging is not in 11.3; the SDK says: "use the standard `logging` module; the SDK logs under the 'bittensor' logger namespace". The standard library has no success() level; it becomes info().
- `docs/stream_tutorial/miner.py:322` `bt.logging.trace("HI. PROMPT()")` → `logger.debug("HI. PROMPT()")`
  bittensor.logging is not in 11.3; the SDK says: "use the standard `logging` module; the SDK logs under the 'bittensor' logger namespace". The standard library has no trace() level; it becomes debug().
- `docs/stream_tutorial/miner.py:348` `bt.logging.trace("HI. _PROMPT()")` → `logger.debug("HI. _PROMPT()")`
- `docs/stream_tutorial/miner.py:358` `bt.logging.trace(f"appending token: {token}")` → `logger.debug(f"appending token: {token}")`
- `docs/stream_tutorial/miner.py:385` `bt.logging.trace(f"Streamed tokens: {joined_buffer}")` → `logger.debug(f"Streamed tokens: {joined_buffer}")`
- `docs/stream_tutorial/miner.py:388` `bt.logging.trace(f"message in _prompt: {message}")` → `logger.debug(f"message in _prompt: {message}")`
- `docs/stream_tutorial/miner.py:390` `bt.logging.trace(f"token streamer: {token_streamer}")` → `logger.debug(f"token streamer: {token_streamer}")`
- `neurons/miner.py:111` `bt.logging.trace(` → `logger.debug( … )`
- `neurons/miner.py:124` `bt.logging.trace(` → `logger.debug( … )`
- `neurons/miner.py:162` `bt.logging.trace(` → `logger.debug( … )`
- `template/base/miner.py:136` `bt.logging.success("Miner killed by keyboard interrupt.")` → `logger.info("Miner killed by keyboard interrupt.")`
  bittensor.logging is not in 11.3; the SDK says: "use the standard `logging` module; the SDK logs under the 'bittensor' logger namespace". The standard library has no success() level; it becomes info().
- `template/base/neuron.py:172` `bt.logging.trace(` → `logger.debug( … )`
  bittensor.logging is not in 11.3; the SDK says: "use the standard `logging` module; the SDK logs under the 'bittensor' logger namespace". The standard library has no trace() level; it becomes debug().
- `template/base/neuron.py:177` `bt.logging.trace(` → `logger.debug( … )`
- `template/base/validator.py:164` `bt.logging.success("Validator killed by keyboard interrupt.")` → `logger.info("Validator killed by keyboard interrupt.")`
  bittensor.logging is not in 11.3; the SDK says: "use the standard `logging` module; the SDK logs under the 'bittensor' logger namespace". The standard library has no success() level; it becomes info().

### A-BLOCK — subtensor.get_current_block(): a property now (5)

Read the property instead: subtensor.block.

- `docs/stream_tutorial/miner.py:170` `self.last_epoch_block = self.subtensor.get_current_block()` → `self.subtensor.block` (matched by name)
  Subtensor.get_current_block() is not in 11.3; the current block is the property Subtensor.block.
- `docs/stream_tutorial/miner.py:181` `current_block = self.subtensor.get_current_block()` → `self.subtensor.block` (matched by name)
- `docs/stream_tutorial/miner.py:188` `current_block = self.subtensor.get_current_block()` → `self.subtensor.block` (matched by name)
- `docs/stream_tutorial/miner.py:195` `self.last_epoch_block = self.subtensor.get_current_block()` → `self.subtensor.block` (matched by name)
- `template/utils/misc.py:112` `return self.subtensor.get_current_block()` → `self.subtensor.block` (matched by name)

### B-LOG-ARGS — bittensor logging call with prefix, suffix or extra arguments (23)

bt.logging joined its 2nd and 3rd arguments as prefix - message - suffix; the standard library reads extra arguments as %-format values. Build the string yourself, e.g. logger.info(f"{prefix} - {message}").

- `template/base/utils/weight_utils.py:153` `bittensor.logging.debug("weights", weights)`
  bittensor.logging is not in 11.3; the SDK says: "use the standard `logging` module; the SDK logs under the 'bittensor' logger namespace". This call does not pass exactly one message, or passes bt.logging-only arguments such as prefix or suffix.
- `template/base/utils/weight_utils.py:154` `bittensor.logging.debug("netuid", netuid)`
- `template/base/utils/weight_utils.py:155` `bittensor.logging.debug("subtensor", subtensor)`
- `template/base/utils/weight_utils.py:156` `bittensor.logging.debug("metagraph", metagraph)`
- `template/base/utils/weight_utils.py:171` `bittensor.logging.debug("quantile", quantile)`
- `template/base/utils/weight_utils.py:172` `bittensor.logging.debug("min_allowed_weights", min_allowed_weights)`
- `template/base/utils/weight_utils.py:173` `bittensor.logging.debug("max_weight_limit", max_weight_limit)`
- `template/base/utils/weight_utils.py:183` `bittensor.logging.debug("final_weights", final_weights)`
- `template/base/utils/weight_utils.py:194` `bittensor.logging.debug("final_weights", weights)`
- `template/base/utils/weight_utils.py:200` `bittensor.logging.debug("non_zero_weights", non_zero_weights)`
- `template/base/utils/weight_utils.py:208` `bittensor.logging.debug("max_exclude", max_exclude)`
- `template/base/utils/weight_utils.py:209` `bittensor.logging.debug("exclude_quantile", exclude_quantile)`
- `template/base/utils/weight_utils.py:210` `bittensor.logging.debug("lowest_quantile", lowest_quantile)`
- `template/base/utils/weight_utils.py:217` `bittensor.logging.debug("non_zero_weight_uids", non_zero_weight_uids)`
- `template/base/utils/weight_utils.py:218` `bittensor.logging.debug("non_zero_weights", non_zero_weights)`
- `template/base/utils/weight_utils.py:224` `bittensor.logging.debug("final_weights", normalized_weights)`
- `template/base/validator.py:245` `bt.logging.debug("raw_weights", raw_weights)`
- `template/base/validator.py:246` `bt.logging.debug("raw_weight_uids", str(self.metagraph.uids.tolist()))`
- `template/base/validator.py:258` `bt.logging.debug("processed_weights", processed_weights)`
- `template/base/validator.py:259` `bt.logging.debug("processed_weight_uids", processed_weight_uids)`
- … and 3 more (see --json)

### B-LOG-CONFIG — bittensor logging configuration (8)

Configure the standard library instead: logging.basicConfig(level=...) for your own code and logging.getLogger('bittensor').setLevel(...) for the SDK's logs.

- `docs/stream_tutorial/config.py:8` `bt.logging.check_config(config)`
  bittensor.logging is not in 11.3; the SDK says: "use the standard `logging` module; the SDK logs under the 'bittensor' logger namespace".
- `docs/stream_tutorial/config.py:91` `bt.logging.add_args(parser)`
- `docs/stream_tutorial/miner.py:32` `bt.logging.set_config(config=self.config.logging)`
- `template/base/neuron.py:69` `bt.logging.set_config(config=self.config.logging)`
- `template/utils/config.py:46` `bt.logging.check_config(config)`
- `template/utils/config.py:67` `bt.logging.register_primary_logger(events_logger.name)`
- `template/utils/config.py:257` `bt.logging.add_args(parser)`
- `tests/test_template_validator.py:111` `with self.assertLogs(bt.logging, level="WARNING") as cm:` (test file)

### B-SUBTENSOR — Subtensor method or attribute that 11.3 does not have (17)

Use the 11.3 call named in the finding; reads moved to namespaces such as subtensor.subnets, subtensor.neurons and subtensor.staking.

- `docs/stream_tutorial/miner.py:42` `f"Running miner for subnet: {self.config.netuid} on network: {self.subtensor.chain_endpoint} with config:"` → `self.subtensor.endpoint` (matched by name)
  Subtensor.chain_endpoint is not in bittensor 11.3. The URL the client connects to is now endpoint; network still names the network.
- `docs/stream_tutorial/miner.py:46` `self.metagraph = self.subtensor.metagraph(self.config.netuid)` → `self.subtensor.subnets.metagraph(self.config.netuid)` (matched by name)
  Subtensor.metagraph is not in bittensor 11.3. Returns an 11.3 Metagraph snapshot (hotkeys, coldkeys, neurons); `lite` and `mechid` are gone and S, I, uids, axons become per-neuron fields.
- `docs/stream_tutorial/miner.py:146` `if not self.subtensor.is_hotkey_registered(` → `self.subtensor.neurons.uid(netuid=self.config.netuid, … hotkey_ss58=self.wallet.hotkey.ss58_address,) is not None` (matched by name)
  Subtensor.is_hotkey_registered is not in bittensor 11.3. With a netuid this is neurons.uid(hotkey, netuid) is not None; without one use bool(subtensor.neurons.netuids_for_hotkey(hotkey)).
- `docs/stream_tutorial/miner.py:197` `metagraph = self.subtensor.metagraph(` → `use bittensor.Subtensor.subnets.metagraph` (matched by name)
  Subtensor.metagraph is not in bittensor 11.3. Returns an 11.3 Metagraph snapshot (hotkeys, coldkeys, neurons); `lite` and `mechid` are gone and S, I, uids, axons become per-neuron fields. In 11.3 bittensor.Subtensor.subnets.metagraph(netuid, block, *, commitments, revealed_encoding) does not accept lite=.
- `template/base/neuron.py:93` `self.metagraph = self.subtensor.metagraph(self.config.netuid)` → `self.subtensor.subnets.metagraph(self.config.netuid)`
  Subtensor.metagraph is not in bittensor 11.3. Returns an 11.3 Metagraph snapshot (hotkeys, coldkeys, neurons); `lite` and `mechid` are gone and S, I, uids, axons become per-neuron fields.
- `template/base/neuron.py:107` `f"Running neuron on subnet: {self.config.netuid} with uid {self.uid} using network: {self.subtensor.chain_endpoint}"` → `self.subtensor.endpoint`
  Subtensor.chain_endpoint is not in bittensor 11.3. The URL the client connects to is now endpoint; network still names the network.
- `template/base/neuron.py:137` `if not self.subtensor.is_hotkey_registered(` → `self.subtensor.neurons.uid(netuid=self.config.netuid, … hotkey_ss58=self.wallet.hotkey.ss58_address,) is not None`
  Subtensor.is_hotkey_registered is not in bittensor 11.3. With a netuid this is neurons.uid(hotkey, netuid) is not None; without one use bool(subtensor.neurons.netuids_for_hotkey(hotkey)).
- `template/base/utils/weight_utils.py:160` `metagraph = subtensor.metagraph(netuid)` → `subtensor.subnets.metagraph(netuid)`
  Subtensor.metagraph is not in bittensor 11.3. Returns an 11.3 Metagraph snapshot (hotkeys, coldkeys, neurons); `lite` and `mechid` are gone and S, I, uids, axons become per-neuron fields.
- `template/base/utils/weight_utils.py:169` `min_allowed_weights = subtensor.min_allowed_weights(netuid=netuid)` → `subtensor.hyperparameters.min_allowed_weights(netuid=netuid)`
  Subtensor.min_allowed_weights is not in bittensor 11.3. Same value; block is keyword-only.
- `template/base/utils/weight_utils.py:170` `max_weight_limit = subtensor.max_weight_limit(netuid=netuid)` → `subtensor.hyperparameters.max_weight_limit(netuid=netuid) / 65535`
  Subtensor.max_weight_limit is not in bittensor 11.3. 11.3 returns the raw u16 limit (0 to 65535); dividing by 65535 gives the fraction 10.x returned. block is keyword-only.
- `template/base/validator.py:95` `self.subtensor.serve_axon(` → `use bittensor.ServeAxon` (matched by name)
  Subtensor.serve_axon is not in bittensor 11.3. subtensor.execute(bittensor.ServeAxon(netuid=netuid, ip=ip, port=port), wallet) with the axon's external ip and port: there is no Axon argument, and a TLS certificate goes through bittensor.ServeAxonTls. execute() returns an ExtrinsicResult where 10.x returned an ExtrinsicResponse, and wait_for_inclusion, wait_for_finalization and period move to execute().
- `template/base/validator.py:272` `result, msg = self.subtensor.set_weights(` → `use bittensor.SetWeights` (matched by name)
  Subtensor.set_weights is not in bittensor 11.3. Run the intent on this client: subtensor.execute(bittensor.SetWeights(netuid=netuid, uids=uids, weights=weights, mechid=mechid), wallet), or pass weights as a {uid: weight} mapping. wait_for_inclusion, wait_for_finalization and period move to execute(); it returns an ExtrinsicResult (check .success or call .raise_for_failure()) instead of (success, message). version_key now defaults to 0, not the SDK version: pass the subnet's key if it enforces one. bittensor.set_weights(...) is no drop-in: it connects to its own network argument (finney by default), not to this client.
- `tests/test_mock.py:13` `neurons = subtensor.neurons(netuid=netuid)` → `subtensor.neurons.all(netuid=netuid, lite=False)` (matched by name, test file)
  Subtensor.neurons changed in bittensor 11.3: it is a namespace of neuron reads, not a method. subtensor.neurons.all(netuid, lite=False) lists the neurons as Neuron records (uid, hotkey, coldkey, active, validator_permit, last_update, total_stake), with the weights and bonds only in .raw; lite=True, the default, leaves them out.
- `tests/test_mock.py:15` `assert subtensor.subnet_exists(netuid)` → `use bittensor.Subtensor.query` (matched by name, test file)
  Subtensor.subnet_exists is not in bittensor 11.3. 10.x read the NetworksAdded storage item; in 11.3 that is bool(subtensor.query(bittensor.storage.SubtensorModule.NetworksAdded, [netuid])). subtensor.subnets.subnet(netuid) returns an object for every number: there it is the state that tells, None for a subnet that does not exist.
- `tests/test_mock.py:18` `assert subtensor.chain_endpoint == "mock_endpoint"` → `subtensor.endpoint` (matched by name, test file)
  Subtensor.chain_endpoint is not in bittensor 11.3. The URL the client connects to is now endpoint; network still names the network.
- `tests/test_mock.py:23` `assert subtensor.is_hotkey_registered(` → `subtensor.neurons.uid(netuid=netuid, hotkey_ss58=wallet.hotkey.ss58_address) is not None` (matched by name, test file)
  Subtensor.is_hotkey_registered is not in bittensor 11.3. With a netuid this is neurons.uid(hotkey, netuid) is not None; without one use bool(subtensor.neurons.netuids_for_hotkey(hotkey)).
- `tests/test_mock.py:29` `assert subtensor.is_hotkey_registered(` → `subtensor.neurons.uid(netuid=netuid, hotkey_ss58=neuron.hotkey) is not None` (matched by name, test file)

### B-METAGRAPH — Metagraph constructor or attribute that 11.3 does not have (40)

Fetch metagraphs with subtensor.subnets.metagraph(netuid) and read per-neuron fields from metagraph.neurons.

- `docs/stream_tutorial/client.py:32` `metagraph = bt.metagraph(` → `subtensor.subnets.metagraph(netuid)`
  bittensor.metagraph is a module in 11.3, not a metagraph constructor. Fetch one with subtensor.subnets.metagraph(netuid).
- `docs/stream_tutorial/client.py:37` `axon = metagraph.axons[my_uid]` → `[n.axon for n in metagraph.neurons]`
  Metagraph.axons is not in bittensor 11.3.
- `docs/stream_tutorial/miner.py:204` `f"Block:{metagraph.block.item()} | "` → `metagraph.block` (matched by name)
  Metagraph.block is a plain int in 11.3, so .item() fails.
- `docs/stream_tutorial/miner.py:205` `f"Stake:{metagraph.S[self.my_subnet_uid]} | "` → `[n.total_stake for n in metagraph.neurons]` (matched by name)
  Metagraph.S is not in bittensor 11.3.
- `docs/stream_tutorial/miner.py:208` `f"Consensus:{metagraph.C[self.my_subnet_uid] } | "` → `[n.consensus for n in metagraph.neurons]` (matched by name)
  Metagraph.C is not in bittensor 11.3.
- `docs/stream_tutorial/miner.py:209` `f"Incentive:{metagraph.I[self.my_subnet_uid]} | "` → `[n.incentive for n in metagraph.neurons]` (matched by name)
  Metagraph.I is not in bittensor 11.3.
- `docs/stream_tutorial/miner.py:210` `f"Emission:{metagraph.E[self.my_subnet_uid]}"` → `[n.emission for n in metagraph.neurons]` (matched by name)
  Metagraph.E is not in bittensor 11.3.
- `neurons/miner.py:118` `if not self.metagraph.validator_permit[uid]:` → `[n.validator_permit for n in self.metagraph.neurons]` (matched by name)
  Metagraph.validator_permit is not in bittensor 11.3.
- `neurons/miner.py:160` `self.metagraph.S[caller_uid]` → `[n.total_stake for n in self.metagraph.neurons]` (matched by name)
  Metagraph.S is not in bittensor 11.3.
- `template/api/get_query_axons.py:39` `axons = [metagraph.axons[uid] for uid in uids]` → `[n.axon for n in metagraph.neurons]` (matched by name)
  Metagraph.axons is not in bittensor 11.3.
- `template/api/get_query_axons.py:84` `for uid in metagraph.uids` → `[n.uid for n in metagraph.neurons]` (matched by name)
  Metagraph.uids is not in bittensor 11.3.
- `template/api/get_query_axons.py:85` `if metagraph.validator_trust[uid] > 0` → `[v / 65535 for v in subtensor.query(bittensor.storage.SubtensorModule.ValidatorTrust, [metagraph.netuid], block=metagraph.block)] (the 11.3 metagraph leaves it out)` (matched by name)
  Metagraph.validator_trust is not in bittensor 11.3.
- `template/api/get_query_axons.py:87` `top_uids = np.where(metagraph.S > np.quantile(metagraph.S, 1 - n))[` → `[n.total_stake for n in metagraph.neurons]` (matched by name)
  Metagraph.S is not in bittensor 11.3.
- `template/api/get_query_axons.py:87` `top_uids = np.where(metagraph.S > np.quantile(metagraph.S, 1 - n))[` → `[n.total_stake for n in metagraph.neurons]` (matched by name)
- `template/api/get_query_axons.py:121` `metagraph = bt.metagraph(netuid=21)` → `subtensor.subnets.metagraph(21)`
  bittensor.metagraph is a module in 11.3, not a metagraph constructor. Fetch one with subtensor.subnets.metagraph(netuid).
- `template/api/get_query_axons.py:129` `return [metagraph.axons[uid] for uid in query_uids]` → `[n.axon for n in metagraph.neurons]`
  Metagraph.axons is not in bittensor 11.3.
- `template/base/miner.py:119` `self.block - self.metagraph.last_update[self.uid]` → `[n.last_update for n in self.metagraph.neurons]` (matched by name)
  Metagraph.last_update is not in bittensor 11.3.
- `template/base/miner.py:196` `self.metagraph.sync(subtensor=self.subtensor)` → `self.metagraph = subtensor.subnets.metagraph(self.metagraph.netuid)` (matched by name)
  Metagraph.sync is not in bittensor 11.3.
- `template/base/neuron.py:152` `self.block - self.metagraph.last_update[self.uid]` → `[n.last_update for n in self.metagraph.neurons]`
  Metagraph.last_update is not in bittensor 11.3.
- `template/base/neuron.py:166` `(self.block - self.metagraph.last_update[self.uid])` → `[n.last_update for n in self.metagraph.neurons]`
- … and 20 more (see --json)

### B-MOVED — name that moved to a new 11.3 location (2)

Import it from the 11.3 location named in the finding.

- `tests/helpers.py:21` `NeuronInfo,` → `from bittensor import Neuron as NeuronInfo` (test file)
  bittensor.NeuronInfo moved to bittensor.Neuron in 11.3. Field names differ; check each field you read.
- `tests/test_mock.py:28` `assert type(neuron) == bt.NeuronInfo` → `bittensor.Neuron` (test file)

### B-UNKNOWN — bittensor name that 11.3 does not define (23)

Find the 11.3 replacement for this name, unless a later 11.3 release added it.

- `docs/stream_tutorial/config.py:12` `config.wallet.get("name", bt.defaults.wallet.name),`
  bittensor.defaults is not in bittensor 11.3.16, and not in 10.5.0 either.
- `docs/stream_tutorial/config.py:13` `config.wallet.get("hotkey", bt.defaults.wallet.hotkey),`
- `template/api/dummy.py:23` `from bittensor.subnets import SubnetsAPI`
  bittensor.subnets is not in bittensor 11.3.16, and not in 10.5.0 either.
- `template/api/dummy.py:26` `class DummyAPI(SubnetsAPI):`
- `template/base/neuron.py:83` `self.wallet = bt.MockWallet(config=self.config)`
  bittensor.MockWallet is not in bittensor 11.3.16, and not in 10.5.0 either.
- `tests/helpers.py:22` `AxonInfo,` → `Each neuron of subtensor.subnets.metagraph(netuid) has the address it serves in .axon ("ip:port", or None), next to .hotkey and .coldkey; the chain's whole record is in the metagraph's .raw["axons"].` (test file)
  bittensor.AxonInfo is not in bittensor 11.3.16.
- `tests/helpers.py:23` `PrometheusInfo,` → `subtensor.query(bittensor.storage.SubtensorModule.Prometheus, [netuid, hotkey_ss58]) reads the record, and the intent bittensor.ServePrometheus publishes it.` (test file)
  bittensor.PrometheusInfo is not in bittensor 11.3.16.
- `tests/helpers.py:24` `__ss58_format__,` (test file)
  bittensor.__ss58_format__ is not in bittensor 11.3.16, and not in 10.5.0 either.
- `tests/helpers.py:26` `from bittensor.mock.wallet_mock import MockWallet as _MockWallet` → `11.3 has no mock chain or mock wallet. Test against a local node, bittensor.Subtensor("local"), or put a unittest.mock.MagicMock() with the answers you need in the client's place (not spec=bittensor.Subtensor: only an instance has the groups such as .neurons).` (test file)
  bittensor.mock is not in bittensor 11.3.16, and 10.5.0 has no bittensor.mock.wallet_mock.
- `tests/helpers.py:27` `from bittensor.mock.wallet_mock import get_mock_coldkey as _get_mock_coldkey` → `11.3 has no mock chain or mock wallet. Test against a local node, bittensor.Subtensor("local"), or put a unittest.mock.MagicMock() with the answers you need in the client's place (not spec=bittensor.Subtensor: only an instance has the groups such as .neurons).` (test file)
- `tests/helpers.py:28` `from bittensor.mock.wallet_mock import get_mock_hotkey as _get_mock_hotkey` → `11.3 has no mock chain or mock wallet. Test against a local node, bittensor.Subtensor("local"), or put a unittest.mock.MagicMock() with the answers you need in the client's place (not spec=bittensor.Subtensor: only an instance has the groups such as .neurons).` (test file)
- `tests/helpers.py:29` `from bittensor.mock.wallet_mock import get_mock_keypair as _get_mock_keypair` → `11.3 has no mock chain or mock wallet. Test against a local node, bittensor.Subtensor("local"), or put a unittest.mock.MagicMock() with the answers you need in the client's place (not spec=bittensor.Subtensor: only an instance has the groups such as .neurons).` (test file)
- `tests/helpers.py:30` `from bittensor.mock.wallet_mock import get_mock_wallet as _get_mock_wallet` → `11.3 has no mock chain or mock wallet. Test against a local node, bittensor.Subtensor("local"), or put a unittest.mock.MagicMock() with the answers you need in the client's place (not spec=bittensor.Subtensor: only an instance has the groups such as .neurons).` (test file)
- `tests/helpers.py:36` `def __mock_wallet_factory__(*args, **kwargs) -> _MockWallet:` → `11.3 has no mock chain or mock wallet. Test against a local node, bittensor.Subtensor("local"), or put a unittest.mock.MagicMock() with the answers you need in the client's place (not spec=bittensor.Subtensor: only an instance has the groups such as .neurons).` (test file)
- `tests/helpers.py:39` `mock_wallet = _get_mock_wallet()` → `11.3 has no mock chain or mock wallet. Test against a local node, bittensor.Subtensor("local"), or put a unittest.mock.MagicMock() with the answers you need in the client's place (not spec=bittensor.Subtensor: only an instance has the groups such as .neurons).` (test file)
- `tests/helpers.py:76` `"axon_info": AxonInfo(` → `Each neuron of subtensor.subnets.metagraph(netuid) has the address it serves in .axon ("ip:port", or None), next to .hotkey and .coldkey; the chain's whole record is in the metagraph's .raw["axons"].` (test file)
  bittensor.AxonInfo is not in bittensor 11.3.16.
- `tests/helpers.py:86` `"prometheus_info": PrometheusInfo(` → `subtensor.query(bittensor.storage.SubtensorModule.Prometheus, [netuid, hotkey_ss58]) reads the record, and the intent bittensor.ServePrometheus publishes it.` (test file)
  bittensor.PrometheusInfo is not in bittensor 11.3.16.
- `tests/helpers.py:120` `mock_neuron = NeuronInfo._neuron_dict_to_namespace(mock_neuron_d)` (test file)
  bittensor.NeuronInfo moved to bittensor.Neuron in 11.3, which has no _neuron_dict_to_namespace, and 10.5.0's has none either.
- `tests/helpers.py:128` `hotkey=_get_mock_hotkey(uid),` → `11.3 has no mock chain or mock wallet. Test against a local node, bittensor.Subtensor("local"), or put a unittest.mock.MagicMock() with the answers you need in the client's place (not spec=bittensor.Subtensor: only an instance has the groups such as .neurons).` (test file)
  bittensor.mock is not in bittensor 11.3.16, and 10.5.0 has no bittensor.mock.wallet_mock.
- `tests/helpers.py:129` `coldkey=_get_mock_coldkey(uid),` → `11.3 has no mock chain or mock wallet. Test against a local node, bittensor.Subtensor("local"), or put a unittest.mock.MagicMock() with the answers you need in the client's place (not spec=bittensor.Subtensor: only an instance has the groups such as .neurons).` (test file)
- … and 3 more (see --json)

### B-SIGNATURE — call that 11.3 would reject (4)

Pass only the arguments the 11.3 signature accepts (listed in the finding).

- `docs/stream_tutorial/miner.py:35` `self.wallet = wallet or bt.wallet(config=self.config)` → `bittensor.wallet(name, hotkey, path)`
  In 11.3 bittensor.wallet(name, hotkey, path) does not accept config=.
- `docs/stream_tutorial/miner.py:39` `self.subtensor = subtensor or bt.subtensor(config=self.config)` → `bittensor.subtensor(network, *, policy, fallback_endpoints, archive_endpoints, retry_forever, substrate)`
  In 11.3 bittensor.subtensor(network, *, policy, fallback_endpoints, archive_endpoints, retry_forever, substrate) does not accept config=.
- `template/base/neuron.py:91` `self.wallet = bt.wallet(config=self.config)` → `bittensor.wallet(name, hotkey, path)`
  In 11.3 bittensor.wallet(name, hotkey, path) does not accept config=.
- `template/base/neuron.py:92` `self.subtensor = bt.subtensor(config=self.config)` → `bittensor.subtensor(network, *, policy, fallback_endpoints, archive_endpoints, retry_forever, substrate)`
  In 11.3 bittensor.subtensor(network, *, policy, fallback_endpoints, archive_endpoints, retry_forever, substrate) does not accept config=.

### C-NEURON — axon, dendrite or Synapse networking stack (18)

11.3 has no miner/validator networking stack: serve your own HTTP endpoint, publish it with the ServeAxon intent and authenticate requests with bittensor.http_auth (sign on the caller, verify on the server).

- `docs/stream_tutorial/client.py:40` `dendrite = bt.dendrite(wallet=wallet)`
  bittensor.dendrite is not in 11.3; the SDK says: "v11 has no miner/validator networking stack (axon/dendrite/synapse); publish your endpoint with the ServeAxon intent, keep your own HTTP layer, and authenticate requests with bittensor.http_auth".
- `docs/stream_tutorial/config.py:7` `bt.axon.check_config(config)`
  bittensor.axon is not in 11.3; the SDK says: "v11 has no miner/validator networking stack (axon/dendrite/synapse); publish your endpoint with the ServeAxon intent, keep your own HTTP layer, and authenticate requests with bittensor.http_auth".
- `docs/stream_tutorial/config.py:97` `bt.axon.add_args(parser)`
- `docs/stream_tutorial/miner.py:62` `self.axon = axon or bt.axon(`
- `docs/stream_tutorial/protocol.py:9` `class StreamPrompting(bt.StreamingSynapse):`
  bittensor.StreamingSynapse is not in 11.3; the SDK says: "v11 has no miner/validator networking stack (axon/dendrite/synapse); publish your endpoint with the ServeAxon intent, keep your own HTTP layer, and authenticate requests with bittensor.http_auth".
- `template/api/get_query_axons.py:43` `bt.Synapse(),  # TODO: potentially get the synapses available back?`
  bittensor.Synapse is not in 11.3; the SDK says: "v11 has no miner/validator networking stack (axon/dendrite/synapse); publish your endpoint with the ServeAxon intent, keep your own HTTP layer, and authenticate requests with bittensor.http_auth".
- `template/api/get_query_axons.py:118` `dendrite = bt.dendrite(wallet=wallet)`
  bittensor.dendrite is not in 11.3; the SDK says: "v11 has no miner/validator networking stack (axon/dendrite/synapse); publish your endpoint with the ServeAxon intent, keep your own HTTP layer, and authenticate requests with bittensor.http_auth".
- `template/base/miner.py:57` `self.axon = bt.axon(`
  bittensor.axon is not in 11.3; the SDK says: "v11 has no miner/validator networking stack (axon/dendrite/synapse); publish your endpoint with the ServeAxon intent, keep your own HTTP layer, and authenticate requests with bittensor.http_auth".
- `template/base/neuron.py:112` `async def forward(self, synapse: bt.Synapse) -> bt.Synapse:`
  bittensor.Synapse is not in 11.3; the SDK says: "v11 has no miner/validator networking stack (axon/dendrite/synapse); publish your endpoint with the ServeAxon intent, keep your own HTTP layer, and authenticate requests with bittensor.http_auth".
- `template/base/neuron.py:112` `async def forward(self, synapse: bt.Synapse) -> bt.Synapse:`
- `template/base/validator.py:62` `self.dendrite = bt.dendrite(wallet=self.wallet)`
  bittensor.dendrite is not in 11.3; the SDK says: "v11 has no miner/validator networking stack (axon/dendrite/synapse); publish your endpoint with the ServeAxon intent, keep your own HTTP layer, and authenticate requests with bittensor.http_auth".
- `template/base/validator.py:92` `self.axon = bt.axon(wallet=self.wallet, config=self.config)`
  bittensor.axon is not in 11.3; the SDK says: "v11 has no miner/validator networking stack (axon/dendrite/synapse); publish your endpoint with the ServeAxon intent, keep your own HTTP layer, and authenticate requests with bittensor.http_auth".
- `template/mock.py:54` `class MockDendrite(bt.dendrite):`
  bittensor.dendrite is not in 11.3; the SDK says: "v11 has no miner/validator networking stack (axon/dendrite/synapse); publish your endpoint with the ServeAxon intent, keep your own HTTP layer, and authenticate requests with bittensor.http_auth".
- `template/mock.py:64` `axons: List[bt.axon],`
  bittensor.axon is not in 11.3; the SDK says: "v11 has no miner/validator networking stack (axon/dendrite/synapse); publish your endpoint with the ServeAxon intent, keep your own HTTP layer, and authenticate requests with bittensor.http_auth".
- `template/mock.py:65` `synapse: bt.Synapse = bt.Synapse(),`
  bittensor.Synapse is not in 11.3; the SDK says: "v11 has no miner/validator networking stack (axon/dendrite/synapse); publish your endpoint with the ServeAxon intent, keep your own HTTP layer, and authenticate requests with bittensor.http_auth".
- `template/mock.py:65` `synapse: bt.Synapse = bt.Synapse(),`
- `template/protocol.py:43` `class Dummy(bt.Synapse):`
- `template/utils/config.py:258` `bt.axon.add_args(parser)`
  bittensor.axon is not in 11.3; the SDK says: "v11 has no miner/validator networking stack (axon/dendrite/synapse); publish your endpoint with the ServeAxon intent, keep your own HTTP layer, and authenticate requests with bittensor.http_auth".

### C-CONFIG — bittensor argparse configuration (7)

11.3 does not parse command-line arguments: use argparse (or your own settings) and pass values to bittensor.Subtensor and bittensor.Wallet directly.

- `docs/stream_tutorial/config.py:88` `bt.subtensor.add_args(parser)`
  bittensor.subtensor.add_args is bittensor's argparse integration, which 11.3 removed.
- `docs/stream_tutorial/config.py:94` `bt.wallet.add_args(parser)`
  bittensor.wallet.add_args is bittensor's argparse integration, which 11.3 removed.
- `docs/stream_tutorial/config.py:101` `config = bt.config(parser)`
  bittensor.config is a module in 11.3 and cannot build an argparse config; the SDK says of Config: "removed — the SDK no longer parses CLI args; pass arguments directly".
- `docs/stream_tutorial/miner.py:286` `return bt.config(parser)`
- `template/utils/config.py:255` `bt.wallet.add_args(parser)`
  bittensor.wallet.add_args is bittensor's argparse integration, which 11.3 removed.
- `template/utils/config.py:256` `bt.subtensor.add_args(parser)`
  bittensor.subtensor.add_args is bittensor's argparse integration, which 11.3 removed.
- `template/utils/config.py:260` `return bt.config(parser)`
  bittensor.config is a module in 11.3 and cannot build an argparse config; the SDK says of Config: "removed — the SDK no longer parses CLI args; pass arguments directly".

### C-MOCK — MockSubtensor (1)

11.3 has no mock chain: test against a local node instead.

- `template/mock.py:10` `class MockSubtensor(bt.MockSubtensor):`
  bittensor.MockSubtensor is not in 11.3; the SDK says: "removed — test against a local node instead".

## What next

- **Keep the code:** `python3 -m auditor migrate apply before --adapter` changes only import lines, paths that tests patch, and requirements. The files it adds carry bittensor 10's API over to 11.3.
- **Move to the API of 11:** `python3 -m auditor migrate apply before --scaffold` makes the automatic rewrites and generates the server and the client that sign and check requests; `python3 -m auditor migrate tasks before` lists what is left, for a person or an AI coding tool.

`apply` prints the diff and writes nothing. With `--write`, in a clean git work tree, it makes the change.
