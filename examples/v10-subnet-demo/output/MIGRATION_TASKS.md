# Bittensor 11 migration tasks: `work`

45 tasks in 5 files · baseline `before` · bittensor 10.5.0 -> 11.3.16

> For people and AI coding tools: work through the tasks in order, phase by phase, and keep to the rules below in every one. Line numbers are where each place was when this list was made; edits move them, so find each place by its code. When a phase is done, make the list again: it shows what is left.

## Rules for every task

1. Do not delete functionality: everything the bittensor 10 code did (each request it answered, each check, retry, metric and command-line flag) keeps a bittensor 11 equivalent, unless the task says there is none.
2. Do not swallow errors with try/except: no bare except or except Exception that hides a failure. Where a bittensor 11 call now raises (ChainError, AuthError) instead of returning a failure, handle it where the old return value was checked.
3. Leave no bittensor 10 call behind: `migrate verify` must not list any.
4. Use only names bittensor 11.3 has: the targets below come from its index, and `migrate verify` rejects names and keyword arguments it lacks.
5. Keep each generated route as generated: it reads the raw body, verifies it with bittensor.http_auth.verify, checks the caller, and only then parses the body and calls your handler. `migrate verify` fails a route that changes this.

## Acceptance

The migration is done when `python3 -m auditor migrate verify work --baseline before` exits 0 and `python3 -m auditor migrate tasks work --baseline before` lists no task.

## 1. Check the generated request and response models (1)

Each Synapse became a request model and a response model in the generated models file. Settle their fields and types first: the handlers and calls below use them.

### `reverse_subnet/protocol.py`

- [ ] **T1** line 14 · port deserialize
  - Code: `def deserialize(self) -> typing.Optional[str]:`
  - Do: Reverse.deserialize was not copied: query_reverse() returns ReverseResponse objects; port deserialize() as a function over them.
  - 11.3 target: `reverse_subnet/protocol_v11.py:ReverseResponse`
    ```python
    ReverseRequest(text: str)
    ReverseResponse(reversed_text: typing.Optional[str] = None)
    ```
  - What changes: bittensor 11.3 has no Synapse: Reverse becomes ReverseRequest (what the validator sends) and ReverseResponse (what the miner returns), plain pydantic models.

## 2. Serve requests with the generated server (5)

The generated server answers each request: port each forward function into its Handlers method and each blacklist into check_caller, then replace the axon with the generated app.

### `neurons/miner.py`

- [ ] **T2** line 20 · replace the axon with the generated server
  - Code: `bt.Axon.add_args(parser)`
  - Do: Replace the axon (its construction and its attach, serve, start and add_args calls) with the generated server in reverse_subnet/protocol_v11_server.py: build the app with create_app(...), which passes its keyword arguments to create_router: your hotkey, a function that returns the synced metagraph and your Handlers implementation; run it with an ASGI server such as uvicorn (`await uvicorn.Server(uvicorn.Config(app, host=..., port=...)).serve()` inside your event loop); and publish ip:port on chain with publish_endpoint(...), which replaces axon.serve.
  - 11.3 target: `reverse_subnet/protocol_v11_server.py:create_app`
    ```python
    def create_app(**kwargs) -> FastAPI
    def create_router(*, hotkey_ss58: str, get_metagraph: Callable[[], Optional[bittensor.Metagraph]], handlers: Handlers, nonce_store: Optional[bittensor.http_auth.NonceStore]=None, require_validator_permit: bool=True, sender_crypto_types: Optional[Mapping[str, int]]=None) -> APIRouter
    async def publish_endpoint(wallet: bittensor.Wallet, *, network: str, netuid: int, ip: str, port: int) -> None
    ```
  - What changes: bittensor.Axon is not in 11.3; the SDK says: "v11 has no miner/validator networking stack (axon/dendrite/synapse); publish your endpoint with the ServeAxon intent, keep your own HTTP layer, and authenticate requests with bittensor.http_auth".
