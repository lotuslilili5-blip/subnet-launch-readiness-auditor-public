# Bittensor 11 migration scan: before

bittensor 10.5.0 → 11.3.16 · 40 findings in 4 files (4 Python files scanned) · 18% of A–C findings are automatic rewrites

> Mappings come from the bittensor 10.5.0 and 11.3.16 sources and were checked against the official migration guide (docs/migration.mdx in RaoFoundation/subtensor at commit a6f6ac7f, 2026-12-21); where the two disagree, findings follow the source. A finding that says "The migration guide maps it to" repeats the guide's target, which 11.3.16 has, without comparing its arguments or result with 10.x.

| Tier | Meaning | Findings | Files |
|---|---|---:|---:|
| A | automatic rewrite | 7 | 3 |
| B | task with an exact v11 target | 19 | 2 |
| C | structural: scaffold and tasks | 14 | 3 |
| U | uncertain: dynamic access | 0 | 0 |

## Dependencies

- `requirements.txt:1` `bittensor==10.5.0` — admits 10.5.0, excludes 11.3.16

### A-LOG-CALL — bittensor logging call with one message (3)

logger.<level>(message). Use a standard library logger (logger = logging.getLogger(__name__)) and pair the change with the logging-configuration task, so levels that bt.logging setters switched on still show.

- `neurons/miner.py:31` `bt.logging.info(f"Miner ready on netuid {config.netuid}")` → `logger.info(f"Miner ready on netuid {config.netuid}")`
  bittensor.logging is not in 11.3; the SDK says: "use the standard `logging` module; the SDK logs under the 'bittensor' logger namespace".
- `neurons/miner.py:35` `bt.logging.debug(f"Reversed {len(synapse.text)} characters for {synapse.dendrite.hotkey}")` → `logger.debug(f"Reversed {len(synapse.text)} characters for {synapse.dendrite.hotkey}")`
- `neurons/validator.py:61` `bt.logging.error(f"set_weights failed: {message}")` → `logger.error(f"set_weights failed: {message}")`

### A-LOG-LEVEL — bittensor logging level the standard library lacks (2)

trace() becomes logger.debug() and success() becomes logger.info(). Use a standard library logger (logger = logging.getLogger(__name__)) and pair the change with the logging-configuration task, so levels that bt.logging setters switched on still show.

- `neurons/miner.py:54` `bt.logging.success(f"Serving on port {self.axon.port}")` → `logger.info(f"Serving on port {self.axon.port}")`
  bittensor.logging is not in 11.3; the SDK says: "use the standard `logging` module; the SDK logs under the 'bittensor' logger namespace". The standard library has no success() level; it becomes info().
- `neurons/miner.py:59` `bt.logging.trace(f"Metagraph synced at block {block}")` → `logger.debug(f"Metagraph synced at block {block}")`
  bittensor.logging is not in 11.3; the SDK says: "use the standard `logging` module; the SDK logs under the 'bittensor' logger namespace". The standard library has no trace() level; it becomes debug().

### A-BLOCK — subtensor.get_current_block() on a blocking client (1)

Read the property instead: subtensor.block.

- `neurons/miner.py:56` `block = self.subtensor.get_current_block()` → `self.subtensor.block`
  Subtensor.get_current_block() is not in 11.3; the current block is the property Subtensor.block.

### A-DEP-PIN — dependency pin that excludes bittensor 11 (1)

Pin bittensor>=11.3.16,<11.4 once the code findings are migrated.

- `requirements.txt:1` `bittensor==10.5.0` → `bittensor>=11.3.16,<11.4`
  bittensor==10.5.0 excludes bittensor 11.3.16.

### B-LOG-ARGS — bittensor logging call with prefix, suffix or extra arguments (1)

bt.logging joined its 2nd and 3rd arguments as prefix - message - suffix; the standard library reads extra arguments as %-format values. Build the string yourself, e.g. logger.info(f"{prefix} - {message}").

- `neurons/validator.py:51` `bt.logging.info(f"Updated scores: {scores}", prefix="validator")`
  bittensor.logging is not in 11.3; the SDK says: "use the standard `logging` module; the SDK logs under the 'bittensor' logger namespace". This call does not pass exactly one message, or passes bt.logging-only arguments such as prefix or suffix.

### B-LOG-CONFIG — bittensor logging configuration (4)

Configure the standard library instead: logging.basicConfig(level=...) for your own code and logging.getLogger('bittensor').setLevel(...) for the SDK's logs.

