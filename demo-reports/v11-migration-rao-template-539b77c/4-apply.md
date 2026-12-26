# Bittensor 11 migration: automatic rewrite

`work` · bittensor 10.5.0 -> 11.3.16 · written

| Findings before | Rewritten | Not rewritten | Left for tasks | Files changed |
|---:|---:|---:|---:|---:|
| 263 | 115 | 5 | 143 | 12 |

## Rewritten

### `docs/stream_tutorial/miner.py` (31)

- L27 `bt.logging.info(self.config)` -> `logger.info(self.config)`
- L36 `bt.logging.info(f"Wallet {self.wallet}")` -> `logger.info(f"Wallet {self.wallet}")`
- L40 `bt.logging.info(f"Subtensor: {self.subtensor}")` -> `logger.info(f"Subtensor: {self.subtensor}")`
- L41 `bt.logging.info( f"Running miner for subnet: {self.config.netuid} on network: {self.subtensor.chain_endpoint} with config:" )` -> `logger.info( f"Running miner for subnet: {self.config.netuid} on network: {self.subtensor.chain_endpoint} with config:" )`
- L47 `bt.logging.info(f"Metagraph: {self.metagraph}")` -> `logger.info(f"Metagraph: {self.metagraph}")`
- L50 `bt.logging.error( f"\nYour validator: {self.wallet} if not registered to chain connection: {self.subtensor} \nRun btcli register and try again. " )` -> `logger.error( f"\nYour validator: {self.wallet} if not registered to chain connection: {self.subtensor} \nRun btcli register and try again. " )`
- L59 `bt.logging.info(f"Running miner on uid: {self.my_subnet_uid}")` -> `logger.info(f"Running miner on uid: {self.my_subnet_uid}")`
- L66 `bt.logging.info(f"Attaching forward function to axon.")` -> `logger.info(f"Attaching forward function to axon.")`
- L71 `bt.logging.info(f"Axon created: {self.axon}")` -> `logger.info(f"Axon created: {self.axon}")`
- L150 `` bt.logging.error( f"Wallet: {self.wallet} is not registered on netuid {self.config.netuid}" f"Please register the hotkey using `btcli subnets register` before trying again" ) `` -> `` logger.error( f"Wallet: {self.wallet} is not registered on netuid {self.config.netuid}" f"Please register the hotkey using `btcli subnets register` before trying again" ) ``
- L158 `bt.logging.info( f"Serving axon {StreamPrompting} on network: {self.config.subtensor.chain_endpoint} with netuid: {self.config.netuid}" )` -> `logger.info( f"Serving axon {StreamPrompting} on network: {self.config.subtensor.chain_endpoint} with netuid: {self.config.netuid}" )`
- L164 `bt.logging.info( f"Starting axon server on port: {self.config.axon.port}" )` -> `logger.info( f"Starting axon server on port: {self.config.axon.port}" )`
- L171 `bt.logging.info(f"Miner starting at block: {self.last_epoch_block}")` -> `logger.info(f"Miner starting at block: {self.last_epoch_block}")`
- L174 `bt.logging.info(f"Starting main loop")` -> `logger.info(f"Starting main loop")`
- L212 `bt.logging.info(log)` -> `logger.info(log)`
- L219 `bt.logging.success("Miner killed by keyboard interrupt.")` -> `logger.info("Miner killed by keyboard interrupt.")` (level changed: success -> info)
- L224 `bt.logging.error(traceback.format_exc())` -> `logger.error(traceback.format_exc())`
- L232 `bt.logging.debug("Starting miner in background thread.")` -> `logger.debug("Starting miner in background thread.")`
- L237 `bt.logging.debug("Started")` -> `logger.debug("Started")`
- L244 `bt.logging.debug("Stopping miner in background thread.")` -> `logger.debug("Stopping miner in background thread.")`
- ... and 11 more (see --json)
- added: `import logging`, `logger = logging.getLogger(__name__)`

### `docs/stream_tutorial/protocol.py` (4)

- L88 `bt.logging.debug( "Processing streaming response (StreamingSynapse base class)." )` -> `logger.debug( "Processing streaming response (StreamingSynapse base class)." )`
- L92 `bt.logging.debug(f"Processing chunk: {chunk}")` -> `logger.debug(f"Processing chunk: {chunk}")`
- L95 `bt.logging.debug(f"--processing token: {token}")` -> `logger.debug(f"--processing token: {token}")`
- L98 `bt.logging.debug(f"yielding tokens {tokens}")` -> `logger.debug(f"yielding tokens {tokens}")`
- added: `import logging`, `logger = logging.getLogger(__name__)`

### `neurons/miner.py` (7)

- L99 `bt.logging.warning( "Received a request without a dendrite or hotkey." )` -> `logger.warning( "Received a request without a dendrite or hotkey." )`
- L111 `bt.logging.trace( f"Blacklisting un-registered hotkey {synapse.dendrite.hotkey}" )` -> `logger.debug( f"Blacklisting un-registered hotkey {synapse.dendrite.hotkey}" )` (level changed: trace -> debug)
- L119 `bt.logging.warning( f"Blacklisting a request from non-validator hotkey {synapse.dendrite.hotkey}" )` -> `logger.warning( f"Blacklisting a request from non-validator hotkey {synapse.dendrite.hotkey}" )`
- L124 `bt.logging.trace( f"Not Blacklisting recognized hotkey {synapse.dendrite.hotkey}" )` -> `logger.debug( f"Not Blacklisting recognized hotkey {synapse.dendrite.hotkey}" )` (level changed: trace -> debug)
- L150 `bt.logging.warning( "Received a request without a dendrite or hotkey." )` -> `logger.warning( "Received a request without a dendrite or hotkey." )`
- L162 `bt.logging.trace( f"Prioritizing {synapse.dendrite.hotkey} with value: {priority}" )` -> `logger.debug( f"Prioritizing {synapse.dendrite.hotkey} with value: {priority}" )` (level changed: trace -> debug)
- L172 `bt.logging.info(f"Miner running... {time.time()}")` -> `logger.info(f"Miner running... {time.time()}")`
- added: `import logging`, `logger = logging.getLogger(__name__)`

### `neurons/validator.py` (2)

- L45 `bt.logging.info("load_state()")` -> `logger.info("load_state()")`
- L67 `bt.logging.info(f"Validator running... {time.time()}")` -> `logger.info(f"Validator running... {time.time()}")`
- added: `import logging`, `logger = logging.getLogger(__name__)`

### `template/api/get_query_axons.py` (5)

- L58 `bt.logging.error(f"Dendrite ping failed: {e}")` -> `logger.error(f"Dendrite ping failed: {e}")`
- L61 `bt.logging.debug(f"ping() successful uids: {successful_uids}")` -> `logger.debug(f"ping() successful uids: {successful_uids}")`
- L62 `bt.logging.debug(f"ping() failed uids : {failed_uids}")` -> `logger.debug(f"ping() failed uids : {failed_uids}")`
- L79 `bt.logging.debug( f"Fetching available API nodes for subnet {metagraph.netuid}" )` -> `logger.debug( f"Fetching available API nodes for subnet {metagraph.netuid}" )`
- L94 `bt.logging.debug( f"Available API node UIDs for subnet {metagraph.netuid}: {query_uids}" )` -> `logger.debug( f"Available API node UIDs for subnet {metagraph.netuid}: {query_uids}" )`
- added: `import logging`, `logger = logging.getLogger(__name__)`

### `template/base/miner.py` (13)