- [ ] **T3** line 32 · replace the axon with the generated server
  - Code: `self.axon = bt.Axon(wallet=self.wallet, config=config)`
  - Do: Replace the axon (its construction and its attach, serve, start and add_args calls) with the generated server in reverse_subnet/protocol_v11_server.py: build the app with create_app(...), which passes its keyword arguments to create_router: your hotkey, a function that returns the synced metagraph and your Handlers implementation; run it with an ASGI server such as uvicorn (`await uvicorn.Server(uvicorn.Config(app, host=..., port=...)).serve()` inside your event loop); and publish ip:port on chain with publish_endpoint(...), which replaces axon.serve.
  - 11.3 target: `reverse_subnet/protocol_v11_server.py:create_app`
    ```python
    def create_app(**kwargs) -> FastAPI
    def create_router(*, hotkey_ss58: str, get_metagraph: Callable[[], Optional[bittensor.Metagraph]], handlers: Handlers, nonce_store: Optional[bittensor.http_auth.NonceStore]=None, require_validator_permit: bool=True, sender_crypto_types: Optional[Mapping[str, int]]=None) -> APIRouter
    async def publish_endpoint(wallet: bittensor.Wallet, *, network: str, netuid: int, ip: str, port: int) -> None
    ```
  - What changes: bittensor.Axon is not in 11.3; the SDK says: "v11 has no miner/validator networking stack (axon/dendrite/synapse); publish your endpoint with the ServeAxon intent, keep your own HTTP layer, and authenticate requests with bittensor.http_auth".
- [ ] **T4** line 36 · port the forward function
  - Code: `async def forward(self, synapse: Reverse) -> Reverse:`
  - Do: Port forward into Handlers.reverse (reverse_subnet/protocol_v11_server.py): it receives a ReverseRequest and the verified caller, and returns a ReverseResponse.
  - 11.3 target: `reverse_subnet/protocol_v11_server.py:Handlers.reverse`
    ```python
    async def reverse(self, request: ReverseRequest, caller: bittensor.http_auth.Caller) -> ReverseResponse
    ```
  - What changes: bittensor 11.3 has no axon: the generated server calls Handlers.reverse with a verified ReverseRequest and the caller, and sends back the ReverseResponse it returns.
- [ ] **T5** line 41 · port the blacklist into check_caller
  - Code: `async def blacklist(self, synapse: Reverse) -> typing.Tuple[bool, str]:`
  - Do: Port blacklist into check_caller (reverse_subnet/protocol_v11_server.py). check_caller already refuses unregistered hotkeys and, unless require_validator_permit=False, hotkeys without a validator permit; add any other rule it had (a minimum stake, an allow list).
  - 11.3 target: `reverse_subnet/protocol_v11_server.py:check_caller`
    ```python
    def check_caller(metagraph: Optional[bittensor.Metagraph], hotkey_ss58: str, *, require_validator_permit: bool=True) -> Optional[str]
    ```
  - What changes: bittensor 11.3 has no blacklist_fn: each generated route asks check_caller whether the verified caller may call.
- [ ] **T6** line 50 · priority function: no replacement
  - Code: `async def priority(self, synapse: Reverse) -> float:`
  - Do: priority has no replacement: bittensor 11.3 has no request priority queue. If it ranked callers by stake, limit concurrent requests in your server instead.
  - What changes: bittensor 11.3 has no priority_fn: the generated server does not rank requests.

## 3. Send requests with the generated client (2)

The generated query functions send each request, signed for its receiving miner: replace each dendrite call and the dendrite itself.

### `neurons/validator.py`

- [ ] **T7** line 38 · replace the dendrite with the generated client
  - Code: `dendrite = bt.Dendrite(wallet=wallet)`
  - Do: Drop the dendrite: send each request with the query_* functions in reverse_subnet/protocol_v11_client.py. Each signs the body for its receiving miner with bittensor.http_auth.sign and posts it to the endpoint the miner published; pass them the wallet the dendrite was built with.
  - 11.3 target: `reverse_subnet/protocol_v11_client.py:query_reverse`
    ```python
    async def query_reverse(wallet: bittensor.Wallet, neurons: Sequence[bittensor.MetagraphNeuron], request: ReverseRequest, *, timeout: float=DEFAULT_TIMEOUT) -> list[Optional[ReverseResponse]]
    ```
  - What changes: bittensor.Dendrite is not in 11.3; the SDK says: "v11 has no miner/validator networking stack (axon/dendrite/synapse); publish your endpoint with the ServeAxon intent, keep your own HTTP layer, and authenticate requests with bittensor.http_auth".