- `neurons/miner.py:18` `bt.logging.add_args(parser)`
  bittensor.logging is not in 11.3; the SDK says: "use the standard `logging` module; the SDK logs under the 'bittensor' logger namespace".
- `neurons/miner.py:25` `bt.logging(config=config)`
- `neurons/validator.py:19` `bt.logging.add_args(parser)`
- `neurons/validator.py:33` `bt.logging(config=config)`

### B-ASYNC — AsyncSubtensor and its factories (1)

Use `async with bittensor.Subtensor(network) as client:` or `client = await bittensor.Subtensor(network)`.

- `neurons/validator.py:37` `async with bt.AsyncSubtensor(network=config.subtensor.network) as subtensor:`
  bittensor.AsyncSubtensor is not in 11.3; the SDK says: "use `async with bittensor.Subtensor(network) as client:` or `await bittensor.Subtensor(network)`".

### B-SUBTENSOR — Subtensor method or attribute that 11.3 does not have (4)

Use the 11.3 call named in the finding; reads moved to namespaces such as subtensor.subnets, subtensor.neurons and subtensor.staking.

- `neurons/miner.py:28` `self.metagraph = self.subtensor.metagraph(config.netuid)` → `self.subtensor.subnets.metagraph(config.netuid)`
  Subtensor.metagraph is not in bittensor 11.3. Returns an 11.3 Metagraph snapshot (hotkeys, coldkeys, neurons); `lite` and `mechid` are gone and S, I, uids, axons become per-neuron fields.
- `neurons/validator.py:38` `metagraph = await subtensor.metagraph(config.netuid)` → `use bittensor.Subtensor.subnets.metagraph`
- `neurons/validator.py:53` `success, message = await subtensor.set_weights(` → `use bittensor.SetWeights`
  Subtensor.set_weights is not in bittensor 11.3. Run the intent on this client: subtensor.execute(bittensor.SetWeights(netuid=netuid, uids=uids, weights=weights, mechid=mechid), wallet), or pass weights as a {uid: weight} mapping. wait_for_inclusion, wait_for_finalization and period move to execute(); it returns an ExtrinsicResult (check .success or call .raise_for_failure()) instead of (success, message). version_key now defaults to 0, not the SDK version: pass the subnet's key if it enforces one. bittensor.set_weights(...) is no drop-in: it connects to its own network argument (finney by default), not to this client.
- `neurons/validator.py:63` `metagraph = await subtensor.metagraph(config.netuid)` → `use bittensor.Subtensor.subnets.metagraph`
  Subtensor.metagraph is not in bittensor 11.3. Returns an 11.3 Metagraph snapshot (hotkeys, coldkeys, neurons); `lite` and `mechid` are gone and S, I, uids, axons become per-neuron fields.

### B-METAGRAPH — Metagraph constructor or attribute that 11.3 does not have (6)

Fetch metagraphs with subtensor.subnets.metagraph(netuid) and read per-neuron fields from metagraph.neurons.

- `neurons/miner.py:43` `if not self.metagraph.validator_permit[uid]:` → `[n.validator_permit for n in self.metagraph.neurons]`
  Metagraph.validator_permit is not in bittensor 11.3.
- `neurons/miner.py:49` `return float(self.metagraph.S[uid])` → `[n.total_stake for n in self.metagraph.neurons]`
  Metagraph.S is not in bittensor 11.3.
- `neurons/miner.py:58` `self.metagraph.sync(subtensor=self.subtensor)` → `self.metagraph = subtensor.subnets.metagraph(self.metagraph.netuid)`
  Metagraph.sync is not in bittensor 11.3.
- `neurons/validator.py:40` `serving = [uid for uid in metagraph.uids.tolist() if metagraph.axons[uid].is_serving]` → `[n.uid for n in metagraph.neurons]`
  Metagraph.uids is not in bittensor 11.3.
- `neurons/validator.py:40` `serving = [uid for uid in metagraph.uids.tolist() if metagraph.axons[uid].is_serving]` → `[n.axon for n in metagraph.neurons]`
  Metagraph.axons is not in bittensor 11.3.
- `neurons/validator.py:44` `axons=[metagraph.axons[uid] for uid in uids],` → `[n.axon for n in metagraph.neurons]`

### B-SIGNATURE — call that 11.3 would reject (3)

Pass only the arguments the 11.3 signature accepts (listed in the finding).