- L49 `bt.logging.warning( "You are allowing non-validators to send requests to your miner. This is a security risk." )` -> `logger.warning( "You are allowing non-validators to send requests to your miner. This is a security risk." )`
- L53 `bt.logging.warning( "You are allowing non-registered entities to send requests to your miner. This is a security risk." )` -> `logger.warning( "You are allowing non-registered entities to send requests to your miner. This is a security risk." )`
- L63 `bt.logging.info(f"Attaching forward function to miner axon.")` -> `logger.info(f"Attaching forward function to miner axon.")`
- L69 `bt.logging.info(f"Axon created: {self.axon}")` -> `logger.info(f"Axon created: {self.axon}")`
- L105 `bt.logging.info( f"Serving miner axon {self.axon} on network: {self.config.subtensor.chain_endpoint} with netuid: {self.config.netuid}" )` -> `logger.info( f"Serving miner axon {self.axon} on network: {self.config.subtensor.chain_endpoint} with netuid: {self.config.netuid}" )`
- L113 `bt.logging.info(f"Miner starting at block: {self.block}")` -> `logger.info(f"Miner starting at block: {self.block}")`
- L136 `bt.logging.success("Miner killed by keyboard interrupt.")` -> `logger.info("Miner killed by keyboard interrupt.")` (level changed: success -> info)
- L141 `bt.logging.error(traceback.format_exc())` -> `logger.error(traceback.format_exc())`
- L149 `bt.logging.debug("Starting miner in background thread.")` -> `logger.debug("Starting miner in background thread.")`
- L154 `bt.logging.debug("Started")` -> `logger.debug("Started")`
- L161 `bt.logging.debug("Stopping miner in background thread.")` -> `logger.debug("Stopping miner in background thread.")`
- L166 `bt.logging.debug("Stopped")` -> `logger.debug("Stopped")`
- L193 `bt.logging.info("resync_metagraph()")` -> `logger.info("resync_metagraph()")`
- added: `import logging`, `logger = logging.getLogger(__name__)`

### `template/base/neuron.py` (9)

- L75 `bt.logging.info(self.config)` -> `logger.info(self.config)`
- L79 `bt.logging.info("Setting up bittensor objects.")` -> `logger.info("Setting up bittensor objects.")`
- L95 `bt.logging.info(f"Wallet: {self.wallet}")` -> `logger.info(f"Wallet: {self.wallet}")`
- L96 `bt.logging.info(f"Subtensor: {self.subtensor}")` -> `logger.info(f"Subtensor: {self.subtensor}")`
- L97 `bt.logging.info(f"Metagraph: {self.metagraph}")` -> `logger.info(f"Metagraph: {self.metagraph}")`
- L106 `bt.logging.info( f"Running neuron on subnet: {self.config.netuid} with uid {self.uid} using network: {self.subtensor.chain_endpoint}" )` -> `logger.info( f"Running neuron on subnet: {self.config.netuid} with uid {self.uid} using network: {self.subtensor.chain_endpoint}" )`
- L141 `` bt.logging.error( f"Wallet: {self.wallet} is not registered on netuid {self.config.netuid}." f" Please register the hotkey using `btcli subnets register` before trying again" ) `` -> `` logger.error( f"Wallet: {self.wallet} is not registered on netuid {self.config.netuid}." f" Please register the hotkey using `btcli subnets register` before trying again" ) ``
- L172 `bt.logging.trace( "save_state() not implemented for this neuron. You can implement this function to save model checkpoints or other useful data." )` -> `logger.debug( "save_state() not implemented for this neuron. You can implement this function to save model checkpoints or other useful data." )` (level changed: trace -> debug)
- L177 `bt.logging.trace( "load_state() not implemented for this neuron. You can implement this function to load model checkpoints or other useful data." )` -> `logger.debug( "load_state() not implemented for this neuron. You can implement this function to load model checkpoints or other useful data." )` (level changed: trace -> debug)
- added: `import logging`, `logger = logging.getLogger(__name__)`

### `template/base/utils/weight_utils.py` (10)

- L83 `bittensor.logging.debug(f"weights: {weights}")` -> `logger.debug(f"weights: {weights}")`
- L84 `bittensor.logging.debug(f"non_zero_weights: {non_zero_weights}")` -> `logger.debug(f"non_zero_weights: {non_zero_weights}")`
- L85 `bittensor.logging.debug(f"uids: {uids}")` -> `logger.debug(f"uids: {uids}")`
- L86 `bittensor.logging.debug(f"non_zero_weight_uids: {non_zero_weight_uids}")` -> `logger.debug(f"non_zero_weight_uids: {non_zero_weight_uids}")`
- L105 `bittensor.logging.debug("nothing to set on chain")` -> `logger.debug("nothing to set on chain")`
- L112 `bittensor.logging.debug( f"setting on chain max: {max_weight} and weights: {weights}" )` -> `logger.debug( f"setting on chain max: {max_weight} and weights: {weights}" )`
- L127 `bittensor.logging.debug(f"final params: {weight_uids} : {weight_vals}")` -> `logger.debug(f"final params: {weight_uids} : {weight_vals}")`
- L152 `bittensor.logging.debug("process_weights_for_netuid()")` -> `logger.debug("process_weights_for_netuid()")`
- L181 `bittensor.logging.warning("No non-zero weights returning all ones.")` -> `logger.warning("No non-zero weights returning all ones.")`
- L187 `bittensor.logging.warning( "No non-zero weights less then min allowed weight, returning all ones." )` -> `logger.warning( "No non-zero weights less then min allowed weight, returning all ones." )`
- added: `import logging`, `logger = logging.getLogger(__name__)`

### `template/base/validator.py` (29)

- L63 `bt.logging.info(f"Dendrite: {self.dendrite}")` -> `logger.info(f"Dendrite: {self.dendrite}")`
- L66 `bt.logging.info("Building validation weights.")` -> `logger.info("Building validation weights.")`
- L76 `bt.logging.warning("axon off, not serving ip to chain.")` -> `logger.warning("axon off, not serving ip to chain.")`
- L90 `bt.logging.info("serving ip to chain...")` -> `logger.info("serving ip to chain...")`
- L99 `bt.logging.info( f"Running validator {self.axon} on network: {self.config.subtensor.chain_endpoint} with netuid: {self.config.netuid}" )` -> `logger.info( f"Running validator {self.axon} on network: {self.config.subtensor.chain_endpoint} with netuid: {self.config.netuid}" )`
- L103 `bt.logging.error(f"Failed to serve Axon with exception: {e}")` -> `logger.error(f"Failed to serve Axon with exception: {e}")`
- L107 `bt.logging.error( f"Failed to create Axon initialize with exception: {e}" )` -> `logger.error( f"Failed to create Axon initialize with exception: {e}" )`
- L142 `bt.logging.info(f"Validator starting at block: {self.block}")` -> `logger.info(f"Validator starting at block: {self.block}")`
- L147 `bt.logging.info(f"step({self.step}) block({self.block})")` -> `logger.info(f"step({self.step}) block({self.block})")`
- L164 `bt.logging.success("Validator killed by keyboard interrupt.")` -> `logger.info("Validator killed by keyboard interrupt.")` (level changed: success -> info)
- L169 `bt.logging.error(f"Error during validation: {str(err)}")` -> `logger.error(f"Error during validation: {str(err)}")`
- L170 `bt.logging.debug( str(print_exception(type(err), err, err.__traceback__)) )` -> `logger.debug( str(print_exception(type(err), err, err.__traceback__)) )`
- L180 `bt.logging.debug("Starting validator in background thread.")` -> `logger.debug("Starting validator in background thread.")`
- L185 `bt.logging.debug("Started")` -> `logger.debug("Started")`
- L192 `bt.logging.debug("Stopping validator in background thread.")` -> `logger.debug("Stopping validator in background thread.")`
- L196 `bt.logging.debug("Stopped")` -> `logger.debug("Stopped")`
- L216 `bt.logging.debug("Stopping validator in background thread.")` -> `logger.debug("Stopping validator in background thread.")`
- L220 `bt.logging.debug("Stopped")` -> `logger.debug("Stopped")`
- L229 `bt.logging.warning( f"Scores contain NaN values. This may be due to a lack of responses from miners, or a bug in your reward functions." )` -> `logger.warning( f"Scores contain NaN values. This may be due to a lack of responses from miners, or a bug in your reward functions." )`
- L282 `bt.logging.info("set_weights on chain successfully!")` -> `logger.info("set_weights on chain successfully!")`
- ... and 9 more (see --json)
- added: `import logging`, `logger = logging.getLogger(__name__)`