- [ ] **T8** line 46 · replace the dendrite call
  - Code: `replies = await dendrite(`
  - Do: Replace this dendrite call with `await query_reverse(wallet, neurons, ReverseRequest(...), timeout=12)` from reverse_subnet/protocol_v11_client.py; it returns one ReverseResponse or None per neuron. The call passed deserialize=True: apply your port of Reverse.deserialize to each response.
  - 11.3 target: `reverse_subnet/protocol_v11_client.py:query_reverse`
    ```python
    async def query_reverse(wallet: bittensor.Wallet, neurons: Sequence[bittensor.MetagraphNeuron], request: ReverseRequest, *, timeout: float=DEFAULT_TIMEOUT) -> list[Optional[ReverseResponse]]
    ```
  - What changes: bittensor 11.3 has no dendrite: query_reverse signs the request body for each receiving miner and posts it.

## 4. Chain client, metagraph and wallet (14)

Port the Subtensor, metagraph, wallet and module calls to the 11.3 targets named below.

### `neurons/miner.py`

- [ ] **T9** line 29 · B-SIGNATURE — call that 11.3 would reject
  - Code: `self.wallet = bt.Wallet(config=config)`
  - Do: Pass only the arguments the 11.3 signature accepts (listed in the finding).
  - 11.3 target: `bittensor.Wallet`
    ```python
    bittensor.Wallet(name, hotkey, path)
    ```
  - What changes: In 11.3 bittensor.Wallet(name, hotkey, path) does not accept config=.
- [ ] **T10** line 30 · B-SIGNATURE — call that 11.3 would reject
  - Code: `self.subtensor = bt.Subtensor(config=config)`
  - Do: Pass only the arguments the 11.3 signature accepts (listed in the finding).
  - 11.3 target: `bittensor.Subtensor`
    ```python
    bittensor.Subtensor(network, *, policy, fallback_endpoints, archive_endpoints, retry_forever, substrate)
    ```
  - What changes: In 11.3 bittensor.Subtensor(network, *, policy, fallback_endpoints, archive_endpoints, retry_forever, substrate) does not accept config=.
- [ ] **T11** line 31 · B-SUBTENSOR — Subtensor method or attribute that 11.3 does not have
  - Code: `self.metagraph = self.subtensor.metagraph(config.netuid)`
  - Do: Replace `self.subtensor.metagraph(config.netuid)` with `self.subtensor.subnets.metagraph(config.netuid)`.
  - 11.3 target: `bittensor.Subtensor.subnets.metagraph`
    ```python
    bittensor.Subtensor.subnets.metagraph(netuid, block, *, commitments, revealed_encoding)
    ```
  - What changes: Subtensor.metagraph is not in bittensor 11.3. Returns an 11.3 Metagraph snapshot (hotkeys, coldkeys, neurons); `lite` and `mechid` are gone and S, I, uids, axons become per-neuron fields.
- [ ] **T12** line 46 · B-METAGRAPH — Metagraph constructor or attribute that 11.3 does not have
  - Code: `if not self.metagraph.validator_permit[uid]:`
  - Do: Replace `self.metagraph.validator_permit` with `[n.validator_permit for n in self.metagraph.neurons]`.
  - 11.3 target: `bittensor.MetagraphNeuron.validator_permit`
    ```python
    bittensor.MetagraphNeuron.validator_permit (attribute)
    ```
  - What changes: Metagraph.validator_permit is not in bittensor 11.3.
- [ ] **T13** line 52 · B-METAGRAPH — Metagraph constructor or attribute that 11.3 does not have
  - Code: `return float(self.metagraph.S[uid])`
  - Do: Replace `self.metagraph.S` with `[n.total_stake for n in self.metagraph.neurons]`.
  - 11.3 target: `bittensor.MetagraphNeuron.total_stake`
    ```python
    bittensor.MetagraphNeuron.total_stake (attribute)
    ```
  - What changes: Metagraph.S is not in bittensor 11.3.
- [ ] **T14** line 61 · B-METAGRAPH — Metagraph constructor or attribute that 11.3 does not have
  - Code: `self.metagraph.sync(subtensor=self.subtensor)`
  - Do: Replace `self.metagraph.sync(subtensor=self.subtensor)` with `self.metagraph = self.subtensor.subnets.metagraph(self.metagraph.netuid)`.
  - 11.3 target: `bittensor.Subtensor.subnets.metagraph`
    ```python
    bittensor.Subtensor.subnets.metagraph(netuid, block, *, commitments, revealed_encoding)
    ```
  - What changes: Metagraph.sync is not in bittensor 11.3.