- `neurons/miner.py:26` `self.wallet = bt.Wallet(config=config)` → `bittensor.Wallet(name, hotkey, path)`
  In 11.3 bittensor.Wallet(name, hotkey, path) does not accept config=.
- `neurons/miner.py:27` `self.subtensor = bt.Subtensor(config=config)` → `bittensor.Subtensor(network, *, policy, fallback_endpoints, archive_endpoints, retry_forever, substrate)`
  In 11.3 bittensor.Subtensor(network, *, policy, fallback_endpoints, archive_endpoints, retry_forever, substrate) does not accept config=.
- `neurons/validator.py:34` `wallet = bt.Wallet(config=config)` → `bittensor.Wallet(name, hotkey, path)`
  In 11.3 bittensor.Wallet(name, hotkey, path) does not accept config=.

### C-NEURON — axon, dendrite or Synapse networking stack (4)

11.3 has no miner/validator networking stack: serve your own HTTP endpoint, publish it with the ServeAxon intent and authenticate requests with bittensor.http_auth (sign on the caller, verify on the server).

- `neurons/miner.py:17` `bt.Axon.add_args(parser)`
  bittensor.Axon is not in 11.3; the SDK says: "v11 has no miner/validator networking stack (axon/dendrite/synapse); publish your endpoint with the ServeAxon intent, keep your own HTTP layer, and authenticate requests with bittensor.http_auth".
- `neurons/miner.py:29` `self.axon = bt.Axon(wallet=self.wallet, config=config)`
- `neurons/validator.py:35` `dendrite = bt.Dendrite(wallet=wallet)`
  bittensor.Dendrite is not in 11.3; the SDK says: "v11 has no miner/validator networking stack (axon/dendrite/synapse); publish your endpoint with the ServeAxon intent, keep your own HTTP layer, and authenticate requests with bittensor.http_auth".
- `reverse_subnet/protocol.py:8` `class Reverse(bt.Synapse):`
  bittensor.Synapse is not in 11.3; the SDK says: "v11 has no miner/validator networking stack (axon/dendrite/synapse); publish your endpoint with the ServeAxon intent, keep your own HTTP layer, and authenticate requests with bittensor.http_auth".

### C-CONFIG — bittensor argparse configuration (10)

11.3 does not parse command-line arguments: use argparse (or your own settings) and pass values to bittensor.Subtensor and bittensor.Wallet directly.

- `neurons/miner.py:12` `def get_config() -> bt.Config:`
  bittensor.Config is not in 11.3; the SDK says: "removed — the SDK no longer parses CLI args; pass arguments directly".
- `neurons/miner.py:15` `bt.Wallet.add_args(parser)`
  bittensor.Wallet.add_args is bittensor's argparse integration, which 11.3 removed.
- `neurons/miner.py:16` `bt.Subtensor.add_args(parser)`
  bittensor.Subtensor.add_args is bittensor's argparse integration, which 11.3 removed.
- `neurons/miner.py:19` `return bt.Config(parser)`
  bittensor.Config is not in 11.3; the SDK says: "removed — the SDK no longer parses CLI args; pass arguments directly".
- `neurons/miner.py:23` `def __init__(self, config: bt.Config):`
- `neurons/validator.py:13` `def get_config() -> bt.Config:`
- `neurons/validator.py:17` `bt.Wallet.add_args(parser)`
  bittensor.Wallet.add_args is bittensor's argparse integration, which 11.3 removed.
- `neurons/validator.py:18` `bt.Subtensor.add_args(parser)`
  bittensor.Subtensor.add_args is bittensor's argparse integration, which 11.3 removed.
- `neurons/validator.py:20` `return bt.Config(parser)`
  bittensor.Config is not in 11.3; the SDK says: "removed — the SDK no longer parses CLI args; pass arguments directly".
- `neurons/validator.py:32` `async def run(config: bt.Config) -> None:`

## What next

- **Keep the code:** `python3 -m auditor migrate apply before --adapter` changes only import lines, paths that tests patch, and requirements. The files it adds carry bittensor 10's API over to 11.3.
- **Move to the API of 11:** `python3 -m auditor migrate apply before --scaffold` makes the automatic rewrites and generates the server and the client that sign and check requests; `python3 -m auditor migrate tasks before` lists what is left, for a person or an AI coding tool.

`apply` prints the diff and writes nothing. With `--write`, in a clean git work tree, it makes the change.