### `template/mock.py` (2)

- L50 `bt.logging.info(f"Metagraph: {self}")` -> `logger.info(f"Metagraph: {self}")`
- L51 `bt.logging.info(f"Axons: {self.axons}")` -> `logger.info(f"Axons: {self.axons}")`
- added: `import logging`, `logger = logging.getLogger(__name__)`

### `template/validator/forward.py` (2)

- L54 `bt.logging.info(f"Received responses: {responses}")` -> `logger.info(f"Received responses: {responses}")`
- L60 `bt.logging.info(f"Scored responses: {rewards}")` -> `logger.info(f"Scored responses: {rewards}")`
- added: `import logging`, `logger = logging.getLogger(__name__)`

### `template/validator/reward.py` (1)

- L32 `bt.logging.info( f"In rewards, query val: {query}, response val: {response}, rewards val: {1.0 if response == query * 2 else 0}" )` -> `logger.info( f"In rewards, query val: {query}, response val: {response}, rewards val: {1.0 if response == query * 2 else 0}" )`
- added: `import logging`, `logger = logging.getLogger(__name__)`

## Not rewritten

### the object is known only by its name; check that it is a blocking Subtensor, then read .block (5)

- `docs/stream_tutorial/miner.py:170` A-BLOCK `self.last_epoch_block = self.subtensor.get_current_block()`
- `docs/stream_tutorial/miner.py:181` A-BLOCK `current_block = self.subtensor.get_current_block()`
- `docs/stream_tutorial/miner.py:188` A-BLOCK `current_block = self.subtensor.get_current_block()`
- `docs/stream_tutorial/miner.py:195` A-BLOCK `self.last_epoch_block = self.subtensor.get_current_block()`
- `template/utils/misc.py:112` A-BLOCK `return self.subtensor.get_current_block()`

## Follow-up

- **B-LOG-SETUP** `neurons/miner.py`: No standard library logging setup was found in neurons/miner.py, neurons/validator.py or the local modules they import; the rewritten log calls show nothing below WARNING until the program configures logging.
  Configure logging where the miner and validator start, e.g. logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"). The rewritten calls log through the standard library, which shows nothing below WARNING until it is configured; bittensor 10 showed INFO and DEBUG once switched on.

## Left for tasks

143 findings in tiers B, C and U need hand work: `python3 -m auditor migrate scan work` lists them with their targets.

## Scaffold

bittensor 11.3 replacements for the Synapse protocol: request and response models, a FastAPI router whose routes verify each request's signature before anything else, and an httpx client that signs exactly what it sends. Each file offered here compiled, scanned clean against 11.3 and passed the integrity check that `migrate verify` repeats; none of it was run.

New files (written):

- `template/protocol_v11.py` (models from `template/protocol.py`)
- `template/protocol_v11_server.py` (server from `template/protocol.py`)
- `template/protocol_v11_client.py` (client from `template/protocol.py`)

### Scaffold tasks (6)

#### streaming (1)

- `docs/stream_tutorial/protocol.py:9` StreamPrompting is a StreamingSynapse and was not scaffolded. bittensor 11.3 has no streaming axon: serve it from your own HTTP route (for example a FastAPI StreamingResponse) that reads the raw body and calls bittensor.http_auth.verify on it before anything else, like the generated routes do.

#### forward (1)

- `neurons/miner.py:45` Port forward into Handlers.dummy (template/protocol_v11_server.py): it receives a DummyRequest and the verified caller, and returns a DummyResponse.

#### blacklist (1)

- `neurons/miner.py:65` Port blacklist into check_caller (template/protocol_v11_server.py). check_caller already refuses unregistered hotkeys and, unless require_validator_permit=False, hotkeys without a validator permit; add any other rule it had (a minimum stake, an allow list).

#### priority (1)

- `neurons/miner.py:129` priority has no replacement: bittensor 11.3 has no request priority queue. If it ranked callers by stake, limit concurrent requests in your server instead.

#### deserialize (1)

- `template/protocol.py:60` Dummy.deserialize was not copied: query_dummy() returns DummyResponse objects; port deserialize() as a function over them.

#### call-site (1)

- `template/validator/forward.py:43` Replace this dendrite call with `await query_dummy(wallet, neurons, DummyRequest(...), timeout=12.0)` from template/protocol_v11_client.py; it returns one DummyResponse or None per neuron. The call passed deserialize=True: apply your port of Dummy.deserialize to each response.

## Diff

Lines that look like keys or seed phrases are shown as <redacted>; --diff FILE writes the exact patch.