### `neurons/validator.py`

- [ ] **T15** line 37 · B-SIGNATURE — call that 11.3 would reject
  - Code: `wallet = bt.Wallet(config=config)`
  - Do: Pass only the arguments the 11.3 signature accepts (listed in the finding).
  - 11.3 target: `bittensor.Wallet`
    ```python
    bittensor.Wallet(name, hotkey, path)
    ```
  - What changes: In 11.3 bittensor.Wallet(name, hotkey, path) does not accept config=.
- [ ] **T16** line 40 · B-ASYNC — AsyncSubtensor and its factories
  - Code: `async with bt.AsyncSubtensor(network=config.subtensor.network) as subtensor:`
  - Do: Use `async with bittensor.Subtensor(network) as client:` or `client = await bittensor.Subtensor(network)`.
  - 11.3 target: `bittensor.Subtensor`
    ```python
    bittensor.Subtensor(network, *, policy, fallback_endpoints, archive_endpoints, retry_forever, substrate)
    ```
  - What changes: bittensor.AsyncSubtensor is not in 11.3; the SDK says: "use `async with bittensor.Subtensor(network) as client:` or `await bittensor.Subtensor(network)`".
- [ ] **T17** line 41 · B-SUBTENSOR — Subtensor method or attribute that 11.3 does not have
  - Code: `metagraph = await subtensor.metagraph(config.netuid)`
  - Do: use bittensor.Subtensor.subnets.metagraph
  - 11.3 target: `bittensor.Subtensor.subnets.metagraph`
    ```python
    bittensor.Subtensor.subnets.metagraph(netuid, block, *, commitments, revealed_encoding)
    ```
  - What changes: Subtensor.metagraph is not in bittensor 11.3. Returns an 11.3 Metagraph snapshot (hotkeys, coldkeys, neurons); `lite` and `mechid` are gone and S, I, uids, axons become per-neuron fields.
- [ ] **T18** line 43 · B-METAGRAPH — Metagraph constructor or attribute that 11.3 does not have
  - Code: `serving = [uid for uid in metagraph.uids.tolist() if metagraph.axons[uid].is_serving]`
  - Do: Replace `metagraph.uids` with `[n.uid for n in metagraph.neurons]`.
  - 11.3 target: `bittensor.MetagraphNeuron.uid`
    ```python
    bittensor.MetagraphNeuron.uid (attribute)
    ```
  - What changes: Metagraph.uids is not in bittensor 11.3.
- [ ] **T19** line 43 · B-METAGRAPH — Metagraph constructor or attribute that 11.3 does not have
  - Code: `serving = [uid for uid in metagraph.uids.tolist() if metagraph.axons[uid].is_serving]`
  - Do: Replace `metagraph.axons` with `[n.axon for n in metagraph.neurons]`.
  - 11.3 target: `bittensor.MetagraphNeuron.axon`
    ```python
    bittensor.MetagraphNeuron.axon (attribute)
    ```
  - What changes: Metagraph.axons is not in bittensor 11.3.
- [ ] **T20** line 47 · B-METAGRAPH — Metagraph constructor or attribute that 11.3 does not have
  - Code: `axons=[metagraph.axons[uid] for uid in uids],`
  - Do: Replace `metagraph.axons` with `[n.axon for n in metagraph.neurons]`.
  - 11.3 target: `bittensor.MetagraphNeuron.axon`
    ```python
    bittensor.MetagraphNeuron.axon (attribute)
    ```
  - What changes: Metagraph.axons is not in bittensor 11.3.
- [ ] **T21** line 56 · B-SUBTENSOR — Subtensor method or attribute that 11.3 does not have
  - Code: `success, message = await subtensor.set_weights(`
  - Do: use bittensor.SetWeights
  - 11.3 target: `bittensor.SetWeights`
    ```python
    bittensor.SetWeights(netuid, uids, weights, mechid, version_key, for_hotkey, raw_u16)
    ```
  - What changes: Subtensor.set_weights is not in bittensor 11.3. Run the intent on this client: subtensor.execute(bittensor.SetWeights(netuid=netuid, uids=uids, weights=weights, mechid=mechid), wallet), or pass weights as a {uid: weight} mapping. wait_for_inclusion, wait_for_finalization and period move to execute(); it returns an ExtrinsicResult (check .success or call .raise_for_failure()) instead of (success, message). version_key now defaults to 0, not the SDK version: pass the subnet's key if it enforces one. bittensor.set_weights(...) is no drop-in: it connects to its own network argument (finney by default), not to this client.
- [ ] **T22** line 66 · B-SUBTENSOR — Subtensor method or attribute that 11.3 does not have
  - Code: `metagraph = await subtensor.metagraph(config.netuid)`
  - Do: use bittensor.Subtensor.subnets.metagraph
  - 11.3 target: `bittensor.Subtensor.subnets.metagraph`
    ```python
    bittensor.Subtensor.subnets.metagraph(netuid, block, *, commitments, revealed_encoding)
    ```
  - What changes: Subtensor.metagraph is not in bittensor 11.3. Returns an 11.3 Metagraph snapshot (hotkeys, coldkeys, neurons); `lite` and `mechid` are gone and S, I, uids, axons become per-neuron fields.

## 5. Command-line configuration (10)

bittensor 11.3 parses no command line: keep each flag with argparse (or your own settings) and pass the values to bittensor.Subtensor and bittensor.Wallet.

### `neurons/miner.py`

- [ ] **T23** line 15 · C-CONFIG — bittensor argparse configuration
  - Code: `def get_config() -> bt.Config:`
  - Do: 11.3 does not parse command-line arguments: use argparse (or your own settings) and pass values to bittensor.Subtensor and bittensor.Wallet directly.
  - What changes: bittensor.Config is not in 11.3; the SDK says: "removed — the SDK no longer parses CLI args; pass arguments directly".
- [ ] **T24** line 18 · C-CONFIG — bittensor argparse configuration
  - Code: `bt.Wallet.add_args(parser)`
  - Do: 11.3 does not parse command-line arguments: use argparse (or your own settings) and pass values to bittensor.Subtensor and bittensor.Wallet directly.
  - What changes: bittensor.Wallet.add_args is bittensor's argparse integration, which 11.3 removed.
- [ ] **T25** line 19 · C-CONFIG — bittensor argparse configuration
  - Code: `bt.Subtensor.add_args(parser)`
  - Do: 11.3 does not parse command-line arguments: use argparse (or your own settings) and pass values to bittensor.Subtensor and bittensor.Wallet directly.
  - What changes: bittensor.Subtensor.add_args is bittensor's argparse integration, which 11.3 removed.
- [ ] **T26** line 22 · C-CONFIG — bittensor argparse configuration
  - Code: `return bt.Config(parser)`
  - Do: 11.3 does not parse command-line arguments: use argparse (or your own settings) and pass values to bittensor.Subtensor and bittensor.Wallet directly.
  - What changes: bittensor.Config is not in 11.3; the SDK says: "removed — the SDK no longer parses CLI args; pass arguments directly".
- [ ] **T27** line 26 · C-CONFIG — bittensor argparse configuration
  - Code: `def __init__(self, config: bt.Config):`
  - Do: 11.3 does not parse command-line arguments: use argparse (or your own settings) and pass values to bittensor.Subtensor and bittensor.Wallet directly.
  - What changes: bittensor.Config is not in 11.3; the SDK says: "removed — the SDK no longer parses CLI args; pass arguments directly".

### `neurons/validator.py`

- [ ] **T28** line 16 · C-CONFIG — bittensor argparse configuration
  - Code: `def get_config() -> bt.Config:`
  - Do: 11.3 does not parse command-line arguments: use argparse (or your own settings) and pass values to bittensor.Subtensor and bittensor.Wallet directly.
  - What changes: bittensor.Config is not in 11.3; the SDK says: "removed — the SDK no longer parses CLI args; pass arguments directly".
- [ ] **T29** line 20 · C-CONFIG — bittensor argparse configuration
  - Code: `bt.Wallet.add_args(parser)`
  - Do: 11.3 does not parse command-line arguments: use argparse (or your own settings) and pass values to bittensor.Subtensor and bittensor.Wallet directly.
  - What changes: bittensor.Wallet.add_args is bittensor's argparse integration, which 11.3 removed.
- [ ] **T30** line 21 · C-CONFIG — bittensor argparse configuration
  - Code: `bt.Subtensor.add_args(parser)`
  - Do: 11.3 does not parse command-line arguments: use argparse (or your own settings) and pass values to bittensor.Subtensor and bittensor.Wallet directly.
  - What changes: bittensor.Subtensor.add_args is bittensor's argparse integration, which 11.3 removed.