```diff
--- a/docs/stream_tutorial/miner.py
+++ b/docs/stream_tutorial/miner.py
@@ -14,6 +14,9 @@
 
 from protocol import StreamPrompting
 from config import get_config, check_config
+import logging
+
+logger = logging.getLogger(__name__)
 
 
 class StreamMiner(ABC):
@@ -24,7 +27,7 @@
         self.config.merge(base_config)
 
         check_config(StreamMiner, self.config)
-        bt.logging.info(self.config)  # TODO: duplicate print?
+        logger.info(self.config)  # TODO: duplicate print?
 
         self.prompt_cache: Dict[str, Tuple[str, int]] = {}
 
@@ -33,21 +36,21 @@
 
         # Wallet holds cryptographic information, ensuring secure transactions and communication.
         self.wallet = wallet or bt.wallet(config=self.config)
-        bt.logging.info(f"Wallet {self.wallet}")
+        logger.info(f"Wallet {self.wallet}")
 
         # subtensor manages the blockchain connection, facilitating interaction with the Bittensor blockchain.
         self.subtensor = subtensor or bt.subtensor(config=self.config)
-        bt.logging.info(f"Subtensor: {self.subtensor}")
-        bt.logging.info(
+        logger.info(f"Subtensor: {self.subtensor}")
+        logger.info(
             f"Running miner for subnet: {self.config.netuid} on network: {self.subtensor.chain_endpoint} with config:"
         )
 
         # metagraph provides the network's current state, holding state about other participants in a subnet.
         self.metagraph = self.subtensor.metagraph(self.config.netuid)
-        bt.logging.info(f"Metagraph: {self.metagraph}")
+        logger.info(f"Metagraph: {self.metagraph}")
 
         if self.wallet.hotkey.ss58_address not in self.metagraph.hotkeys:
-            bt.logging.error(
+            logger.error(
                 f"\nYour validator: {self.wallet} if not registered to chain connection: {self.subtensor} \nRun btcli register and try again. "
             )
             exit()
@@ -56,19 +59,19 @@
             self.my_subnet_uid = self.metagraph.hotkeys.index(
                 self.wallet.hotkey.ss58_address
             )
-            bt.logging.info(f"Running miner on uid: {self.my_subnet_uid}")
+            logger.info(f"Running miner on uid: {self.my_subnet_uid}")
 
         # The axon handles request processing, allowing validators to send this process requests.
         self.axon = axon or bt.axon(
             wallet=self.wallet, port=self.config.axon.port
         )
         # Attach determiners which functions are called when servicing a request.
-        bt.logging.info(f"Attaching forward function to axon.")
+        logger.info(f"Attaching forward function to axon.")
         print(f"Attaching forward function to axon. {self._prompt}")
         self.axon.attach(
             forward_fn=self._prompt,
         )
-        bt.logging.info(f"Axon created: {self.axon}")
+        logger.info(f"Axon created: {self.axon}")
 
         # Instantiate runners
         self.should_exit: bool = False
@@ -147,7 +150,7 @@
             netuid=self.config.netuid,
             hotkey_ss58=self.wallet.hotkey.ss58_address,
         ):
-            bt.logging.error(
+            logger.error(
                 f"Wallet: {self.wallet} is not registered on netuid {self.config.netuid}"
                 f"Please register the hotkey using `btcli subnets register` before trying again"
             )
@@ -155,23 +158,23 @@
 
         # Serve passes the axon information to the network + netuid we are hosting on.
         # This will auto-update if the axon port of external ip have changed.
-        bt.logging.info(
+        logger.info(
             f"Serving axon {StreamPrompting} on network: {self.config.subtensor.chain_endpoint} with netuid: {self.config.netuid}"
         )
         self.axon.serve(netuid=self.config.netuid, subtensor=self.subtensor)
 
         # Start  starts the miner's axon, making it active on the network.
-        bt.logging.info(
+        logger.info(
             f"Starting axon server on port: {self.config.axon.port}"
         )
         self.axon.start()
 
         # --- Run until should_exit = True.
         self.last_epoch_block = self.subtensor.get_current_block()
-        bt.logging.info(f"Miner starting at block: {self.last_epoch_block}")
+        logger.info(f"Miner starting at block: {self.last_epoch_block}")
 
         # This loop maintains the miner's operations until intentionally stopped.
-        bt.logging.info(f"Starting main loop")
+        logger.info(f"Starting main loop")
         step = 0
         try:
             while not self.should_exit:
@@ -209,19 +212,19 @@
                     f"Incentive:{metagraph.I[self.my_subnet_uid]} | "
                     f"Emission:{metagraph.E[self.my_subnet_uid]}"
                 )
-                bt.logging.info(log)
+                logger.info(log)
 
                 step += 1
 
         # If someone intentionally stops the miner, it'll safely terminate operations.
         except KeyboardInterrupt:
             self.axon.stop()
-            bt.logging.success("Miner killed by keyboard interrupt.")
+            logger.info("Miner killed by keyboard interrupt.")
             exit()
 
         # In case of unforeseen errors, the miner will log the error and continue operations.
         except Exception as e:
-            bt.logging.error(traceback.format_exc())
+            logger.error(traceback.format_exc())
 
     def run_in_background_thread(self):
         """
@@ -229,23 +232,23 @@
         This is useful for non-blocking operations.
         """
         if not self.is_running:
-            bt.logging.debug("Starting miner in background thread.")
+            logger.debug("Starting miner in background thread.")
             self.should_exit = False
             self.thread = threading.Thread(target=self.run, daemon=True)
             self.thread.start()
             self.is_running = True
-            bt.logging.debug("Started")
+            logger.debug("Started")
 
     def stop_run_thread(self):
         """
         Stops the miner's operations that are running in the background thread.
         """
         if self.is_running:
-            bt.logging.debug("Stopping miner in background thread.")
+            logger.debug("Stopping miner in background thread.")
             self.should_exit = True
             self.thread.join(5)
             self.is_running = False
-            bt.logging.debug("Stopped")
+            logger.debug("Stopped")
 
     def __enter__(self):
         """
@@ -319,7 +322,7 @@
             miner. Developers can swap out the tokenizer, model, or adjust how streaming responses
             are generated to suit their specific applications.
         """
-        bt.logging.trace("HI. PROMPT()")
+        logger.debug("HI. PROMPT()")
         tokenizer = GPT2Tokenizer.from_pretrained("gpt2")
 
         # Simulated function to decode token IDs into strings. In a real-world scenario,
@@ -345,23 +348,23 @@
                 response, or the model being used. Developers can also introduce more sophisticated
                 processing steps or modify how tokens are sent back to the client.
             """
-            bt.logging.trace("HI. _PROMPT()")
+            logger.debug("HI. _PROMPT()")
             input_ids = tokenizer(
                 text, return_tensors="pt"
             ).input_ids.squeeze()
             buffer = []
-            bt.logging.debug(f"Input text: {text}")
-            bt.logging.debug(f"Input ids: {input_ids}")
+            logger.debug(f"Input text: {text}")
+            logger.debug(f"Input ids: {input_ids}")
 
             N = 3  # Number of tokens to send back to the client at a time
             for token in model(input_ids):
-                bt.logging.trace(f"appending token: {token}")
+                logger.debug(f"appending token: {token}")
                 buffer.append(token)
                 # If buffer has N tokens, send them back to the client.
                 if len(buffer) == N:
                     time.sleep(0.1)
                     joined_buffer = "".join(buffer)
-                    bt.logging.debug(f"sedning tokens: {joined_buffer}")
+                    logger.debug(f"sedning tokens: {joined_buffer}")
                     await send(
                         {
                             "type": "http.response.body",
@@ -369,7 +372,7 @@
                             "more_body": True,
                         }
                     )
-                    bt.logging.debug(f"Streamed tokens: {joined_buffer}")
+                    logger.debug(f"Streamed tokens: {joined_buffer}")
                     buffer = []  # Clear the buffer for next batch of tokens
 
             # Send any remaining tokens in the buffer
@@ -382,12 +385,12 @@
                         "more_body": False,  # No more tokens to send
                     }
                 )
-                bt.logging.trace(f"Streamed tokens: {joined_buffer}")
+                logger.debug(f"Streamed tokens: {joined_buffer}")
 
         message = synapse.messages[0]
-        bt.logging.trace(f"message in _prompt: {message}")
+        logger.debug(f"message in _prompt: {message}")
         token_streamer = partial(_prompt, message)
-        bt.logging.trace(f"token streamer: {token_streamer}")
+        logger.debug(f"token streamer: {token_streamer}")
         return synapse.create_streaming_response(token_streamer)
 
 
--- a/docs/stream_tutorial/protocol.py
+++ b/docs/stream_tutorial/protocol.py
@@ -4,6 +4,9 @@
 from abc import ABC, abstractmethod
 from typing import List, Union, Callable, Awaitable
 from starlette.responses import StreamingResponse
+import logging
+
+logger = logging.getLogger(__name__)
 
 
 class StreamPrompting(bt.StreamingSynapse):
@@ -85,17 +88,17 @@
         """
         if self.completion is None:
             self.completion = ""
-        bt.logging.debug(
+        logger.debug(
             "Processing streaming response (StreamingSynapse base class)."
         )
         async for chunk in response.content.iter_any():
-            bt.logging.debug(f"Processing chunk: {chunk}")
+            logger.debug(f"Processing chunk: {chunk}")
             tokens = chunk.decode("utf-8").split("\n")
             for token in tokens:
-                bt.logging.debug(f"--processing token: {token}")
+                logger.debug(f"--processing token: {token}")
                 if token:
                     self.completion += token
-            bt.logging.debug(f"yielding tokens {tokens}")
+            logger.debug(f"yielding tokens {tokens}")
             yield tokens
 
     def deserialize(self) -> str:
--- a/neurons/miner.py
+++ b/neurons/miner.py
@@ -26,6 +26,9 @@
 
 # import base miner class which takes care of most of the boilerplate
 from template.base.miner import BaseMinerNeuron
+import logging
+
+logger = logging.getLogger(__name__)
 
 
 class Miner(BaseMinerNeuron):
@@ -96,7 +99,7 @@
         """
 
         if synapse.dendrite is None or synapse.dendrite.hotkey is None:
-            bt.logging.warning(
+            logger.warning(
                 "Received a request without a dendrite or hotkey."
             )
             return True, "Missing dendrite or hotkey"
@@ -108,7 +111,7 @@
             and synapse.dendrite.hotkey not in self.metagraph.hotkeys
         ):
             # Ignore requests from un-registered entities.
-            bt.logging.trace(
+            logger.debug(
                 f"Blacklisting un-registered hotkey {synapse.dendrite.hotkey}"
             )
             return True, "Unrecognized hotkey"
@@ -116,12 +119,12 @@
         if self.config.blacklist.force_validator_permit:
             # If the config is set to force validator permit, then we should only allow requests from validators.
             if not self.metagraph.validator_permit[uid]:
-                bt.logging.warning(
+                logger.warning(
                     f"Blacklisting a request from non-validator hotkey {synapse.dendrite.hotkey}"
                 )
                 return True, "Non-validator hotkey"
 
-        bt.logging.trace(
+        logger.debug(
             f"Not Blacklisting recognized hotkey {synapse.dendrite.hotkey}"
         )
         return False, "Hotkey recognized!"
@@ -147,7 +150,7 @@
         - A higher stake results in a higher priority value.
         """
         if synapse.dendrite is None or synapse.dendrite.hotkey is None:
-            bt.logging.warning(
+            logger.warning(
                 "Received a request without a dendrite or hotkey."
             )
             return 0.0
@@ -159,7 +162,7 @@
         priority = float(
             self.metagraph.S[caller_uid]
         )  # Return the stake as the priority.
-        bt.logging.trace(
+        logger.debug(
             f"Prioritizing {synapse.dendrite.hotkey} with value: {priority}"
         )
         return priority
@@ -169,5 +172,5 @@
 if __name__ == "__main__":
     with Miner() as miner:
         while True:
-            bt.logging.info(f"Miner running... {time.time()}")
+            logger.info(f"Miner running... {time.time()}")
             time.sleep(5)
--- a/neurons/validator.py
+++ b/neurons/validator.py
@@ -28,6 +28,9 @@
 
 # Bittensor Validator Template:
 from template.validator import forward
+import logging
+
+logger = logging.getLogger(__name__)
 
 
 class Validator(BaseValidatorNeuron):
@@ -42,7 +45,7 @@
     def __init__(self, config=None):
         super(Validator, self).__init__(config=config)
 
-        bt.logging.info("load_state()")
+        logger.info("load_state()")
         self.load_state()
 
         # TODO(developer): Anything specific to your use case you can do here
@@ -64,5 +67,5 @@
 if __name__ == "__main__":
     with Validator() as validator:
         while True:
-            bt.logging.info(f"Validator running... {time.time()}")
+            logger.info(f"Validator running... {time.time()}")
             time.sleep(5)
--- a/template/api/get_query_axons.py
+++ b/template/api/get_query_axons.py
@@ -19,6 +19,9 @@
 import numpy as np
 import random
 import bittensor as bt
+import logging
+
+logger = logging.getLogger(__name__)
 
 
 async def ping_uids(dendrite, metagraph, uids, timeout=3):
@@ -55,11 +58,11 @@
             if response.dendrite.status_code != 200
         ]
     except Exception as e:
-        bt.logging.error(f"Dendrite ping failed: {e}")
+        logger.error(f"Dendrite ping failed: {e}")
         successful_uids = []
         failed_uids = uids
-    bt.logging.debug(f"ping() successful uids: {successful_uids}")
-    bt.logging.debug(f"ping() failed uids    : {failed_uids}")
+    logger.debug(f"ping() successful uids: {successful_uids}")
+    logger.debug(f"ping() failed uids    : {failed_uids}")
     return successful_uids, failed_uids
 
 
@@ -76,7 +79,7 @@
     Returns:
         list: A list of UIDs representing the available API nodes.
     """
-    bt.logging.debug(
+    logger.debug(
         f"Fetching available API nodes for subnet {metagraph.netuid}"
     )
     vtrust_uids = [
@@ -91,7 +94,7 @@
     query_uids, _ = await ping_uids(
         dendrite, metagraph, list(init_query_uids), timeout=timeout
     )
-    bt.logging.debug(
+    logger.debug(
         f"Available API node UIDs for subnet {metagraph.netuid}: {query_uids}"
     )
     if len(query_uids) > 3:
--- a/template/base/miner.py
+++ b/template/base/miner.py
@@ -27,6 +27,9 @@
 from template.utils.config import add_miner_args
 
 from typing import Union
+import logging
+
+logger = logging.getLogger(__name__)
 
 
 class BaseMinerNeuron(BaseNeuron):
@@ -46,11 +49,11 @@
 
         # Warn if allowing incoming requests from anyone.
         if not self.config.blacklist.force_validator_permit:
-            bt.logging.warning(
+            logger.warning(
                 "You are allowing non-validators to send requests to your miner. This is a security risk."
             )
         if self.config.blacklist.allow_non_registered:
-            bt.logging.warning(
+            logger.warning(
                 "You are allowing non-registered entities to send requests to your miner. This is a security risk."
             )
         # The axon handles request processing, allowing validators to send this miner requests.
@@ -60,13 +63,13 @@
         )
 
         # Attach determiners which functions are called when servicing a request.
-        bt.logging.info(f"Attaching forward function to miner axon.")
+        logger.info(f"Attaching forward function to miner axon.")
         self.axon.attach(
             forward_fn=self.forward,
             blacklist_fn=self.blacklist,
             priority_fn=self.priority,
         )
-        bt.logging.info(f"Axon created: {self.axon}")
+        logger.info(f"Axon created: {self.axon}")
 
         # Instantiate runners
         self.should_exit: bool = False
@@ -102,7 +105,7 @@
 
         # Serve passes the axon information to the network + netuid we are hosting on.
         # This will auto-update if the axon port of external ip have changed.
-        bt.logging.info(
+        logger.info(
             f"Serving miner axon {self.axon} on network: {self.config.subtensor.chain_endpoint} with netuid: {self.config.netuid}"
         )
         self.axon.serve(netuid=self.config.netuid, subtensor=self.subtensor)
@@ -110,7 +113,7 @@
         # Start  starts the miner's axon, making it active on the network.
         self.axon.start()
 
-        bt.logging.info(f"Miner starting at block: {self.block}")
+        logger.info(f"Miner starting at block: {self.block}")
 
         # This loop maintains the miner's operations until intentionally stopped.
         try:
@@ -133,12 +136,12 @@
         # If someone intentionally stops the miner, it'll safely terminate operations.
         except KeyboardInterrupt:
             self.axon.stop()
-            bt.logging.success("Miner killed by keyboard interrupt.")
+            logger.info("Miner killed by keyboard interrupt.")
             exit()
 
         # In case of unforeseen errors, the miner will log the error and continue operations.
         except Exception as e:
-            bt.logging.error(traceback.format_exc())
+            logger.error(traceback.format_exc())
 
     def run_in_background_thread(self):
         """
@@ -146,24 +149,24 @@
         This is useful for non-blocking operations.
         """
         if not self.is_running:
-            bt.logging.debug("Starting miner in background thread.")
+            logger.debug("Starting miner in background thread.")
             self.should_exit = False
             self.thread = threading.Thread(target=self.run, daemon=True)
             self.thread.start()
             self.is_running = True
-            bt.logging.debug("Started")
+            logger.debug("Started")
 
     def stop_run_thread(self):
         """
         Stops the miner's operations that are running in the background thread.
         """
         if self.is_running:
-            bt.logging.debug("Stopping miner in background thread.")
+            logger.debug("Stopping miner in background thread.")
             self.should_exit = True
             if self.thread is not None:
                 self.thread.join(5)
             self.is_running = False
-            bt.logging.debug("Stopped")
+            logger.debug("Stopped")
 
     def __enter__(self):
         """
@@ -190,7 +193,7 @@
 
     def resync_metagraph(self):
         """Resyncs the metagraph and updates the hotkeys and moving averages based on the new metagraph."""
-        bt.logging.info("resync_metagraph()")
+        logger.info("resync_metagraph()")
 
         # Sync the metagraph.
         self.metagraph.sync(subtensor=self.subtensor)
--- a/template/base/neuron.py
+++ b/template/base/neuron.py
@@ -27,6 +27,9 @@
 from template.utils.misc import ttl_get_block
 from template import __spec_version__ as spec_version
 from template.mock import MockSubtensor, MockMetagraph
+import logging
+
+logger = logging.getLogger(__name__)
 
 
 class BaseNeuron(ABC):
@@ -72,11 +75,11 @@
         self.device = self.config.neuron.device
 
         # Log the configuration for reference.
-        bt.logging.info(self.config)
+        logger.info(self.config)
 
         # Build Bittensor objects
         # These are core Bittensor classes to interact with the network.
-        bt.logging.info("Setting up bittensor objects.")
+        logger.info("Setting up bittensor objects.")
 
         # The wallet holds the cryptographic key pairs for the miner.
         if self.config.mock:
@@ -92,9 +95,9 @@
             self.subtensor = bt.subtensor(config=self.config)
             self.metagraph = self.subtensor.metagraph(self.config.netuid)
 
-        bt.logging.info(f"Wallet: {self.wallet}")
-        bt.logging.info(f"Subtensor: {self.subtensor}")
-        bt.logging.info(f"Metagraph: {self.metagraph}")
+        logger.info(f"Wallet: {self.wallet}")
+        logger.info(f"Subtensor: {self.subtensor}")
+        logger.info(f"Metagraph: {self.metagraph}")
 
         # Check if the miner is registered on the Bittensor network before proceeding further.
         self.check_registered()
@@ -103,7 +106,7 @@
         self.uid = self.metagraph.hotkeys.index(
             self.wallet.hotkey.ss58_address
         )
-        bt.logging.info(
+        logger.info(
             f"Running neuron on subnet: {self.config.netuid} with uid {self.uid} using network: {self.subtensor.chain_endpoint}"
         )
         self.step = 0
@@ -138,7 +141,7 @@
             netuid=self.config.netuid,
             hotkey_ss58=self.wallet.hotkey.ss58_address,
         ):
-            bt.logging.error(
+            logger.error(
                 f"Wallet: {self.wallet} is not registered on netuid {self.config.netuid}."
                 f" Please register the hotkey using `btcli subnets register` before trying again"
             )
@@ -169,11 +172,11 @@
         )  # don't set weights if you're a miner
 
     def save_state(self):
-        bt.logging.trace(
+        logger.debug(
             "save_state() not implemented for this neuron. You can implement this function to save model checkpoints or other useful data."
         )
 
     def load_state(self):
-        bt.logging.trace(
+        logger.debug(
             "load_state() not implemented for this neuron. You can implement this function to load model checkpoints or other useful data."
         )
--- a/template/base/utils/weight_utils.py
+++ b/template/base/utils/weight_utils.py
@@ -2,6 +2,9 @@
 from typing import Tuple, List, Union, Any
 import bittensor
 from numpy import ndarray, dtype, floating, complexfloating
+import logging
+
+logger = logging.getLogger(__name__)
 
 U32_MAX = 4294967295
 U16_MAX = 65535
@@ -80,10 +83,10 @@
     non_zero_weight_uids = uids[weights > 0]
 
     # Debugging information
-    bittensor.logging.debug(f"weights: {weights}")
-    bittensor.logging.debug(f"non_zero_weights: {non_zero_weights}")
-    bittensor.logging.debug(f"uids: {uids}")
-    bittensor.logging.debug(f"non_zero_weight_uids: {non_zero_weight_uids}")
+    logger.debug(f"weights: {weights}")
+    logger.debug(f"non_zero_weights: {non_zero_weights}")
+    logger.debug(f"uids: {uids}")
+    logger.debug(f"non_zero_weight_uids: {non_zero_weight_uids}")
 
     if np.min(weights) < 0:
         raise ValueError(
@@ -102,14 +105,14 @@
             )
         )
     if np.sum(weights) == 0:
-        bittensor.logging.debug("nothing to set on chain")
+        logger.debug("nothing to set on chain")
         return [], []  # Nothing to set on chain.
     else:
         max_weight = float(np.max(weights))
         weights = [
             float(value) / max_weight for value in weights
         ]  # max-upscale values (max_weight = 1).
-        bittensor.logging.debug(
+        logger.debug(
             f"setting on chain max: {max_weight} and weights: {weights}"
         )
 
@@ -124,7 +127,7 @@
         if uint16_val != 0:  # Filter zeros
             weight_vals.append(uint16_val)
             weight_uids.append(uid_i)
-    bittensor.logging.debug(f"final params: {weight_uids} : {weight_vals}")
+    logger.debug(f"final params: {weight_uids} : {weight_vals}")
     return weight_uids, weight_vals
 
 
@@ -149,7 +152,7 @@
     tuple[ndarray[Any, dtype[Any]], ndarray],
     tuple[Any, ndarray],
 ]:
-    bittensor.logging.debug("process_weights_for_netuid()")
+    logger.debug("process_weights_for_netuid()")
     bittensor.logging.debug("weights", weights)
     bittensor.logging.debug("netuid", netuid)
     bittensor.logging.debug("subtensor", subtensor)
@@ -178,13 +181,13 @@
     non_zero_weight_uids = uids[non_zero_weight_idx]
     non_zero_weights = weights[non_zero_weight_idx]
     if non_zero_weights.size == 0 or metagraph.n < min_allowed_weights:
-        bittensor.logging.warning("No non-zero weights returning all ones.")
+        logger.warning("No non-zero weights returning all ones.")
         final_weights = np.ones(metagraph.n) / metagraph.n
         bittensor.logging.debug("final_weights", final_weights)
         return np.arange(len(final_weights)), final_weights
 
     elif non_zero_weights.size < min_allowed_weights:
-        bittensor.logging.warning(
+        logger.warning(
             "No non-zero weights less then min allowed weight, returning all ones."
         )
         weights = (
--- a/template/base/validator.py
+++ b/template/base/validator.py
@@ -35,6 +35,9 @@
 )  # TODO: Replace when bittensor switches to numpy
 from template.mock import MockDendrite
 from template.utils.config import add_validator_args
+import logging
+
+logger = logging.getLogger(__name__)
 
 
 class BaseValidatorNeuron(BaseNeuron):
@@ -60,10 +63,10 @@
             self.dendrite = MockDendrite(wallet=self.wallet)
         else:
             self.dendrite = bt.dendrite(wallet=self.wallet)
-        bt.logging.info(f"Dendrite: {self.dendrite}")
+        logger.info(f"Dendrite: {self.dendrite}")
 
         # Set up initial scoring weights for validation
-        bt.logging.info("Building validation weights.")
+        logger.info("Building validation weights.")
         self.scores = np.zeros(self.metagraph.n, dtype=np.float32)
 
         # Init sync with the network. Updates the metagraph.
@@ -73,7 +76,7 @@
         if not self.config.neuron.axon_off:
             self.serve_axon()
         else:
-            bt.logging.warning("axon off, not serving ip to chain.")
+            logger.warning("axon off, not serving ip to chain.")
 
         # Create asyncio event loop to manage async tasks.
         self.loop = asyncio.get_event_loop()
@@ -87,7 +90,7 @@
     def serve_axon(self):
         """Serve axon to enable external connections."""
 
-        bt.logging.info("serving ip to chain...")
+        logger.info("serving ip to chain...")
         try:
             self.axon = bt.axon(wallet=self.wallet, config=self.config)
 
@@ -96,15 +99,15 @@
                     netuid=self.config.netuid,
                     axon=self.axon,
                 )
-                bt.logging.info(
+                logger.info(
                     f"Running validator {self.axon} on network: {self.config.subtensor.chain_endpoint} with netuid: {self.config.netuid}"
                 )
             except Exception as e:
-                bt.logging.error(f"Failed to serve Axon with exception: {e}")
+                logger.error(f"Failed to serve Axon with exception: {e}")
                 pass
 
         except Exception as e:
-            bt.logging.error(
+            logger.error(
                 f"Failed to create Axon initialize with exception: {e}"
             )
             pass
@@ -139,12 +142,12 @@
         # Check that validator is registered on the network.
         self.sync()
 
-        bt.logging.info(f"Validator starting at block: {self.block}")
+        logger.info(f"Validator starting at block: {self.block}")
 
         # This loop maintains the validator's operations until intentionally stopped.
         try:
             while True:
-                bt.logging.info(f"step({self.step}) block({self.block})")
+                logger.info(f"step({self.step}) block({self.block})")
 
                 # Run multiple forwards concurrently.
                 self.loop.run_until_complete(self.concurrent_forward())
@@ -161,13 +164,13 @@
         # If someone intentionally stops the validator, it'll safely terminate operations.
         except KeyboardInterrupt:
             self.axon.stop()
-            bt.logging.success("Validator killed by keyboard interrupt.")
+            logger.info("Validator killed by keyboard interrupt.")
             exit()
 
         # In case of unforeseen errors, the validator will log the error and continue operations.
         except Exception as err:
-            bt.logging.error(f"Error during validation: {str(err)}")
-            bt.logging.debug(
+            logger.error(f"Error during validation: {str(err)}")
+            logger.debug(
                 str(print_exception(type(err), err, err.__traceback__))
             )
 
@@ -177,23 +180,23 @@
         This method facilitates the use of the validator in a 'with' statement.
         """
         if not self.is_running:
-            bt.logging.debug("Starting validator in background thread.")
+            logger.debug("Starting validator in background thread.")
             self.should_exit = False
             self.thread = threading.Thread(target=self.run, daemon=True)
             self.thread.start()
             self.is_running = True
-            bt.logging.debug("Started")
+            logger.debug("Started")
 
     def stop_run_thread(self):
         """
         Stops the validator's operations that are running in the background thread.
         """
         if self.is_running:
-            bt.logging.debug("Stopping validator in background thread.")
+            logger.debug("Stopping validator in background thread.")
             self.should_exit = True
             self.thread.join(5)
             self.is_running = False
-            bt.logging.debug("Stopped")
+            logger.debug("Stopped")
 
     def __enter__(self):
         self.run_in_background_thread()
@@ -213,11 +216,11 @@
                        None if the context was exited without an exception.
         """
         if self.is_running:
-            bt.logging.debug("Stopping validator in background thread.")
+            logger.debug("Stopping validator in background thread.")
             self.should_exit = True
             self.thread.join(5)
             self.is_running = False
-            bt.logging.debug("Stopped")
+            logger.debug("Stopped")
 
     def set_weights(self):
         """
@@ -226,7 +229,7 @@
 
         # Check if self.scores contains any NaN values and log a warning if it does.
         if np.isnan(self.scores).any():
-            bt.logging.warning(
+            logger.warning(
                 f"Scores contain NaN values. This may be due to a lack of responses from miners, or a bug in your reward functions."
             )
 
@@ -279,13 +282,13 @@
             version_key=self.spec_version,
         )
         if result is True:
-            bt.logging.info("set_weights on chain successfully!")
+            logger.info("set_weights on chain successfully!")
         else:
             bt.logging.error("set_weights failed", msg)
 
     def resync_metagraph(self):
         """Resyncs the metagraph and updates the hotkeys and moving averages based on the new metagraph."""
-        bt.logging.info("resync_metagraph()")
+        logger.info("resync_metagraph()")
 
         # Copies state of metagraph before syncing.
         previous_metagraph = copy.deepcopy(self.metagraph)
@@ -297,7 +300,7 @@
         if previous_metagraph.axons == self.metagraph.axons:
             return
 
-        bt.logging.info(
+        logger.info(
             "Metagraph updated, re-syncing hotkeys, dendrite pool and moving averages"
         )
         # Zero out all hotkeys that have been replaced within overlapping range.
@@ -321,7 +324,7 @@
 
         # Check if rewards contains NaN values.
         if np.isnan(rewards).any():
-            bt.logging.warning(f"NaN values detected in rewards: {rewards}")
+            logger.warning(f"NaN values detected in rewards: {rewards}")
             # Replace any NaN values in rewards with 0.
             rewards = np.nan_to_num(rewards, nan=0)
 
@@ -336,8 +339,8 @@
 
         # Handle edge case: If either rewards or uids_array is empty.
         if rewards.size == 0 or uids_array.size == 0:
-            bt.logging.info(f"rewards: {rewards}, uids_array: {uids_array}")
-            bt.logging.warning(
+            logger.info(f"rewards: {rewards}, uids_array: {uids_array}")
+            logger.warning(
                 "Either rewards or uids_array is empty. No updates will be performed."
             )
             return
@@ -353,7 +356,7 @@
         # shape: [ metagraph.n ]
         scattered_rewards: np.ndarray = np.zeros_like(self.scores)
         scattered_rewards[uids_array] = rewards
-        bt.logging.debug(f"Scattered rewards: {rewards}")
+        logger.debug(f"Scattered rewards: {rewards}")
 
         # Update scores with rewards produced by this step.
         # shape: [ metagraph.n ]
@@ -361,11 +364,11 @@
         self.scores: np.ndarray = (
             alpha * scattered_rewards + (1 - alpha) * self.scores
         )
-        bt.logging.debug(f"Updated moving avg scores: {self.scores}")
+        logger.debug(f"Updated moving avg scores: {self.scores}")
 
     def save_state(self):
         """Saves the state of the validator to a file."""
-        bt.logging.info("Saving validator state.")
+        logger.info("Saving validator state.")
 
         # Save the state of the validator to file.
         np.savez(
@@ -377,7 +380,7 @@
 
     def load_state(self):
         """Loads the state of the validator from a file."""
-        bt.logging.info("Loading validator state.")
+        logger.info("Loading validator state.")
 
         # Load the state of the validator from file.
         state = np.load(self.config.neuron.full_path + "/state.npz")
--- a/template/mock.py
+++ b/template/mock.py
@@ -5,6 +5,9 @@
 import bittensor as bt
 
 from typing import List
+import logging
+
+logger = logging.getLogger(__name__)
 
 
 class MockSubtensor(bt.MockSubtensor):
@@ -47,8 +50,8 @@
             axon.ip = "127.0.0.0"
             axon.port = 8091
 
-        bt.logging.info(f"Metagraph: {self}")
-        bt.logging.info(f"Axons: {self.axons}")
+        logger.info(f"Metagraph: {self}")
+        logger.info(f"Axons: {self.axons}")
 
 
 class MockDendrite(bt.dendrite):
--- a/template/validator/forward.py
+++ b/template/validator/forward.py
@@ -23,6 +23,9 @@
 from template.protocol import Dummy
 from template.validator.reward import get_rewards
 from template.utils.uids import get_random_uids
+import logging
+
+logger = logging.getLogger(__name__)
 
 
 async def forward(self):
@@ -51,13 +54,13 @@
     )
 
     # Log the results for monitoring purposes.
-    bt.logging.info(f"Received responses: {responses}")
+    logger.info(f"Received responses: {responses}")
 
     # TODO(developer): Define how the validator scores responses.
     # Adjust the scores based on responses from miners.
     rewards = get_rewards(self, query=self.step, responses=responses)
 
-    bt.logging.info(f"Scored responses: {rewards}")
+    logger.info(f"Scored responses: {rewards}")
     # Update the scores based on the rewards. You may want to define your own update_scores function for custom behavior.
     self.update_scores(rewards, miner_uids)
     time.sleep(5)
--- a/template/validator/reward.py
+++ b/template/validator/reward.py
@@ -19,6 +19,9 @@
 import numpy as np
 from typing import List
 import bittensor as bt
+import logging
+
+logger = logging.getLogger(__name__)
 
 
 def reward(query: int, response: int) -> float:
@@ -29,7 +32,7 @@
     Returns:
     - float: The reward value for the miner.
     """
-    bt.logging.info(
+    logger.info(
         f"In rewards, query val: {query}, response val: {response}, rewards val: {1.0 if response == query * 2 else 0}"
     )
     return 1.0 if response == query * 2 else 0
--- /dev/null
+++ b/template/protocol_v11.py
@@ -0,0 +1,23 @@
+# slra-scaffold/2 models from template/protocol.py
+"""Request and response models replacing the bittensor 10 Synapse classes in template/protocol.py.
+
+bittensor 11.3 has no Synapse. For Dummy, the validator sends a DummyRequest and the
+miner answers with a DummyResponse, as JSON bodies signed with bittensor.http_auth (see
+the _server and _client modules beside this one). Generated by `python3 -m auditor
+migrate apply --scaffold`; check each model against the scaffold tasks in its report.
+"""
+
+import pydantic
+import typing
+
+
+class DummyRequest(pydantic.BaseModel):
+    """What the validator sends (bittensor 10: Dummy, template/protocol.py:43)."""
+
+    dummy_input: int
+
+
+class DummyResponse(pydantic.BaseModel):
+    """What the miner returns (bittensor 10: Dummy, template/protocol.py:43)."""
+
+    dummy_output: typing.Optional[int] = None
--- /dev/null
+++ b/template/protocol_v11_server.py
@@ -0,0 +1,129 @@
+# slra-scaffold/2 server from template/protocol.py
+"""bittensor 11.3 HTTP endpoint replacing the bittensor 10 axon for template/protocol.py.
+
+Every route reads the raw request body, verifies its btauth/1 signature with
+bittensor.http_auth.verify, checks that the caller may call this miner, and only
+then parses the body and calls your handler. Keep that order: `python3 -m auditor
+migrate verify` reports a route that changes it. Mount the router without a
+prefix: the path each route verifies is the path the client signed.
+
+Usage, once your forward functions are ported into a Handlers class::
+
+    import asyncio
+    import uvicorn
+
+    app = create_app(
+        hotkey_ss58=wallet.hotkey.ss58_address,
+        get_metagraph=lambda: metagraph,  # keep it synced
+        handlers=MyHandlers(),
+    )
+    asyncio.run(publish_endpoint(wallet, network="finney", netuid=NETUID, ip=PUBLIC_IP, port=8091))
+    uvicorn.run(app, host="0.0.0.0", port=8091)
+
+Generated by `python3 -m auditor migrate apply --scaffold`.
+"""
+
+from typing import Callable, Mapping, Optional, Protocol
+
+import bittensor
+import pydantic
+from fastapi import APIRouter, FastAPI, Request, Response
+from fastapi.responses import JSONResponse
+
+from .protocol_v11 import DummyRequest, DummyResponse
+
+
+class Handlers(Protocol):
+    """Your miner's code: one method per route, called only for verified, allowed callers."""
+
+    async def dummy(self, request: DummyRequest, caller: bittensor.http_auth.Caller) -> DummyResponse:
+        """Port of neurons/miner.py:45 forward."""
+        ...
+
+
+def check_caller(
+    metagraph: Optional[bittensor.Metagraph],
+    hotkey_ss58: str,
+    *,
+    require_validator_permit: bool = True,
+) -> Optional[str]:
+    """Why ``hotkey_ss58`` may not call this miner, or None if it may.
+
+    Replaces the bittensor 10 blacklist functions (neurons/miner.py:65 blacklist): port
+    any other rule they had (a minimum stake, an allow list) here.
+    """
+    if metagraph is None:
+        return "metagraph not loaded"
+    neuron = metagraph.by_hotkey(hotkey_ss58)
+    if neuron is None:
+        return "hotkey is not registered on this subnet"
+    if require_validator_permit and not neuron.validator_permit:
+        return "hotkey has no validator permit"
+    return None
+
+
+def create_router(
+    *,
+    hotkey_ss58: str,
+    get_metagraph: Callable[[], Optional[bittensor.Metagraph]],
+    handlers: Handlers,
+    nonce_store: Optional[bittensor.http_auth.NonceStore] = None,
+    require_validator_permit: bool = True,
+    sender_crypto_types: Optional[Mapping[str, int]] = None,
+) -> APIRouter:
+    """The routes for the Synapses of template/protocol.py; each verifies the request first."""
+    # The default store lives in this process. A server with several worker
+    # processes needs one shared store, or a request replayed to another worker
+    # is accepted again. Each signature is checked under the scheme this server
+    # trusts for the claimed hotkey: sr25519, as bittensor 10 did, unless
+    # sender_crypto_types names another one for it (bittensor.CRYPTO_ED25519). The
+    # request's own scheme header is never trusted: a bare address does not say its
+    # scheme.
+    store = nonce_store if nonce_store is not None else bittensor.http_auth.InMemoryNonceStore()
+    schemes = sender_crypto_types if sender_crypto_types is not None else {}
+    router = APIRouter()
+
+    @router.post("/dummy")
+    async def dummy(request: Request) -> Response:
+        raw = await request.body()
+        headers = {name.lower(): value for name, value in request.headers.items()}
+        try:
+            caller = bittensor.http_auth.verify(
+                headers,
+                raw,
+                method="POST",
+                path="/dummy",
+                self_hotkey_ss58=hotkey_ss58,
+                expected_crypto_type=schemes.get(
+                    headers.get("x-bittensor-hotkey", ""), bittensor.CRYPTO_SR25519
+                ),
+                nonce_store=store,
+            )
+        except bittensor.http_auth.AuthError as error:
+            return JSONResponse({"error": str(error)}, status_code=401)
+        refusal = check_caller(get_metagraph(), caller.hotkey_ss58, require_validator_permit=require_validator_permit)
+        if refusal is not None:
+            return JSONResponse({"error": refusal}, status_code=403)
+        try:
+            payload = DummyRequest.model_validate_json(raw)
+        except pydantic.ValidationError as error:
+            return JSONResponse({"error": str(error)}, status_code=422)
+        result = await handlers.dummy(payload, caller)
+        return Response(result.model_dump_json(), media_type="application/json")
+
+    return router
+
+
+def create_app(**kwargs) -> FastAPI:
+    """A FastAPI app serving ``create_router(**kwargs)``."""
+    app = FastAPI()
+    app.include_router(create_router(**kwargs))
+    return app
+
+
+async def publish_endpoint(wallet: bittensor.Wallet, *, network: str, netuid: int, ip: str, port: int) -> None:
+    """Publish this miner's ip:port on chain (replaces bittensor 10's ``axon.serve``)."""
+    async with bittensor.Subtensor(network) as client:
+        result = await client.execute(bittensor.ServeAxon(netuid=netuid, ip=ip, port=port), wallet)
+    if not result.success:
+        raise RuntimeError(result.message)
--- /dev/null
+++ b/template/protocol_v11_client.py
@@ -0,0 +1,62 @@
+# slra-scaffold/2 client from template/protocol.py
+"""bittensor 11.3 client replacing the bittensor 10 dendrite for template/protocol.py.
+
+Each query_<name> function signs the exact JSON body it sends with
+bittensor.http_auth.sign, bound to the receiving miner's hotkey, and posts it to
+the endpoint the miner published. A miner that cannot be reached, refuses the
+request or answers with something that is not a valid response gives None.
+`python3 -m auditor migrate verify` reports a send that is not signed this way.
+
+Generated by `python3 -m auditor migrate apply --scaffold`.
+"""
+
+import asyncio
+from typing import Optional, Sequence
+
+import bittensor
+import httpx
+import pydantic
+
+from .protocol_v11 import DummyRequest, DummyResponse
+
+# bittensor 10's dendrite default, in seconds
+DEFAULT_TIMEOUT = 12.0
+
+
+async def query_dummy(
+    wallet: bittensor.Wallet,
+    neurons: Sequence[bittensor.MetagraphNeuron],
+    request: DummyRequest,
+    *,
+    timeout: float = DEFAULT_TIMEOUT,
+) -> list[Optional[DummyResponse]]:
+    """Send ``request`` to each neuron; one DummyResponse or None per neuron, in order.
+
+    Replaces ``dendrite(axons=..., synapse=Dummy(...))``.
+    """
+    body = request.model_dump_json().encode()
+    async with httpx.AsyncClient(timeout=timeout) as client:
+        sends = (_send_dummy(client, wallet, neuron, body) for neuron in neurons)
+        return list(await asyncio.gather(*sends))
+
+
+async def _send_dummy(
+    client: httpx.AsyncClient,
+    wallet: bittensor.Wallet,
+    neuron: bittensor.MetagraphNeuron,
+    body: bytes,
+) -> Optional[DummyResponse]:
+    if neuron.axon is None:
+        return None
+    headers = bittensor.http_auth.sign(wallet, method="POST", path="/dummy", body=body, receiver_ss58=neuron.hotkey)
+    headers["Content-Type"] = "application/json"
+    try:
+        response = await client.post(f"http://{neuron.axon}/dummy", content=body, headers=headers)
+    except httpx.HTTPError:
+        return None
+    if response.status_code != 200:
+        return None
+    try:
+        return DummyResponse.model_validate_json(response.content)
+    except pydantic.ValidationError:
+        return None
```