- [ ] **T31** line 23 · C-CONFIG — bittensor argparse configuration
  - Code: `return bt.Config(parser)`
  - Do: 11.3 does not parse command-line arguments: use argparse (or your own settings) and pass values to bittensor.Subtensor and bittensor.Wallet directly.
  - What changes: bittensor.Config is not in 11.3; the SDK says: "removed — the SDK no longer parses CLI args; pass arguments directly".
- [ ] **T32** line 35 · C-CONFIG — bittensor argparse configuration
  - Code: `async def run(config: bt.Config) -> None:`
  - Do: 11.3 does not parse command-line arguments: use argparse (or your own settings) and pass values to bittensor.Subtensor and bittensor.Wallet directly.
  - What changes: bittensor.Config is not in 11.3; the SDK says: "removed — the SDK no longer parses CLI args; pass arguments directly".

## 6. Logging (7)

Log through the standard library: a module logger in each file, logging configured where the program starts.

### `neurons/miner.py`

- [ ] **T33** line 1 · configure logging where the program starts
  - Do: Configure logging where the miner and validator start, e.g. logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"). The rewritten calls log through the standard library, which shows nothing below WARNING until it is configured; bittensor 10 showed INFO and DEBUG once switched on.
  - What changes: The code before the migration logged through bt.logging, which showed INFO and DEBUG once switched on. The standard library shows nothing below WARNING until logging is configured where the program starts.
- [ ] **T34** line 21 · B-LOG-CONFIG — bittensor logging configuration
  - Code: `bt.logging.add_args(parser)`
  - Do: Configure the standard library instead: logging.basicConfig(level=...) for your own code and logging.getLogger('bittensor').setLevel(...) for the SDK's logs.
  - What changes: bittensor.logging is not in 11.3; the SDK says: "use the standard `logging` module; the SDK logs under the 'bittensor' logger namespace".
- [ ] **T35** line 28 · B-LOG-CONFIG — bittensor logging configuration
  - Code: `bt.logging(config=config)`
  - Do: Configure the standard library instead: logging.basicConfig(level=...) for your own code and logging.getLogger('bittensor').setLevel(...) for the SDK's logs.
  - What changes: bittensor.logging is not in 11.3; the SDK says: "use the standard `logging` module; the SDK logs under the 'bittensor' logger namespace".

### `neurons/validator.py`

- [ ] **T36** line 1 · configure logging where the program starts
  - Do: Configure logging where the miner and validator start, e.g. logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"). The rewritten calls log through the standard library, which shows nothing below WARNING until it is configured; bittensor 10 showed INFO and DEBUG once switched on.
  - What changes: The code before the migration logged through bt.logging, which showed INFO and DEBUG once switched on. The standard library shows nothing below WARNING until logging is configured where the program starts.
- [ ] **T37** line 22 · B-LOG-CONFIG — bittensor logging configuration
  - Code: `bt.logging.add_args(parser)`
  - Do: Configure the standard library instead: logging.basicConfig(level=...) for your own code and logging.getLogger('bittensor').setLevel(...) for the SDK's logs.
  - What changes: bittensor.logging is not in 11.3; the SDK says: "use the standard `logging` module; the SDK logs under the 'bittensor' logger namespace".
- [ ] **T38** line 36 · B-LOG-CONFIG — bittensor logging configuration
  - Code: `bt.logging(config=config)`
  - Do: Configure the standard library instead: logging.basicConfig(level=...) for your own code and logging.getLogger('bittensor').setLevel(...) for the SDK's logs.
  - What changes: bittensor.logging is not in 11.3; the SDK says: "use the standard `logging` module; the SDK logs under the 'bittensor' logger namespace".
- [ ] **T39** line 54 · B-LOG-ARGS — bittensor logging call with prefix, suffix or extra arguments
  - Code: `bt.logging.info(f"Updated scores: {scores}", prefix="validator")`
  - Do: bt.logging joined its 2nd and 3rd arguments as prefix - message - suffix; the standard library reads extra arguments as %-format values. Build the string yourself, e.g. logger.info(f"{prefix} - {message}").
  - What changes: bittensor.logging is not in 11.3; the SDK says: "use the standard `logging` module; the SDK logs under the 'bittensor' logger namespace". This call does not pass exactly one message, or passes bt.logging-only arguments such as prefix or suffix.

## 7. Retire the bittensor 10 protocol (4)

Once the replacements are in place, delete the bittensor 10 protocol: its Synapse classes and every import of their modules.

### `neurons/miner.py`

- [ ] **T40** line 9 · stop loading the protocol module
  - Code: `from reverse_subnet.protocol import Reverse`
  - Do: Stop loading reverse_subnet.protocol here. Use the generated replacements: the ReverseRequest/ReverseResponse models from reverse_subnet/protocol_v11.py, query_reverse from reverse_subnet/protocol_v11_client.py, and Handlers and check_caller from reverse_subnet/protocol_v11_server.py. Move anything else this file takes from reverse_subnet/protocol.py into a module that stays.
  - 11.3 target: `reverse_subnet/protocol_v11.py:ReverseRequest`
  - What changes: bittensor 11.3 has no Synapse, so reverse_subnet/protocol.py (which defines Reverse) fails when it is imported; this file loads it (line 9).

### `neurons/validator.py`

- [ ] **T41** line 10 · stop loading the protocol module
  - Code: `from reverse_subnet.protocol import Reverse`
  - Do: Stop loading reverse_subnet.protocol here. Use the generated replacements: the ReverseRequest/ReverseResponse models from reverse_subnet/protocol_v11.py, query_reverse from reverse_subnet/protocol_v11_client.py, and Handlers and check_caller from reverse_subnet/protocol_v11_server.py. Move anything else this file takes from reverse_subnet/protocol.py into a module that stays.
  - 11.3 target: `reverse_subnet/protocol_v11.py:ReverseRequest`
  - What changes: bittensor 11.3 has no Synapse, so reverse_subnet/protocol.py (which defines Reverse) fails when it is imported; this file loads it (line 10).

### `reverse_subnet/__init__.py`

- [ ] **T42** line 3 · the package __init__ loads the protocol module
  - Code: `from . import protocol`
  - Do: Remove this import of .protocol: Python runs reverse_subnet/__init__.py before any module of the package, reverse_subnet/protocol_v11.py, reverse_subnet/protocol_v11_server.py, reverse_subnet/protocol_v11_client.py included, so while it imports reverse_subnet/protocol.py nothing in the package imports under bittensor 11. Where other code reads the Synapse classes from the package, import the generated models there instead.
  - 11.3 target: `reverse_subnet/protocol_v11.py:ReverseRequest`
  - What changes: bittensor 11.3 has no Synapse, so reverse_subnet/protocol.py (which defines Reverse) fails when it is imported; this package imports it (line 3).

### `reverse_subnet/protocol.py`

- [ ] **T43** line 8 · delete the Synapse class
  - Code: `class Reverse(bt.Synapse):`
  - Do: Delete class Reverse once ReverseRequest and ReverseResponse in reverse_subnet/protocol_v11.py, Handlers.reverse in reverse_subnet/protocol_v11_server.py and query_reverse in reverse_subnet/protocol_v11_client.py replace it and nothing imports it any more (the retire-import tasks). Delete the module when nothing in it is still used.
  - 11.3 target: `reverse_subnet/protocol_v11.py:ReverseRequest`
    ```python
    ReverseRequest(text: str)
    ReverseResponse(reversed_text: typing.Optional[str] = None)
    ```
  - What changes: bittensor 11.3 has no Synapse: class Reverse fails as soon as its module is imported.

## 8. Dependencies (2)

Last: declare what the migrated code imports, and pin bittensor 11.

### `requirements.txt`

- [ ] **T44** line 1 · A-DEP-PIN — dependency pin that excludes bittensor 11
  - Code: `bittensor==10.5.0`
  - Do: Last: once no other task is left, run `python3 -m auditor migrate apply work --write` again; it pins bittensor>=11.3.16,<11.4 when nothing else remains. Or change the pin to bittensor>=11.3.16,<11.4 yourself.
  - What changes: bittensor==10.5.0 excludes bittensor 11.3.16.
- [ ] **T45** line 1 · declare the packages the scaffold imports
  - Code: `bittensor==10.5.0`
  - Do: Declare fastapi (the server), httpx (the client), pydantic (the models, server and client) in requirements.txt, and an ASGI server to run the app, such as uvicorn.
  - What changes: The generated scaffold imports packages bittensor 11.3 does not install: the server is a FastAPI app, the client sends with httpx, the models are pydantic models.
