# Bittensor 11 migration tasks: `work`

164 tasks in 23 files · baseline `before` · bittensor 10.5.0 -> 11.3.16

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

### `template/protocol.py`

- [ ] **T1** line 60 · port deserialize
  - Code: `def deserialize(self) -> int:`
  - Do: Dummy.deserialize was not copied: query_dummy() returns DummyResponse objects; port deserialize() as a function over them.
  - 11.3 target: `template/protocol_v11.py:DummyResponse`
    ```python
    DummyRequest(dummy_input: int)
    DummyResponse(dummy_output: typing.Optional[int] = None)
    ```
  - What changes: bittensor 11.3 has no Synapse: Dummy becomes DummyRequest (what the validator sends) and DummyResponse (what the miner returns), plain pydantic models.

## 2. Serve requests with the generated server (11)

The generated server answers each request: port each forward function into its Handlers method and each blacklist into check_caller, then replace the axon with the generated app.

### `docs/stream_tutorial/config.py`

- [ ] **T2** line 7 · replace the axon with the generated server
  - Code: `bt.axon.check_config(config)`
  - Do: Replace the axon (its construction and its attach, serve, start and add_args calls) with the generated server in template/protocol_v11_server.py: build the app with create_app(...), which passes its keyword arguments to create_router: your hotkey, a function that returns the synced metagraph and your Handlers implementation; run it with an ASGI server such as uvicorn (`await uvicorn.Server(uvicorn.Config(app, host=..., port=...)).serve()` inside your event loop); and publish ip:port on chain with publish_endpoint(...), which replaces axon.serve.
  - 11.3 target: `template/protocol_v11_server.py:create_app`
    ```python
    def create_app(**kwargs) -> FastAPI
    def create_router(*, hotkey_ss58: str, get_metagraph: Callable[[], Optional[bittensor.Metagraph]], handlers: Handlers, nonce_store: Optional[bittensor.http_auth.NonceStore]=None, require_validator_permit: bool=True, sender_crypto_types: Optional[Mapping[str, int]]=None) -> APIRouter
    async def publish_endpoint(wallet: bittensor.Wallet, *, network: str, netuid: int, ip: str, port: int) -> None
    ```
  - What changes: bittensor.axon is not in 11.3; the SDK says: "v11 has no miner/validator networking stack (axon/dendrite/synapse); publish your endpoint with the ServeAxon intent, keep your own HTTP layer, and authenticate requests with bittensor.http_auth".
- [ ] **T3** line 97 · replace the axon with the generated server
  - Code: `bt.axon.add_args(parser)`
  - Do: Replace the axon (its construction and its attach, serve, start and add_args calls) with the generated server in template/protocol_v11_server.py: build the app with create_app(...), which passes its keyword arguments to create_router: your hotkey, a function that returns the synced metagraph and your Handlers implementation; run it with an ASGI server such as uvicorn (`await uvicorn.Server(uvicorn.Config(app, host=..., port=...)).serve()` inside your event loop); and publish ip:port on chain with publish_endpoint(...), which replaces axon.serve.
  - 11.3 target: `template/protocol_v11_server.py:create_app`
    ```python
    def create_app(**kwargs) -> FastAPI
    def create_router(*, hotkey_ss58: str, get_metagraph: Callable[[], Optional[bittensor.Metagraph]], handlers: Handlers, nonce_store: Optional[bittensor.http_auth.NonceStore]=None, require_validator_permit: bool=True, sender_crypto_types: Optional[Mapping[str, int]]=None) -> APIRouter
    async def publish_endpoint(wallet: bittensor.Wallet, *, network: str, netuid: int, ip: str, port: int) -> None
    ```
  - What changes: bittensor.axon is not in 11.3; the SDK says: "v11 has no miner/validator networking stack (axon/dendrite/synapse); publish your endpoint with the ServeAxon intent, keep your own HTTP layer, and authenticate requests with bittensor.http_auth".

### `docs/stream_tutorial/miner.py`

- [ ] **T4** line 65 · replace the axon with the generated server
  - Code: `self.axon = axon or bt.axon(`
  - Do: No server was generated for StreamPrompting: serve each request from your own HTTP route (for example FastAPI) that reads the raw body and calls bittensor.http_auth.verify on it before anything else, run the app with an ASGI server such as uvicorn, and publish ip:port on chain with `await client.execute(bittensor.ServeAxon(netuid=..., ip=..., port=...), wallet)` (replaces axon.serve).
  - 11.3 target: `bittensor.ServeAxon`
    ```python
    bittensor.ServeAxon(netuid, ip, port, protocol, version)
    ```
  - What changes: bittensor.axon is not in 11.3; the SDK says: "v11 has no miner/validator networking stack (axon/dendrite/synapse); publish your endpoint with the ServeAxon intent, keep your own HTTP layer, and authenticate requests with bittensor.http_auth".

### `docs/stream_tutorial/protocol.py`

- [ ] **T5** line 12 · streaming Synapse: serve it by hand
  - Code: `class StreamPrompting(bt.StreamingSynapse):`
  - Do: StreamPrompting is a StreamingSynapse and was not scaffolded. bittensor 11.3 has no streaming axon: serve it from your own HTTP route (for example a FastAPI StreamingResponse) that reads the raw body and calls bittensor.http_auth.verify on it before anything else, like the generated routes do.
  - 11.3 target: `bittensor.http_auth.verify`
    ```python
    bittensor.http_auth.verify(headers, body, *, method, path, self_hotkey_ss58, expected_crypto_type, max_age, allowed_skew, require_receiver, nonce_store, now_ns)
    ```
  - What changes: bittensor 11.3 has no StreamingSynapse and no streaming axon.

### `neurons/miner.py`

- [ ] **T6** line 48 · port the forward function
  - Code: `async def forward(`
  - Do: Port forward into Handlers.dummy (template/protocol_v11_server.py): it receives a DummyRequest and the verified caller, and returns a DummyResponse.
  - 11.3 target: `template/protocol_v11_server.py:Handlers.dummy`
    ```python
    async def dummy(self, request: DummyRequest, caller: bittensor.http_auth.Caller) -> DummyResponse
    ```
  - What changes: bittensor 11.3 has no axon: the generated server calls Handlers.dummy with a verified DummyRequest and the caller, and sends back the DummyResponse it returns.
- [ ] **T7** line 68 · port the blacklist into check_caller
  - Code: `async def blacklist(`
  - Do: Port blacklist into check_caller (template/protocol_v11_server.py). check_caller already refuses unregistered hotkeys and, unless require_validator_permit=False, hotkeys without a validator permit; add any other rule it had (a minimum stake, an allow list).
  - 11.3 target: `template/protocol_v11_server.py:check_caller`
    ```python
    def check_caller(metagraph: Optional[bittensor.Metagraph], hotkey_ss58: str, *, require_validator_permit: bool=True) -> Optional[str]
    ```
  - What changes: bittensor 11.3 has no blacklist_fn: each generated route asks check_caller whether the verified caller may call.
- [ ] **T8** line 132 · priority function: no replacement
  - Code: `async def priority(self, synapse: template.protocol.Dummy) -> float:`
  - Do: priority has no replacement: bittensor 11.3 has no request priority queue. If it ranked callers by stake, limit concurrent requests in your server instead.
  - What changes: bittensor 11.3 has no priority_fn: the generated server does not rank requests.

### `template/base/miner.py`

- [ ] **T9** line 60 · replace the axon with the generated server
  - Code: `self.axon = bt.axon(`
  - Do: Replace the axon (its construction and its attach, serve, start and add_args calls) with the generated server in template/protocol_v11_server.py: build the app with create_app(...), which passes its keyword arguments to create_router: your hotkey, a function that returns the synced metagraph and your Handlers implementation; run it with an ASGI server such as uvicorn (`await uvicorn.Server(uvicorn.Config(app, host=..., port=...)).serve()` inside your event loop); and publish ip:port on chain with publish_endpoint(...), which replaces axon.serve.
  - 11.3 target: `template/protocol_v11_server.py:create_app`
    ```python
    def create_app(**kwargs) -> FastAPI
    def create_router(*, hotkey_ss58: str, get_metagraph: Callable[[], Optional[bittensor.Metagraph]], handlers: Handlers, nonce_store: Optional[bittensor.http_auth.NonceStore]=None, require_validator_permit: bool=True, sender_crypto_types: Optional[Mapping[str, int]]=None) -> APIRouter
    async def publish_endpoint(wallet: bittensor.Wallet, *, network: str, netuid: int, ip: str, port: int) -> None
    ```
  - What changes: bittensor.axon is not in 11.3; the SDK says: "v11 has no miner/validator networking stack (axon/dendrite/synapse); publish your endpoint with the ServeAxon intent, keep your own HTTP layer, and authenticate requests with bittensor.http_auth".

### `template/base/validator.py`

- [ ] **T10** line 95 · replace the axon with the generated server
  - Code: `self.axon = bt.axon(wallet=self.wallet, config=self.config)`
  - Do: Replace the axon (its construction and its attach, serve, start and add_args calls) with the generated server in template/protocol_v11_server.py: build the app with create_app(...), which passes its keyword arguments to create_router: your hotkey, a function that returns the synced metagraph and your Handlers implementation; run it with an ASGI server such as uvicorn (`await uvicorn.Server(uvicorn.Config(app, host=..., port=...)).serve()` inside your event loop); and publish ip:port on chain with publish_endpoint(...), which replaces axon.serve.
  - 11.3 target: `template/protocol_v11_server.py:create_app`
    ```python
    def create_app(**kwargs) -> FastAPI
    def create_router(*, hotkey_ss58: str, get_metagraph: Callable[[], Optional[bittensor.Metagraph]], handlers: Handlers, nonce_store: Optional[bittensor.http_auth.NonceStore]=None, require_validator_permit: bool=True, sender_crypto_types: Optional[Mapping[str, int]]=None) -> APIRouter
    async def publish_endpoint(wallet: bittensor.Wallet, *, network: str, netuid: int, ip: str, port: int) -> None
    ```
  - What changes: bittensor.axon is not in 11.3; the SDK says: "v11 has no miner/validator networking stack (axon/dendrite/synapse); publish your endpoint with the ServeAxon intent, keep your own HTTP layer, and authenticate requests with bittensor.http_auth".

### `template/mock.py`

- [ ] **T11** line 67 · replace the axon with the generated server
  - Code: `axons: List[bt.axon],`
  - Do: Replace the axon (its construction and its attach, serve, start and add_args calls) with the generated server in template/protocol_v11_server.py: build the app with create_app(...), which passes its keyword arguments to create_router: your hotkey, a function that returns the synced metagraph and your Handlers implementation; run it with an ASGI server such as uvicorn (`await uvicorn.Server(uvicorn.Config(app, host=..., port=...)).serve()` inside your event loop); and publish ip:port on chain with publish_endpoint(...), which replaces axon.serve.
  - 11.3 target: `template/protocol_v11_server.py:create_app`
    ```python
    def create_app(**kwargs) -> FastAPI
    def create_router(*, hotkey_ss58: str, get_metagraph: Callable[[], Optional[bittensor.Metagraph]], handlers: Handlers, nonce_store: Optional[bittensor.http_auth.NonceStore]=None, require_validator_permit: bool=True, sender_crypto_types: Optional[Mapping[str, int]]=None) -> APIRouter
    async def publish_endpoint(wallet: bittensor.Wallet, *, network: str, netuid: int, ip: str, port: int) -> None
    ```
  - What changes: bittensor.axon is not in 11.3; the SDK says: "v11 has no miner/validator networking stack (axon/dendrite/synapse); publish your endpoint with the ServeAxon intent, keep your own HTTP layer, and authenticate requests with bittensor.http_auth".

### `template/utils/config.py`

- [ ] **T12** line 258 · replace the axon with the generated server
  - Code: `bt.axon.add_args(parser)`
  - Do: Replace the axon (its construction and its attach, serve, start and add_args calls) with the generated server in template/protocol_v11_server.py: build the app with create_app(...), which passes its keyword arguments to create_router: your hotkey, a function that returns the synced metagraph and your Handlers implementation; run it with an ASGI server such as uvicorn (`await uvicorn.Server(uvicorn.Config(app, host=..., port=...)).serve()` inside your event loop); and publish ip:port on chain with publish_endpoint(...), which replaces axon.serve.
  - 11.3 target: `template/protocol_v11_server.py:create_app`
    ```python
    def create_app(**kwargs) -> FastAPI
    def create_router(*, hotkey_ss58: str, get_metagraph: Callable[[], Optional[bittensor.Metagraph]], handlers: Handlers, nonce_store: Optional[bittensor.http_auth.NonceStore]=None, require_validator_permit: bool=True, sender_crypto_types: Optional[Mapping[str, int]]=None) -> APIRouter
    async def publish_endpoint(wallet: bittensor.Wallet, *, network: str, netuid: int, ip: str, port: int) -> None
    ```
  - What changes: bittensor.axon is not in 11.3; the SDK says: "v11 has no miner/validator networking stack (axon/dendrite/synapse); publish your endpoint with the ServeAxon intent, keep your own HTTP layer, and authenticate requests with bittensor.http_auth".

## 3. Send requests with the generated client (5)

The generated query functions send each request, signed for its receiving miner: replace each dendrite call and the dendrite itself.

### `docs/stream_tutorial/client.py`

- [ ] **T13** line 40 · replace the dendrite with the generated client
  - Code: `dendrite = bt.dendrite(wallet=wallet)`
  - Do: No client was generated for StreamPrompting: sign each JSON request body with bittensor.http_auth.sign (receiver_ss58 = the receiving miner's hotkey) and POST it to the endpoint the miner published (MetagraphNeuron.axon); treat a failed or invalid answer as no answer.
  - 11.3 target: `bittensor.http_auth.sign`
    ```python
    bittensor.http_auth.sign(wallet, *, method, path, body, receiver_ss58, nonce_ns)
    ```
  - What changes: bittensor.dendrite is not in 11.3; the SDK says: "v11 has no miner/validator networking stack (axon/dendrite/synapse); publish your endpoint with the ServeAxon intent, keep your own HTTP layer, and authenticate requests with bittensor.http_auth".

### `template/api/get_query_axons.py`

- [ ] **T14** line 121 · replace the dendrite with the generated client
  - Code: `dendrite = bt.dendrite(wallet=wallet)`
  - Do: Drop the dendrite: send each request with the query_* functions in template/protocol_v11_client.py. Each signs the body for its receiving miner with bittensor.http_auth.sign and posts it to the endpoint the miner published; pass them the wallet the dendrite was built with.
  - 11.3 target: `template/protocol_v11_client.py:query_dummy`
    ```python
    async def query_dummy(wallet: bittensor.Wallet, neurons: Sequence[bittensor.MetagraphNeuron], request: DummyRequest, *, timeout: float=DEFAULT_TIMEOUT) -> list[Optional[DummyResponse]]
    ```
  - What changes: bittensor.dendrite is not in 11.3; the SDK says: "v11 has no miner/validator networking stack (axon/dendrite/synapse); publish your endpoint with the ServeAxon intent, keep your own HTTP layer, and authenticate requests with bittensor.http_auth".

### `template/base/validator.py`

- [ ] **T15** line 65 · replace the dendrite with the generated client
  - Code: `self.dendrite = bt.dendrite(wallet=self.wallet)`
  - Do: Drop the dendrite: send each request with the query_* functions in template/protocol_v11_client.py. Each signs the body for its receiving miner with bittensor.http_auth.sign and posts it to the endpoint the miner published; pass them the wallet the dendrite was built with.
  - 11.3 target: `template/protocol_v11_client.py:query_dummy`
    ```python
    async def query_dummy(wallet: bittensor.Wallet, neurons: Sequence[bittensor.MetagraphNeuron], request: DummyRequest, *, timeout: float=DEFAULT_TIMEOUT) -> list[Optional[DummyResponse]]
    ```
  - What changes: bittensor.dendrite is not in 11.3; the SDK says: "v11 has no miner/validator networking stack (axon/dendrite/synapse); publish your endpoint with the ServeAxon intent, keep your own HTTP layer, and authenticate requests with bittensor.http_auth".

### `template/mock.py`

- [ ] **T16** line 57 · replace the dendrite with the generated client
  - Code: `class MockDendrite(bt.dendrite):`
  - Do: Drop the dendrite: send each request with the query_* functions in template/protocol_v11_client.py. Each signs the body for its receiving miner with bittensor.http_auth.sign and posts it to the endpoint the miner published; pass them the wallet the dendrite was built with.
  - 11.3 target: `template/protocol_v11_client.py:query_dummy`
    ```python
    async def query_dummy(wallet: bittensor.Wallet, neurons: Sequence[bittensor.MetagraphNeuron], request: DummyRequest, *, timeout: float=DEFAULT_TIMEOUT) -> list[Optional[DummyResponse]]
    ```
  - What changes: bittensor.dendrite is not in 11.3; the SDK says: "v11 has no miner/validator networking stack (axon/dendrite/synapse); publish your endpoint with the ServeAxon intent, keep your own HTTP layer, and authenticate requests with bittensor.http_auth".

### `template/validator/forward.py`

- [ ] **T17** line 46 · replace the dendrite call
  - Code: `responses = await self.dendrite(`
  - Do: Replace this dendrite call with `await query_dummy(wallet, neurons, DummyRequest(...), timeout=12.0)` from template/protocol_v11_client.py; it returns one DummyResponse or None per neuron. The call passed deserialize=True: apply your port of Dummy.deserialize to each response.
  - 11.3 target: `template/protocol_v11_client.py:query_dummy`
    ```python
    async def query_dummy(wallet: bittensor.Wallet, neurons: Sequence[bittensor.MetagraphNeuron], request: DummyRequest, *, timeout: float=DEFAULT_TIMEOUT) -> list[Optional[DummyResponse]]
    ```
  - What changes: bittensor 11.3 has no dendrite: query_dummy signs the request body for each receiving miner and posts it.

## 4. Chain client, metagraph and wallet (63)

Port the Subtensor, metagraph, wallet and module calls to the 11.3 targets named below.

### `docs/stream_tutorial/client.py`

- [ ] **T18** line 32 · B-METAGRAPH — Metagraph constructor or attribute that 11.3 does not have
  - Code: `metagraph = bt.metagraph(`
  - Do: Change the flagged code (lines 32-34) to `subtensor.subnets.metagraph(netuid)`.
  - 11.3 target: `bittensor.Subtensor.subnets.metagraph`
    ```python
    bittensor.Subtensor.subnets.metagraph(netuid, block, *, commitments, revealed_encoding)
    ```
  - What changes: bittensor.metagraph is a module in 11.3, not a metagraph constructor. Fetch one with subtensor.subnets.metagraph(netuid).
- [ ] **T19** line 37 · B-METAGRAPH — Metagraph constructor or attribute that 11.3 does not have
  - Code: `axon = metagraph.axons[my_uid]`
  - Do: Replace `metagraph.axons` with `[n.axon for n in metagraph.neurons]`.
  - 11.3 target: `bittensor.MetagraphNeuron.axon`
    ```python
    bittensor.MetagraphNeuron.axon (attribute)
    ```
  - What changes: Metagraph.axons is not in bittensor 11.3.

### `docs/stream_tutorial/config.py`

- [ ] **T20** line 12 · B-UNKNOWN — bittensor name that 11.3 does not define
  - Code: `config.wallet.get("name", bt.defaults.wallet.name),`
  - Do: Find the 11.3 replacement for this name, unless a later 11.3 release added it.
  - What changes: bittensor.defaults is not in bittensor 11.3.16, and not in 10.5.0 either.
- [ ] **T21** line 13 · B-UNKNOWN — bittensor name that 11.3 does not define
  - Code: `config.wallet.get("hotkey", bt.defaults.wallet.hotkey),`
  - Do: Find the 11.3 replacement for this name, unless a later 11.3 release added it.
  - What changes: bittensor.defaults is not in bittensor 11.3.16, and not in 10.5.0 either.

### `docs/stream_tutorial/miner.py`

- [ ] **T22** line 38 · B-SIGNATURE — call that 11.3 would reject
  - Code: `self.wallet = wallet or bt.wallet(config=self.config)`
  - Do: Pass only the arguments the 11.3 signature accepts (listed in the finding).
  - 11.3 target: `bittensor.wallet`
    ```python
    bittensor.wallet(name, hotkey, path)
    ```
  - What changes: In 11.3 bittensor.wallet(name, hotkey, path) does not accept config=.
- [ ] **T23** line 42 · B-SIGNATURE — call that 11.3 would reject
  - Code: `self.subtensor = subtensor or bt.subtensor(config=self.config)`
  - Do: Pass only the arguments the 11.3 signature accepts (listed in the finding).
  - 11.3 target: `bittensor.subtensor`
    ```python
    bittensor.subtensor(network, *, policy, fallback_endpoints, archive_endpoints, retry_forever, substrate)
    ```
  - What changes: In 11.3 bittensor.subtensor(network, *, policy, fallback_endpoints, archive_endpoints, retry_forever, substrate) does not accept config=.
- [ ] **T24** line 45 · B-SUBTENSOR — Subtensor method or attribute that 11.3 does not have
  - Code: `f"Running miner for subnet: {self.config.netuid} on network: {self.subtensor.chain_endpoint} with config:"`
  - Do: Replace `self.subtensor.chain_endpoint` with `self.subtensor.endpoint`.
  - 11.3 target: `bittensor.Subtensor.endpoint`
    ```python
    bittensor.Subtensor.endpoint (attribute)
    ```
  - What changes: Subtensor.chain_endpoint is not in bittensor 11.3. The URL the client connects to is now endpoint; network still names the network.
- [ ] **T25** line 49 · B-SUBTENSOR — Subtensor method or attribute that 11.3 does not have
  - Code: `self.metagraph = self.subtensor.metagraph(self.config.netuid)`
  - Do: Replace `self.subtensor.metagraph(self.config.netuid)` with `self.subtensor.subnets.metagraph(self.config.netuid)`.
  - 11.3 target: `bittensor.Subtensor.subnets.metagraph`
    ```python
    bittensor.Subtensor.subnets.metagraph(netuid, block, *, commitments, revealed_encoding)
    ```
  - What changes: Subtensor.metagraph is not in bittensor 11.3. Returns an 11.3 Metagraph snapshot (hotkeys, coldkeys, neurons); `lite` and `mechid` are gone and S, I, uids, axons become per-neuron fields.
- [ ] **T26** line 149 · B-SUBTENSOR — Subtensor method or attribute that 11.3 does not have
  - Code: `if not self.subtensor.is_hotkey_registered(`
  - Do: self.subtensor.neurons.uid(netuid=self.config.netuid, … hotkey_ss58=self.wallet.hotkey.ss58_address,) is not None
  - 11.3 target: `bittensor.Subtensor.neurons.uid`
    ```python
    bittensor.Subtensor.neurons.uid(hotkey_ss58, netuid, *, block)
    ```
  - What changes: Subtensor.is_hotkey_registered is not in bittensor 11.3. With a netuid this is neurons.uid(hotkey, netuid) is not None; without one use bool(subtensor.neurons.netuids_for_hotkey(hotkey)).
- [ ] **T27** line 173 · A-BLOCK — subtensor.get_current_block(): a property now
  - Code: `self.last_epoch_block = self.subtensor.get_current_block()`
  - Do: By hand: `python3 -m auditor migrate apply work --write` leaves this one (the object is known only by its name; check that it is a blocking Subtensor, then read .block). Then replace `self.subtensor.get_current_block()` with `self.subtensor.block`.
  - 11.3 target: `bittensor.Subtensor.block`
    ```python
    bittensor.Subtensor.block (property)
    ```
  - What changes: Subtensor.get_current_block() is not in 11.3; the current block is the property Subtensor.block.
- [ ] **T28** line 184 · A-BLOCK — subtensor.get_current_block(): a property now
  - Code: `current_block = self.subtensor.get_current_block()`
  - Do: By hand: `python3 -m auditor migrate apply work --write` leaves this one (the object is known only by its name; check that it is a blocking Subtensor, then read .block). Then replace `self.subtensor.get_current_block()` with `self.subtensor.block`.
  - 11.3 target: `bittensor.Subtensor.block`
    ```python
    bittensor.Subtensor.block (property)
    ```
  - What changes: Subtensor.get_current_block() is not in 11.3; the current block is the property Subtensor.block.
- [ ] **T29** line 191 · A-BLOCK — subtensor.get_current_block(): a property now
  - Code: `current_block = self.subtensor.get_current_block()`
  - Do: By hand: `python3 -m auditor migrate apply work --write` leaves this one (the object is known only by its name; check that it is a blocking Subtensor, then read .block). Then replace `self.subtensor.get_current_block()` with `self.subtensor.block`.
  - 11.3 target: `bittensor.Subtensor.block`
    ```python
    bittensor.Subtensor.block (property)
    ```
  - What changes: Subtensor.get_current_block() is not in 11.3; the current block is the property Subtensor.block.
- [ ] **T30** line 198 · A-BLOCK — subtensor.get_current_block(): a property now
  - Code: `self.last_epoch_block = self.subtensor.get_current_block()`
  - Do: By hand: `python3 -m auditor migrate apply work --write` leaves this one (the object is known only by its name; check that it is a blocking Subtensor, then read .block). Then replace `self.subtensor.get_current_block()` with `self.subtensor.block`.
  - 11.3 target: `bittensor.Subtensor.block`
    ```python
    bittensor.Subtensor.block (property)
    ```
  - What changes: Subtensor.get_current_block() is not in 11.3; the current block is the property Subtensor.block.
- [ ] **T31** line 200 · B-SUBTENSOR — Subtensor method or attribute that 11.3 does not have
  - Code: `metagraph = self.subtensor.metagraph(`
  - Do: use bittensor.Subtensor.subnets.metagraph
  - 11.3 target: `bittensor.Subtensor.subnets.metagraph`
    ```python
    bittensor.Subtensor.subnets.metagraph(netuid, block, *, commitments, revealed_encoding)
    ```
  - What changes: Subtensor.metagraph is not in bittensor 11.3. Returns an 11.3 Metagraph snapshot (hotkeys, coldkeys, neurons); `lite` and `mechid` are gone and S, I, uids, axons become per-neuron fields. In 11.3 bittensor.Subtensor.subnets.metagraph(netuid, block, *, commitments, revealed_encoding) does not accept lite=.
- [ ] **T32** line 207 · B-METAGRAPH — Metagraph constructor or attribute that 11.3 does not have
  - Code: `f"Block:{metagraph.block.item()} | "`
  - Do: Replace `metagraph.block.item()` with `metagraph.block`.
  - 11.3 target: `bittensor.Metagraph.block`
    ```python
    bittensor.Metagraph.block (attribute)
    ```
  - What changes: Metagraph.block is a plain int in 11.3, so .item() fails.
- [ ] **T33** line 208 · B-METAGRAPH — Metagraph constructor or attribute that 11.3 does not have
  - Code: `f"Stake:{metagraph.S[self.my_subnet_uid]} | "`
  - Do: Replace `metagraph.S` with `[n.total_stake for n in metagraph.neurons]`.
  - 11.3 target: `bittensor.MetagraphNeuron.total_stake`
    ```python
    bittensor.MetagraphNeuron.total_stake (attribute)
    ```
  - What changes: Metagraph.S is not in bittensor 11.3.
- [ ] **T34** line 211 · B-METAGRAPH — Metagraph constructor or attribute that 11.3 does not have
  - Code: `f"Consensus:{metagraph.C[self.my_subnet_uid] } | "`
  - Do: Replace `metagraph.C` with `[n.consensus for n in metagraph.neurons]`.
  - 11.3 target: `bittensor.MetagraphNeuron.consensus`
    ```python
    bittensor.MetagraphNeuron.consensus (attribute)
    ```
  - What changes: Metagraph.C is not in bittensor 11.3.
- [ ] **T35** line 212 · B-METAGRAPH — Metagraph constructor or attribute that 11.3 does not have
  - Code: `f"Incentive:{metagraph.I[self.my_subnet_uid]} | "`
  - Do: Replace `metagraph.I` with `[n.incentive for n in metagraph.neurons]`.
  - 11.3 target: `bittensor.MetagraphNeuron.incentive`
    ```python
    bittensor.MetagraphNeuron.incentive (attribute)
    ```
  - What changes: Metagraph.I is not in bittensor 11.3.
- [ ] **T36** line 213 · B-METAGRAPH — Metagraph constructor or attribute that 11.3 does not have
  - Code: `f"Emission:{metagraph.E[self.my_subnet_uid]}"`
  - Do: Replace `metagraph.E` with `[n.emission for n in metagraph.neurons]`.
  - 11.3 target: `bittensor.MetagraphNeuron.emission`
    ```python
    bittensor.MetagraphNeuron.emission (attribute)
    ```
  - What changes: Metagraph.E is not in bittensor 11.3.

### `neurons/miner.py`

- [ ] **T37** line 121 · B-METAGRAPH — Metagraph constructor or attribute that 11.3 does not have
  - Code: `if not self.metagraph.validator_permit[uid]:`
  - Do: Replace `self.metagraph.validator_permit` with `[n.validator_permit for n in self.metagraph.neurons]`.
  - 11.3 target: `bittensor.MetagraphNeuron.validator_permit`
    ```python
    bittensor.MetagraphNeuron.validator_permit (attribute)
    ```
  - What changes: Metagraph.validator_permit is not in bittensor 11.3.
- [ ] **T38** line 163 · B-METAGRAPH — Metagraph constructor or attribute that 11.3 does not have
  - Code: `self.metagraph.S[caller_uid]`
  - Do: Replace `self.metagraph.S` with `[n.total_stake for n in self.metagraph.neurons]`.
  - 11.3 target: `bittensor.MetagraphNeuron.total_stake`
    ```python
    bittensor.MetagraphNeuron.total_stake (attribute)
    ```
  - What changes: Metagraph.S is not in bittensor 11.3.

### `template/api/dummy.py`

- [ ] **T39** line 23 · B-UNKNOWN — bittensor name that 11.3 does not define
  - Code: `from bittensor.subnets import SubnetsAPI`
  - Do: Find the 11.3 replacement for this name, unless a later 11.3 release added it.
  - What changes: bittensor.subnets is not in bittensor 11.3.16, and not in 10.5.0 either.
- [ ] **T40** line 26 · B-UNKNOWN — bittensor name that 11.3 does not define
  - Code: `class DummyAPI(SubnetsAPI):`
  - Do: Find the 11.3 replacement for this name, unless a later 11.3 release added it.
  - What changes: bittensor.subnets is not in bittensor 11.3.16, and not in 10.5.0 either.

### `template/api/get_query_axons.py`

- [ ] **T41** line 42 · B-METAGRAPH — Metagraph constructor or attribute that 11.3 does not have
  - Code: `axons = [metagraph.axons[uid] for uid in uids]`
  - Do: Replace `metagraph.axons` with `[n.axon for n in metagraph.neurons]`.
  - 11.3 target: `bittensor.MetagraphNeuron.axon`
    ```python
    bittensor.MetagraphNeuron.axon (attribute)
    ```
  - What changes: Metagraph.axons is not in bittensor 11.3.
- [ ] **T42** line 87 · B-METAGRAPH — Metagraph constructor or attribute that 11.3 does not have
  - Code: `for uid in metagraph.uids`
  - Do: Replace `metagraph.uids` with `[n.uid for n in metagraph.neurons]`.
  - 11.3 target: `bittensor.MetagraphNeuron.uid`
    ```python
    bittensor.MetagraphNeuron.uid (attribute)
    ```
  - What changes: Metagraph.uids is not in bittensor 11.3.
- [ ] **T43** line 88 · B-METAGRAPH — Metagraph constructor or attribute that 11.3 does not have
  - Code: `if metagraph.validator_trust[uid] > 0`
  - Do: [v / 65535 for v in subtensor.query(bittensor.storage.SubtensorModule.ValidatorTrust, [metagraph.netuid], block=metagraph.block)] (the 11.3 metagraph leaves it out)
  - 11.3 target: `bittensor.storage.SubtensorModule.ValidatorTrust`
    ```python
    bittensor.storage.SubtensorModule.ValidatorTrust (attribute)
    ```
  - What changes: Metagraph.validator_trust is not in bittensor 11.3.
- [ ] **T44** line 90 · B-METAGRAPH — Metagraph constructor or attribute that 11.3 does not have
  - Code: `top_uids = np.where(metagraph.S > np.quantile(metagraph.S, 1 - n))[`
  - Do: Replace `metagraph.S` with `[n.total_stake for n in metagraph.neurons]`.
  - 11.3 target: `bittensor.MetagraphNeuron.total_stake`
    ```python
    bittensor.MetagraphNeuron.total_stake (attribute)
    ```
  - What changes: Metagraph.S is not in bittensor 11.3.
- [ ] **T45** line 90 · B-METAGRAPH — Metagraph constructor or attribute that 11.3 does not have
  - Code: `top_uids = np.where(metagraph.S > np.quantile(metagraph.S, 1 - n))[`
  - Do: Replace `metagraph.S` with `[n.total_stake for n in metagraph.neurons]`.
  - 11.3 target: `bittensor.MetagraphNeuron.total_stake`
    ```python
    bittensor.MetagraphNeuron.total_stake (attribute)
    ```
  - What changes: Metagraph.S is not in bittensor 11.3.
- [ ] **T46** line 124 · B-METAGRAPH — Metagraph constructor or attribute that 11.3 does not have
  - Code: `metagraph = bt.metagraph(netuid=21)`
  - Do: Replace `bt.metagraph(netuid=21)` with `subtensor.subnets.metagraph(21)`, where `subtensor` is your bittensor 11 client (a bittensor.Subtensor).
  - 11.3 target: `bittensor.Subtensor.subnets.metagraph`
    ```python
    bittensor.Subtensor.subnets.metagraph(netuid, block, *, commitments, revealed_encoding)
    ```
  - What changes: bittensor.metagraph is a module in 11.3, not a metagraph constructor. Fetch one with subtensor.subnets.metagraph(netuid).
- [ ] **T47** line 132 · B-METAGRAPH — Metagraph constructor or attribute that 11.3 does not have
  - Code: `return [metagraph.axons[uid] for uid in query_uids]`
  - Do: Replace `metagraph.axons` with `[n.axon for n in metagraph.neurons]`.
  - 11.3 target: `bittensor.MetagraphNeuron.axon`
    ```python
    bittensor.MetagraphNeuron.axon (attribute)
    ```
  - What changes: Metagraph.axons is not in bittensor 11.3.

### `template/base/miner.py`

- [ ] **T48** line 122 · B-METAGRAPH — Metagraph constructor or attribute that 11.3 does not have
  - Code: `self.block - self.metagraph.last_update[self.uid]`
  - Do: Replace `self.metagraph.last_update` with `[n.last_update for n in self.metagraph.neurons]`.
  - 11.3 target: `bittensor.MetagraphNeuron.last_update`
    ```python
    bittensor.MetagraphNeuron.last_update (attribute)
    ```
  - What changes: Metagraph.last_update is not in bittensor 11.3.
- [ ] **T49** line 199 · B-METAGRAPH — Metagraph constructor or attribute that 11.3 does not have
  - Code: `self.metagraph.sync(subtensor=self.subtensor)`
  - Do: Replace `self.metagraph.sync(subtensor=self.subtensor)` with `self.metagraph = self.subtensor.subnets.metagraph(self.metagraph.netuid)`.
  - 11.3 target: `bittensor.Subtensor.subnets.metagraph`
    ```python
    bittensor.Subtensor.subnets.metagraph(netuid, block, *, commitments, revealed_encoding)
    ```
  - What changes: Metagraph.sync is not in bittensor 11.3.

### `template/base/neuron.py`

- [ ] **T50** line 86 · B-UNKNOWN — bittensor name that 11.3 does not define
  - Code: `self.wallet = bt.MockWallet(config=self.config)`
  - Do: Find the 11.3 replacement for this name, unless a later 11.3 release added it.
  - What changes: bittensor.MockWallet is not in bittensor 11.3.16, and not in 10.5.0 either.
- [ ] **T51** line 94 · B-SIGNATURE — call that 11.3 would reject
  - Code: `self.wallet = bt.wallet(config=self.config)`
  - Do: Pass only the arguments the 11.3 signature accepts (listed in the finding).
  - 11.3 target: `bittensor.wallet`
    ```python
    bittensor.wallet(name, hotkey, path)
    ```
  - What changes: In 11.3 bittensor.wallet(name, hotkey, path) does not accept config=.
- [ ] **T52** line 95 · B-SIGNATURE — call that 11.3 would reject
  - Code: `self.subtensor = bt.subtensor(config=self.config)`
  - Do: Pass only the arguments the 11.3 signature accepts (listed in the finding).
  - 11.3 target: `bittensor.subtensor`
    ```python
    bittensor.subtensor(network, *, policy, fallback_endpoints, archive_endpoints, retry_forever, substrate)
    ```
  - What changes: In 11.3 bittensor.subtensor(network, *, policy, fallback_endpoints, archive_endpoints, retry_forever, substrate) does not accept config=.
- [ ] **T53** line 96 · B-SUBTENSOR — Subtensor method or attribute that 11.3 does not have
  - Code: `self.metagraph = self.subtensor.metagraph(self.config.netuid)`
  - Do: Replace `self.subtensor.metagraph(self.config.netuid)` with `self.subtensor.subnets.metagraph(self.config.netuid)`.
  - 11.3 target: `bittensor.Subtensor.subnets.metagraph`
    ```python
    bittensor.Subtensor.subnets.metagraph(netuid, block, *, commitments, revealed_encoding)
    ```
  - What changes: Subtensor.metagraph is not in bittensor 11.3. Returns an 11.3 Metagraph snapshot (hotkeys, coldkeys, neurons); `lite` and `mechid` are gone and S, I, uids, axons become per-neuron fields.
- [ ] **T54** line 110 · B-SUBTENSOR — Subtensor method or attribute that 11.3 does not have
  - Code: `f"Running neuron on subnet: {self.config.netuid} with uid {self.uid} using network: {self.subtensor.chain_endpoint}"`
  - Do: Replace `self.subtensor.chain_endpoint` with `self.subtensor.endpoint`.
  - 11.3 target: `bittensor.Subtensor.endpoint`
    ```python
    bittensor.Subtensor.endpoint (attribute)
    ```
  - What changes: Subtensor.chain_endpoint is not in bittensor 11.3. The URL the client connects to is now endpoint; network still names the network.
- [ ] **T55** line 140 · B-SUBTENSOR — Subtensor method or attribute that 11.3 does not have
  - Code: `if not self.subtensor.is_hotkey_registered(`
  - Do: self.subtensor.neurons.uid(netuid=self.config.netuid, … hotkey_ss58=self.wallet.hotkey.ss58_address,) is not None
  - 11.3 target: `bittensor.Subtensor.neurons.uid`
    ```python
    bittensor.Subtensor.neurons.uid(hotkey_ss58, netuid, *, block)
    ```
  - What changes: Subtensor.is_hotkey_registered is not in bittensor 11.3. With a netuid this is neurons.uid(hotkey, netuid) is not None; without one use bool(subtensor.neurons.netuids_for_hotkey(hotkey)).
- [ ] **T56** line 155 · B-METAGRAPH — Metagraph constructor or attribute that 11.3 does not have
  - Code: `self.block - self.metagraph.last_update[self.uid]`
  - Do: Replace `self.metagraph.last_update` with `[n.last_update for n in self.metagraph.neurons]`.
  - 11.3 target: `bittensor.MetagraphNeuron.last_update`
    ```python
    bittensor.MetagraphNeuron.last_update (attribute)
    ```
  - What changes: Metagraph.last_update is not in bittensor 11.3.
- [ ] **T57** line 169 · B-METAGRAPH — Metagraph constructor or attribute that 11.3 does not have
  - Code: `(self.block - self.metagraph.last_update[self.uid])`
  - Do: Replace `self.metagraph.last_update` with `[n.last_update for n in self.metagraph.neurons]`.
  - 11.3 target: `bittensor.MetagraphNeuron.last_update`
    ```python
    bittensor.MetagraphNeuron.last_update (attribute)
    ```
  - What changes: Metagraph.last_update is not in bittensor 11.3.

### `template/base/utils/weight_utils.py`

- [ ] **T58** line 163 · B-SUBTENSOR — Subtensor method or attribute that 11.3 does not have
  - Code: `metagraph = subtensor.metagraph(netuid)`
  - Do: Replace `subtensor.metagraph(netuid)` with `subtensor.subnets.metagraph(netuid)`.
  - 11.3 target: `bittensor.Subtensor.subnets.metagraph`
    ```python
    bittensor.Subtensor.subnets.metagraph(netuid, block, *, commitments, revealed_encoding)
    ```
  - What changes: Subtensor.metagraph is not in bittensor 11.3. Returns an 11.3 Metagraph snapshot (hotkeys, coldkeys, neurons); `lite` and `mechid` are gone and S, I, uids, axons become per-neuron fields.
- [ ] **T59** line 172 · B-SUBTENSOR — Subtensor method or attribute that 11.3 does not have
  - Code: `min_allowed_weights = subtensor.min_allowed_weights(netuid=netuid)`
  - Do: Replace `subtensor.min_allowed_weights(netuid=netuid)` with `subtensor.hyperparameters.min_allowed_weights(netuid=netuid)`.
  - 11.3 target: `bittensor.Subtensor.hyperparameters.min_allowed_weights`
    ```python
    bittensor.Subtensor.hyperparameters.min_allowed_weights(netuid, *, block)
    ```
  - What changes: Subtensor.min_allowed_weights is not in bittensor 11.3. Same value; block is keyword-only.
- [ ] **T60** line 173 · B-SUBTENSOR — Subtensor method or attribute that 11.3 does not have
  - Code: `max_weight_limit = subtensor.max_weight_limit(netuid=netuid)`
  - Do: Replace `subtensor.max_weight_limit(netuid=netuid)` with `subtensor.hyperparameters.max_weight_limit(netuid=netuid) / 65535`.
  - 11.3 target: `bittensor.Subtensor.hyperparameters.max_weight_limit`
    ```python
    bittensor.Subtensor.hyperparameters.max_weight_limit(netuid, *, block)
    ```
  - What changes: Subtensor.max_weight_limit is not in bittensor 11.3. 11.3 returns the raw u16 limit (0 to 65535); dividing by 65535 gives the fraction 10.x returned. block is keyword-only.
- [ ] **T61** line 183 · B-METAGRAPH — Metagraph constructor or attribute that 11.3 does not have
  - Code: `if non_zero_weights.size == 0 or metagraph.n < min_allowed_weights:`
  - Do: Replace `metagraph.n` with `metagraph.num_uids`.
  - 11.3 target: `bittensor.Metagraph.num_uids`
    ```python
    bittensor.Metagraph.num_uids (attribute)
    ```
  - What changes: Metagraph.n is not in bittensor 11.3.
- [ ] **T62** line 185 · B-METAGRAPH — Metagraph constructor or attribute that 11.3 does not have
  - Code: `final_weights = np.ones(metagraph.n) / metagraph.n`
  - Do: Replace `metagraph.n` with `metagraph.num_uids`.
  - 11.3 target: `bittensor.Metagraph.num_uids`
    ```python
    bittensor.Metagraph.num_uids (attribute)
    ```
  - What changes: Metagraph.n is not in bittensor 11.3.
- [ ] **T63** line 185 · B-METAGRAPH — Metagraph constructor or attribute that 11.3 does not have
  - Code: `final_weights = np.ones(metagraph.n) / metagraph.n`
  - Do: Replace `metagraph.n` with `metagraph.num_uids`.
  - 11.3 target: `bittensor.Metagraph.num_uids`
    ```python
    bittensor.Metagraph.num_uids (attribute)
    ```
  - What changes: Metagraph.n is not in bittensor 11.3.
- [ ] **T64** line 194 · B-METAGRAPH — Metagraph constructor or attribute that 11.3 does not have
  - Code: `np.ones(metagraph.n) * 1e-5`
  - Do: Replace `metagraph.n` with `metagraph.num_uids`.
  - 11.3 target: `bittensor.Metagraph.num_uids`
    ```python
    bittensor.Metagraph.num_uids (attribute)
    ```
  - What changes: Metagraph.n is not in bittensor 11.3.

### `template/base/validator.py`

- [ ] **T65** line 70 · B-METAGRAPH — Metagraph constructor or attribute that 11.3 does not have
  - Code: `self.scores = np.zeros(self.metagraph.n, dtype=np.float32)`
  - Do: Replace `self.metagraph.n` with `self.metagraph.num_uids`.
  - 11.3 target: `bittensor.Metagraph.num_uids`
    ```python
    bittensor.Metagraph.num_uids (attribute)
    ```
  - What changes: Metagraph.n is not in bittensor 11.3.
- [ ] **T66** line 98 · B-SUBTENSOR — Subtensor method or attribute that 11.3 does not have
  - Code: `self.subtensor.serve_axon(`
  - Do: use bittensor.ServeAxon
  - 11.3 target: `bittensor.ServeAxon`
    ```python
    bittensor.ServeAxon(netuid, ip, port, protocol, version)
    ```
  - What changes: Subtensor.serve_axon is not in bittensor 11.3. subtensor.execute(bittensor.ServeAxon(netuid=netuid, ip=ip, port=port), wallet) with the axon's external ip and port: there is no Axon argument, and a TLS certificate goes through bittensor.ServeAxonTls. execute() returns an ExtrinsicResult where 10.x returned an ExtrinsicResponse, and wait_for_inclusion, wait_for_finalization and period move to execute().
- [ ] **T67** line 249 · B-METAGRAPH — Metagraph constructor or attribute that 11.3 does not have
  - Code: `bt.logging.debug("raw_weight_uids", str(self.metagraph.uids.tolist()))`
  - Do: Replace `self.metagraph.uids` with `[n.uid for n in self.metagraph.neurons]`.
  - 11.3 target: `bittensor.MetagraphNeuron.uid`
    ```python
    bittensor.MetagraphNeuron.uid (attribute)
    ```
  - What changes: Metagraph.uids is not in bittensor 11.3.
- [ ] **T68** line 255 · B-METAGRAPH — Metagraph constructor or attribute that 11.3 does not have
  - Code: `uids=self.metagraph.uids,`
  - Do: Replace `self.metagraph.uids` with `[n.uid for n in self.metagraph.neurons]`.
  - 11.3 target: `bittensor.MetagraphNeuron.uid`
    ```python
    bittensor.MetagraphNeuron.uid (attribute)
    ```
  - What changes: Metagraph.uids is not in bittensor 11.3.
- [ ] **T69** line 275 · B-SUBTENSOR — Subtensor method or attribute that 11.3 does not have
  - Code: `result, msg = self.subtensor.set_weights(`
  - Do: use bittensor.SetWeights
  - 11.3 target: `bittensor.SetWeights`
    ```python
    bittensor.SetWeights(netuid, uids, weights, mechid, version_key, for_hotkey, raw_u16)
    ```
  - What changes: Subtensor.set_weights is not in bittensor 11.3. Run the intent on this client: subtensor.execute(bittensor.SetWeights(netuid=netuid, uids=uids, weights=weights, mechid=mechid), wallet), or pass weights as a {uid: weight} mapping. wait_for_inclusion, wait_for_finalization and period move to execute(); it returns an ExtrinsicResult (check .success or call .raise_for_failure()) instead of (success, message). version_key now defaults to 0, not the SDK version: pass the subnet's key if it enforces one. bittensor.set_weights(...) is no drop-in: it connects to its own network argument (finney by default), not to this client.
- [ ] **T70** line 297 · B-METAGRAPH — Metagraph constructor or attribute that 11.3 does not have
  - Code: `self.metagraph.sync(subtensor=self.subtensor)`
  - Do: Replace `self.metagraph.sync(subtensor=self.subtensor)` with `self.metagraph = self.subtensor.subnets.metagraph(self.metagraph.netuid)`.
  - 11.3 target: `bittensor.Subtensor.subnets.metagraph`
    ```python
    bittensor.Subtensor.subnets.metagraph(netuid, block, *, commitments, revealed_encoding)
    ```
  - What changes: Metagraph.sync is not in bittensor 11.3.
- [ ] **T71** line 300 · B-METAGRAPH — Metagraph constructor or attribute that 11.3 does not have
  - Code: `if previous_metagraph.axons == self.metagraph.axons:`
  - Do: Replace `self.metagraph.axons` with `[n.axon for n in self.metagraph.neurons]`.
  - 11.3 target: `bittensor.MetagraphNeuron.axon`
    ```python
    bittensor.MetagraphNeuron.axon (attribute)
    ```
  - What changes: Metagraph.axons is not in bittensor 11.3.
- [ ] **T72** line 313 · B-METAGRAPH — Metagraph constructor or attribute that 11.3 does not have
  - Code: `if len(self.scores) != int(self.metagraph.n):`
  - Do: Replace `self.metagraph.n` with `self.metagraph.num_uids`.
  - 11.3 target: `bittensor.Metagraph.num_uids`
    ```python
    bittensor.Metagraph.num_uids (attribute)
    ```
  - What changes: Metagraph.n is not in bittensor 11.3.
- [ ] **T73** line 314 · B-METAGRAPH — Metagraph constructor or attribute that 11.3 does not have
  - Code: `new_scores = np.zeros((self.metagraph.n), dtype=self.scores.dtype)`
  - Do: Replace `self.metagraph.n` with `self.metagraph.num_uids`.
  - 11.3 target: `bittensor.Metagraph.num_uids`
    ```python
    bittensor.Metagraph.num_uids (attribute)
    ```
  - What changes: Metagraph.n is not in bittensor 11.3.
- [ ] **T74** line 315 · B-METAGRAPH — Metagraph constructor or attribute that 11.3 does not have
  - Code: `copy_len = min(len(self.scores), int(self.metagraph.n))`
  - Do: Replace `self.metagraph.n` with `self.metagraph.num_uids`.
  - 11.3 target: `bittensor.Metagraph.num_uids`
    ```python
    bittensor.Metagraph.num_uids (attribute)
    ```
  - What changes: Metagraph.n is not in bittensor 11.3.

### `template/utils/misc.py`

- [ ] **T75** line 112 · A-BLOCK — subtensor.get_current_block(): a property now
  - Code: `return self.subtensor.get_current_block()`
  - Do: By hand: `python3 -m auditor migrate apply work --write` leaves this one (the object is known only by its name; check that it is a blocking Subtensor, then read .block). Then replace `self.subtensor.get_current_block()` with `self.subtensor.block`.
  - 11.3 target: `bittensor.Subtensor.block`
    ```python
    bittensor.Subtensor.block (property)
    ```
  - What changes: Subtensor.get_current_block() is not in 11.3; the current block is the property Subtensor.block.

### `template/utils/uids.py`

- [ ] **T76** line 19 · B-METAGRAPH — Metagraph constructor or attribute that 11.3 does not have
  - Code: `if not metagraph.axons[uid].is_serving:`
  - Do: Replace `metagraph.axons` with `[n.axon for n in metagraph.neurons]`.
  - 11.3 target: `bittensor.MetagraphNeuron.axon`
    ```python
    bittensor.MetagraphNeuron.axon (attribute)
    ```
  - What changes: Metagraph.axons is not in bittensor 11.3.
- [ ] **T77** line 22 · B-METAGRAPH — Metagraph constructor or attribute that 11.3 does not have
  - Code: `if metagraph.validator_permit[uid]:`
  - Do: Replace `metagraph.validator_permit` with `[n.validator_permit for n in metagraph.neurons]`.
  - 11.3 target: `bittensor.MetagraphNeuron.validator_permit`
    ```python
    bittensor.MetagraphNeuron.validator_permit (attribute)
    ```
  - What changes: Metagraph.validator_permit is not in bittensor 11.3.
- [ ] **T78** line 23 · B-METAGRAPH — Metagraph constructor or attribute that 11.3 does not have
  - Code: `if metagraph.S[uid] > vpermit_tao_limit:`
  - Do: Replace `metagraph.S` with `[n.total_stake for n in metagraph.neurons]`.
  - 11.3 target: `bittensor.MetagraphNeuron.total_stake`
    ```python
    bittensor.MetagraphNeuron.total_stake (attribute)
    ```
  - What changes: Metagraph.S is not in bittensor 11.3.
- [ ] **T79** line 42 · B-METAGRAPH — Metagraph constructor or attribute that 11.3 does not have
  - Code: `for uid in range(self.metagraph.n.item()):`
  - Do: Replace `self.metagraph.n` with `self.metagraph.num_uids`.
  - 11.3 target: `bittensor.Metagraph.num_uids`
    ```python
    bittensor.Metagraph.num_uids (attribute)
    ```
  - What changes: Metagraph.n is not in bittensor 11.3.

### `template/validator/forward.py`

- [ ] **T80** line 48 · B-METAGRAPH — Metagraph constructor or attribute that 11.3 does not have
  - Code: `axons=[self.metagraph.axons[uid] for uid in miner_uids],`
  - Do: Replace `self.metagraph.axons` with `[n.axon for n in self.metagraph.neurons]`.
  - 11.3 target: `bittensor.MetagraphNeuron.axon`
    ```python
    bittensor.MetagraphNeuron.axon (attribute)
    ```
  - What changes: Metagraph.axons is not in bittensor 11.3.

## 5. Command-line configuration (7)

bittensor 11.3 parses no command line: keep each flag with argparse (or your own settings) and pass the values to bittensor.Subtensor and bittensor.Wallet.

### `docs/stream_tutorial/config.py`

- [ ] **T81** line 88 · C-CONFIG — bittensor argparse configuration
  - Code: `bt.subtensor.add_args(parser)`
  - Do: 11.3 does not parse command-line arguments: use argparse (or your own settings) and pass values to bittensor.Subtensor and bittensor.Wallet directly.
  - What changes: bittensor.subtensor.add_args is bittensor's argparse integration, which 11.3 removed.
- [ ] **T82** line 94 · C-CONFIG — bittensor argparse configuration
  - Code: `bt.wallet.add_args(parser)`
  - Do: 11.3 does not parse command-line arguments: use argparse (or your own settings) and pass values to bittensor.Subtensor and bittensor.Wallet directly.
  - What changes: bittensor.wallet.add_args is bittensor's argparse integration, which 11.3 removed.
- [ ] **T83** line 101 · C-CONFIG — bittensor argparse configuration
  - Code: `config = bt.config(parser)`
  - Do: 11.3 does not parse command-line arguments: use argparse (or your own settings) and pass values to bittensor.Subtensor and bittensor.Wallet directly.
  - What changes: bittensor.config is a module in 11.3 and cannot build an argparse config; the SDK says of Config: "removed — the SDK no longer parses CLI args; pass arguments directly".

### `docs/stream_tutorial/miner.py`

- [ ] **T84** line 289 · C-CONFIG — bittensor argparse configuration
  - Code: `return bt.config(parser)`
  - Do: 11.3 does not parse command-line arguments: use argparse (or your own settings) and pass values to bittensor.Subtensor and bittensor.Wallet directly.
  - What changes: bittensor.config is a module in 11.3 and cannot build an argparse config; the SDK says of Config: "removed — the SDK no longer parses CLI args; pass arguments directly".

### `template/utils/config.py`

- [ ] **T85** line 255 · C-CONFIG — bittensor argparse configuration
  - Code: `bt.wallet.add_args(parser)`
  - Do: 11.3 does not parse command-line arguments: use argparse (or your own settings) and pass values to bittensor.Subtensor and bittensor.Wallet directly.
  - What changes: bittensor.wallet.add_args is bittensor's argparse integration, which 11.3 removed.
- [ ] **T86** line 256 · C-CONFIG — bittensor argparse configuration
  - Code: `bt.subtensor.add_args(parser)`
  - Do: 11.3 does not parse command-line arguments: use argparse (or your own settings) and pass values to bittensor.Subtensor and bittensor.Wallet directly.
  - What changes: bittensor.subtensor.add_args is bittensor's argparse integration, which 11.3 removed.
- [ ] **T87** line 260 · C-CONFIG — bittensor argparse configuration
  - Code: `return bt.config(parser)`
  - Do: 11.3 does not parse command-line arguments: use argparse (or your own settings) and pass values to bittensor.Subtensor and bittensor.Wallet directly.
  - What changes: bittensor.config is a module in 11.3 and cannot build an argparse config; the SDK says of Config: "removed — the SDK no longer parses CLI args; pass arguments directly".

## 6. Logging (32)

Log through the standard library: a module logger in each file, logging configured where the program starts.

### `docs/stream_tutorial/config.py`

- [ ] **T88** line 8 · B-LOG-CONFIG — bittensor logging configuration
  - Code: `bt.logging.check_config(config)`
  - Do: Configure the standard library instead: logging.basicConfig(level=...) for your own code and logging.getLogger('bittensor').setLevel(...) for the SDK's logs.
  - What changes: bittensor.logging is not in 11.3; the SDK says: "use the standard `logging` module; the SDK logs under the 'bittensor' logger namespace".
- [ ] **T89** line 91 · B-LOG-CONFIG — bittensor logging configuration
  - Code: `bt.logging.add_args(parser)`
  - Do: Configure the standard library instead: logging.basicConfig(level=...) for your own code and logging.getLogger('bittensor').setLevel(...) for the SDK's logs.
  - What changes: bittensor.logging is not in 11.3; the SDK says: "use the standard `logging` module; the SDK logs under the 'bittensor' logger namespace".

### `docs/stream_tutorial/miner.py`

- [ ] **T90** line 35 · B-LOG-CONFIG — bittensor logging configuration
  - Code: `bt.logging.set_config(config=self.config.logging)`
  - Do: Configure the standard library instead: logging.basicConfig(level=...) for your own code and logging.getLogger('bittensor').setLevel(...) for the SDK's logs.
  - What changes: bittensor.logging is not in 11.3; the SDK says: "use the standard `logging` module; the SDK logs under the 'bittensor' logger namespace".

### `neurons/miner.py`

- [ ] **T91** line 1 · configure logging where the program starts
  - Do: Configure logging where the miner and validator start, e.g. logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"). The rewritten calls log through the standard library, which shows nothing below WARNING until it is configured; bittensor 10 showed INFO and DEBUG once switched on.
  - What changes: The code before the migration logged through bt.logging, which showed INFO and DEBUG once switched on. The standard library shows nothing below WARNING until logging is configured where the program starts.

### `neurons/validator.py`

- [ ] **T92** line 1 · configure logging where the program starts
  - Do: Configure logging where the miner and validator start, e.g. logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"). The rewritten calls log through the standard library, which shows nothing below WARNING until it is configured; bittensor 10 showed INFO and DEBUG once switched on.
  - What changes: The code before the migration logged through bt.logging, which showed INFO and DEBUG once switched on. The standard library shows nothing below WARNING until logging is configured where the program starts.

### `template/base/neuron.py`

- [ ] **T93** line 72 · B-LOG-CONFIG — bittensor logging configuration
  - Code: `bt.logging.set_config(config=self.config.logging)`
  - Do: Configure the standard library instead: logging.basicConfig(level=...) for your own code and logging.getLogger('bittensor').setLevel(...) for the SDK's logs.
  - What changes: bittensor.logging is not in 11.3; the SDK says: "use the standard `logging` module; the SDK logs under the 'bittensor' logger namespace".

### `template/base/utils/weight_utils.py`

- [ ] **T94** line 156 · B-LOG-ARGS — bittensor logging call with prefix, suffix or extra arguments
  - Code: `bittensor.logging.debug("weights", weights)`
  - Do: bt.logging joined its 2nd and 3rd arguments as prefix - message - suffix; the standard library reads extra arguments as %-format values. Build the string yourself, e.g. logger.info(f"{prefix} - {message}").
  - What changes: bittensor.logging is not in 11.3; the SDK says: "use the standard `logging` module; the SDK logs under the 'bittensor' logger namespace". This call does not pass exactly one message, or passes bt.logging-only arguments such as prefix or suffix.
- [ ] **T95** line 157 · B-LOG-ARGS — bittensor logging call with prefix, suffix or extra arguments
  - Code: `bittensor.logging.debug("netuid", netuid)`
  - Do: bt.logging joined its 2nd and 3rd arguments as prefix - message - suffix; the standard library reads extra arguments as %-format values. Build the string yourself, e.g. logger.info(f"{prefix} - {message}").
  - What changes: bittensor.logging is not in 11.3; the SDK says: "use the standard `logging` module; the SDK logs under the 'bittensor' logger namespace". This call does not pass exactly one message, or passes bt.logging-only arguments such as prefix or suffix.
- [ ] **T96** line 158 · B-LOG-ARGS — bittensor logging call with prefix, suffix or extra arguments
  - Code: `bittensor.logging.debug("subtensor", subtensor)`
  - Do: bt.logging joined its 2nd and 3rd arguments as prefix - message - suffix; the standard library reads extra arguments as %-format values. Build the string yourself, e.g. logger.info(f"{prefix} - {message}").
  - What changes: bittensor.logging is not in 11.3; the SDK says: "use the standard `logging` module; the SDK logs under the 'bittensor' logger namespace". This call does not pass exactly one message, or passes bt.logging-only arguments such as prefix or suffix.
- [ ] **T97** line 159 · B-LOG-ARGS — bittensor logging call with prefix, suffix or extra arguments
  - Code: `bittensor.logging.debug("metagraph", metagraph)`
  - Do: bt.logging joined its 2nd and 3rd arguments as prefix - message - suffix; the standard library reads extra arguments as %-format values. Build the string yourself, e.g. logger.info(f"{prefix} - {message}").
  - What changes: bittensor.logging is not in 11.3; the SDK says: "use the standard `logging` module; the SDK logs under the 'bittensor' logger namespace". This call does not pass exactly one message, or passes bt.logging-only arguments such as prefix or suffix.
- [ ] **T98** line 174 · B-LOG-ARGS — bittensor logging call with prefix, suffix or extra arguments
  - Code: `bittensor.logging.debug("quantile", quantile)`
  - Do: bt.logging joined its 2nd and 3rd arguments as prefix - message - suffix; the standard library reads extra arguments as %-format values. Build the string yourself, e.g. logger.info(f"{prefix} - {message}").
  - What changes: bittensor.logging is not in 11.3; the SDK says: "use the standard `logging` module; the SDK logs under the 'bittensor' logger namespace". This call does not pass exactly one message, or passes bt.logging-only arguments such as prefix or suffix.
- [ ] **T99** line 175 · B-LOG-ARGS — bittensor logging call with prefix, suffix or extra arguments
  - Code: `bittensor.logging.debug("min_allowed_weights", min_allowed_weights)`
  - Do: bt.logging joined its 2nd and 3rd arguments as prefix - message - suffix; the standard library reads extra arguments as %-format values. Build the string yourself, e.g. logger.info(f"{prefix} - {message}").
  - What changes: bittensor.logging is not in 11.3; the SDK says: "use the standard `logging` module; the SDK logs under the 'bittensor' logger namespace". This call does not pass exactly one message, or passes bt.logging-only arguments such as prefix or suffix.
- [ ] **T100** line 176 · B-LOG-ARGS — bittensor logging call with prefix, suffix or extra arguments
  - Code: `bittensor.logging.debug("max_weight_limit", max_weight_limit)`
  - Do: bt.logging joined its 2nd and 3rd arguments as prefix - message - suffix; the standard library reads extra arguments as %-format values. Build the string yourself, e.g. logger.info(f"{prefix} - {message}").
  - What changes: bittensor.logging is not in 11.3; the SDK says: "use the standard `logging` module; the SDK logs under the 'bittensor' logger namespace". This call does not pass exactly one message, or passes bt.logging-only arguments such as prefix or suffix.
- [ ] **T101** line 186 · B-LOG-ARGS — bittensor logging call with prefix, suffix or extra arguments
  - Code: `bittensor.logging.debug("final_weights", final_weights)`
  - Do: bt.logging joined its 2nd and 3rd arguments as prefix - message - suffix; the standard library reads extra arguments as %-format values. Build the string yourself, e.g. logger.info(f"{prefix} - {message}").
  - What changes: bittensor.logging is not in 11.3; the SDK says: "use the standard `logging` module; the SDK logs under the 'bittensor' logger namespace". This call does not pass exactly one message, or passes bt.logging-only arguments such as prefix or suffix.
- [ ] **T102** line 197 · B-LOG-ARGS — bittensor logging call with prefix, suffix or extra arguments
  - Code: `bittensor.logging.debug("final_weights", weights)`
  - Do: bt.logging joined its 2nd and 3rd arguments as prefix - message - suffix; the standard library reads extra arguments as %-format values. Build the string yourself, e.g. logger.info(f"{prefix} - {message}").
  - What changes: bittensor.logging is not in 11.3; the SDK says: "use the standard `logging` module; the SDK logs under the 'bittensor' logger namespace". This call does not pass exactly one message, or passes bt.logging-only arguments such as prefix or suffix.
- [ ] **T103** line 203 · B-LOG-ARGS — bittensor logging call with prefix, suffix or extra arguments
  - Code: `bittensor.logging.debug("non_zero_weights", non_zero_weights)`
  - Do: bt.logging joined its 2nd and 3rd arguments as prefix - message - suffix; the standard library reads extra arguments as %-format values. Build the string yourself, e.g. logger.info(f"{prefix} - {message}").
  - What changes: bittensor.logging is not in 11.3; the SDK says: "use the standard `logging` module; the SDK logs under the 'bittensor' logger namespace". This call does not pass exactly one message, or passes bt.logging-only arguments such as prefix or suffix.
- [ ] **T104** line 211 · B-LOG-ARGS — bittensor logging call with prefix, suffix or extra arguments
  - Code: `bittensor.logging.debug("max_exclude", max_exclude)`
  - Do: bt.logging joined its 2nd and 3rd arguments as prefix - message - suffix; the standard library reads extra arguments as %-format values. Build the string yourself, e.g. logger.info(f"{prefix} - {message}").
  - What changes: bittensor.logging is not in 11.3; the SDK says: "use the standard `logging` module; the SDK logs under the 'bittensor' logger namespace". This call does not pass exactly one message, or passes bt.logging-only arguments such as prefix or suffix.
- [ ] **T105** line 212 · B-LOG-ARGS — bittensor logging call with prefix, suffix or extra arguments
  - Code: `bittensor.logging.debug("exclude_quantile", exclude_quantile)`
  - Do: bt.logging joined its 2nd and 3rd arguments as prefix - message - suffix; the standard library reads extra arguments as %-format values. Build the string yourself, e.g. logger.info(f"{prefix} - {message}").
  - What changes: bittensor.logging is not in 11.3; the SDK says: "use the standard `logging` module; the SDK logs under the 'bittensor' logger namespace". This call does not pass exactly one message, or passes bt.logging-only arguments such as prefix or suffix.
- [ ] **T106** line 213 · B-LOG-ARGS — bittensor logging call with prefix, suffix or extra arguments
  - Code: `bittensor.logging.debug("lowest_quantile", lowest_quantile)`
  - Do: bt.logging joined its 2nd and 3rd arguments as prefix - message - suffix; the standard library reads extra arguments as %-format values. Build the string yourself, e.g. logger.info(f"{prefix} - {message}").
  - What changes: bittensor.logging is not in 11.3; the SDK says: "use the standard `logging` module; the SDK logs under the 'bittensor' logger namespace". This call does not pass exactly one message, or passes bt.logging-only arguments such as prefix or suffix.
- [ ] **T107** line 220 · B-LOG-ARGS — bittensor logging call with prefix, suffix or extra arguments
  - Code: `bittensor.logging.debug("non_zero_weight_uids", non_zero_weight_uids)`
  - Do: bt.logging joined its 2nd and 3rd arguments as prefix - message - suffix; the standard library reads extra arguments as %-format values. Build the string yourself, e.g. logger.info(f"{prefix} - {message}").
  - What changes: bittensor.logging is not in 11.3; the SDK says: "use the standard `logging` module; the SDK logs under the 'bittensor' logger namespace". This call does not pass exactly one message, or passes bt.logging-only arguments such as prefix or suffix.
- [ ] **T108** line 221 · B-LOG-ARGS — bittensor logging call with prefix, suffix or extra arguments
  - Code: `bittensor.logging.debug("non_zero_weights", non_zero_weights)`
  - Do: bt.logging joined its 2nd and 3rd arguments as prefix - message - suffix; the standard library reads extra arguments as %-format values. Build the string yourself, e.g. logger.info(f"{prefix} - {message}").
  - What changes: bittensor.logging is not in 11.3; the SDK says: "use the standard `logging` module; the SDK logs under the 'bittensor' logger namespace". This call does not pass exactly one message, or passes bt.logging-only arguments such as prefix or suffix.
- [ ] **T109** line 227 · B-LOG-ARGS — bittensor logging call with prefix, suffix or extra arguments
  - Code: `bittensor.logging.debug("final_weights", normalized_weights)`
  - Do: bt.logging joined its 2nd and 3rd arguments as prefix - message - suffix; the standard library reads extra arguments as %-format values. Build the string yourself, e.g. logger.info(f"{prefix} - {message}").
  - What changes: bittensor.logging is not in 11.3; the SDK says: "use the standard `logging` module; the SDK logs under the 'bittensor' logger namespace". This call does not pass exactly one message, or passes bt.logging-only arguments such as prefix or suffix.

### `template/base/validator.py`

- [ ] **T110** line 248 · B-LOG-ARGS — bittensor logging call with prefix, suffix or extra arguments
  - Code: `bt.logging.debug("raw_weights", raw_weights)`
  - Do: bt.logging joined its 2nd and 3rd arguments as prefix - message - suffix; the standard library reads extra arguments as %-format values. Build the string yourself, e.g. logger.info(f"{prefix} - {message}").
  - What changes: bittensor.logging is not in 11.3; the SDK says: "use the standard `logging` module; the SDK logs under the 'bittensor' logger namespace". This call does not pass exactly one message, or passes bt.logging-only arguments such as prefix or suffix.
- [ ] **T111** line 249 · B-LOG-ARGS — bittensor logging call with prefix, suffix or extra arguments
  - Code: `bt.logging.debug("raw_weight_uids", str(self.metagraph.uids.tolist()))`
  - Do: bt.logging joined its 2nd and 3rd arguments as prefix - message - suffix; the standard library reads extra arguments as %-format values. Build the string yourself, e.g. logger.info(f"{prefix} - {message}").
  - What changes: bittensor.logging is not in 11.3; the SDK says: "use the standard `logging` module; the SDK logs under the 'bittensor' logger namespace". This call does not pass exactly one message, or passes bt.logging-only arguments such as prefix or suffix.
- [ ] **T112** line 261 · B-LOG-ARGS — bittensor logging call with prefix, suffix or extra arguments
  - Code: `bt.logging.debug("processed_weights", processed_weights)`
  - Do: bt.logging joined its 2nd and 3rd arguments as prefix - message - suffix; the standard library reads extra arguments as %-format values. Build the string yourself, e.g. logger.info(f"{prefix} - {message}").
  - What changes: bittensor.logging is not in 11.3; the SDK says: "use the standard `logging` module; the SDK logs under the 'bittensor' logger namespace". This call does not pass exactly one message, or passes bt.logging-only arguments such as prefix or suffix.
- [ ] **T113** line 262 · B-LOG-ARGS — bittensor logging call with prefix, suffix or extra arguments
  - Code: `bt.logging.debug("processed_weight_uids", processed_weight_uids)`
  - Do: bt.logging joined its 2nd and 3rd arguments as prefix - message - suffix; the standard library reads extra arguments as %-format values. Build the string yourself, e.g. logger.info(f"{prefix} - {message}").
  - What changes: bittensor.logging is not in 11.3; the SDK says: "use the standard `logging` module; the SDK logs under the 'bittensor' logger namespace". This call does not pass exactly one message, or passes bt.logging-only arguments such as prefix or suffix.
- [ ] **T114** line 271 · B-LOG-ARGS — bittensor logging call with prefix, suffix or extra arguments
  - Code: `bt.logging.debug("uint_weights", uint_weights)`
  - Do: bt.logging joined its 2nd and 3rd arguments as prefix - message - suffix; the standard library reads extra arguments as %-format values. Build the string yourself, e.g. logger.info(f"{prefix} - {message}").
  - What changes: bittensor.logging is not in 11.3; the SDK says: "use the standard `logging` module; the SDK logs under the 'bittensor' logger namespace". This call does not pass exactly one message, or passes bt.logging-only arguments such as prefix or suffix.
- [ ] **T115** line 272 · B-LOG-ARGS — bittensor logging call with prefix, suffix or extra arguments
  - Code: `bt.logging.debug("uint_uids", uint_uids)`
  - Do: bt.logging joined its 2nd and 3rd arguments as prefix - message - suffix; the standard library reads extra arguments as %-format values. Build the string yourself, e.g. logger.info(f"{prefix} - {message}").
  - What changes: bittensor.logging is not in 11.3; the SDK says: "use the standard `logging` module; the SDK logs under the 'bittensor' logger namespace". This call does not pass exactly one message, or passes bt.logging-only arguments such as prefix or suffix.
- [ ] **T116** line 287 · B-LOG-ARGS — bittensor logging call with prefix, suffix or extra arguments
  - Code: `bt.logging.error("set_weights failed", msg)`
  - Do: bt.logging joined its 2nd and 3rd arguments as prefix - message - suffix; the standard library reads extra arguments as %-format values. Build the string yourself, e.g. logger.info(f"{prefix} - {message}").
  - What changes: bittensor.logging is not in 11.3; the SDK says: "use the standard `logging` module; the SDK logs under the 'bittensor' logger namespace". This call does not pass exactly one message, or passes bt.logging-only arguments such as prefix or suffix.

### `template/utils/config.py`

- [ ] **T117** line 46 · B-LOG-CONFIG — bittensor logging configuration
  - Code: `bt.logging.check_config(config)`
  - Do: Configure the standard library instead: logging.basicConfig(level=...) for your own code and logging.getLogger('bittensor').setLevel(...) for the SDK's logs.
  - What changes: bittensor.logging is not in 11.3; the SDK says: "use the standard `logging` module; the SDK logs under the 'bittensor' logger namespace".
- [ ] **T118** line 67 · B-LOG-CONFIG — bittensor logging configuration
  - Code: `bt.logging.register_primary_logger(events_logger.name)`
  - Do: Configure the standard library instead: logging.basicConfig(level=...) for your own code and logging.getLogger('bittensor').setLevel(...) for the SDK's logs.
  - What changes: bittensor.logging is not in 11.3; the SDK says: "use the standard `logging` module; the SDK logs under the 'bittensor' logger namespace".
- [ ] **T119** line 257 · B-LOG-CONFIG — bittensor logging configuration
  - Code: `bt.logging.add_args(parser)`
  - Do: Configure the standard library instead: logging.basicConfig(level=...) for your own code and logging.getLogger('bittensor').setLevel(...) for the SDK's logs.
  - What changes: bittensor.logging is not in 11.3; the SDK says: "use the standard `logging` module; the SDK logs under the 'bittensor' logger namespace".

## 7. Retire the bittensor 10 protocol (13)

Once the replacements are in place, delete the bittensor 10 protocol: its Synapse classes and every import of their modules.

### `docs/stream_tutorial/client.py`

- [ ] **T120** line 5 · stop loading the protocol module
  - Code: `from protocol import StreamPrompting`
  - Do: Stop loading protocol here. Its Synapses have no generated replacement: port what this file uses from them by hand. Move anything else this file takes from docs/stream_tutorial/protocol.py into a module that stays.
  - What changes: bittensor 11.3 has no Synapse, so docs/stream_tutorial/protocol.py (which defines StreamPrompting) fails when it is imported; this file loads it (line 5).

### `docs/stream_tutorial/miner.py`

- [ ] **T121** line 15 · stop loading the protocol module
  - Code: `from protocol import StreamPrompting`
  - Do: Stop loading protocol here. Its Synapses have no generated replacement: port what this file uses from them by hand. Move anything else this file takes from docs/stream_tutorial/protocol.py into a module that stays.
  - What changes: bittensor 11.3 has no Synapse, so docs/stream_tutorial/protocol.py (which defines StreamPrompting) fails when it is imported; this file loads it (line 15).

### `docs/stream_tutorial/protocol.py`

- [ ] **T122** line 12 · delete the Synapse class
  - Code: `class StreamPrompting(bt.StreamingSynapse):`
  - Do: Delete class StreamPrompting once your own streaming route replaces it (its streaming task) and nothing imports it any more.
  - What changes: bittensor 11.3 has no Synapse: class StreamPrompting fails as soon as its module is imported.

### `neurons/miner.py`

- [ ] **T123** line 49 · stop loading the protocol module
  - Code: `self, synapse: template.protocol.Dummy`
  - Do: Stop loading template.protocol here. Use the generated replacements: the DummyRequest/DummyResponse models from template/protocol_v11.py, query_dummy from template/protocol_v11_client.py, and Handlers and check_caller from template/protocol_v11_server.py. Move anything else this file takes from template/protocol.py into a module that stays.
  - 11.3 target: `template/protocol_v11.py:DummyRequest`
  - What changes: bittensor 11.3 has no Synapse, so template/protocol.py (which defines Dummy) fails when it is imported; this file loads it (lines 49, 50, 69, 132).

### `template/__init__.py`

- [ ] **T124** line 31 · the package __init__ loads the protocol module
  - Code: `from . import protocol`
  - Do: Remove this import of .protocol: Python runs template/__init__.py before any module of the package, template/protocol_v11.py, template/protocol_v11_server.py, template/protocol_v11_client.py included, so while it imports template/protocol.py nothing in the package imports under bittensor 11. Where other code reads the Synapse classes from the package, import the generated models there instead.
  - 11.3 target: `template/protocol_v11.py:DummyRequest`
  - What changes: bittensor 11.3 has no Synapse, so template/protocol.py (which defines Dummy) fails when it is imported; this package imports it (line 31).

### `template/api/dummy.py`

- [ ] **T125** line 22 · stop loading the protocol module
  - Code: `from template.protocol import Dummy`
  - Do: Stop loading template.protocol here. Use the generated replacements: the DummyRequest/DummyResponse models from template/protocol_v11.py, query_dummy from template/protocol_v11_client.py, and Handlers and check_caller from template/protocol_v11_server.py. Move anything else this file takes from template/protocol.py into a module that stays.
  - 11.3 target: `template/protocol_v11.py:DummyRequest`
  - What changes: bittensor 11.3 has no Synapse, so template/protocol.py (which defines Dummy) fails when it is imported; this file loads it (line 22).

### `template/api/get_query_axons.py`

- [ ] **T126** line 46 · C-NEURON — axon, dendrite or Synapse networking stack
  - Code: `bt.Synapse(),  # TODO: potentially get the synapses available back?`
  - Do: 11.3 has no miner/validator networking stack: serve your own HTTP endpoint, publish it with the ServeAxon intent and authenticate requests with bittensor.http_auth (sign on the caller, verify on the server).
  - 11.3 target: `bittensor.http_auth.verify`
    ```python
    bittensor.http_auth.verify(headers, body, *, method, path, self_hotkey_ss58, expected_crypto_type, max_age, allowed_skew, require_receiver, nonce_store, now_ns)
    ```
  - What changes: bittensor.Synapse is not in 11.3; the SDK says: "v11 has no miner/validator networking stack (axon/dendrite/synapse); publish your endpoint with the ServeAxon intent, keep your own HTTP layer, and authenticate requests with bittensor.http_auth".

### `template/base/neuron.py`

- [ ] **T127** line 115 · C-NEURON — axon, dendrite or Synapse networking stack
  - Code: `async def forward(self, synapse: bt.Synapse) -> bt.Synapse:`
  - Do: 11.3 has no miner/validator networking stack: serve your own HTTP endpoint, publish it with the ServeAxon intent and authenticate requests with bittensor.http_auth (sign on the caller, verify on the server).
  - 11.3 target: `bittensor.http_auth.verify`
    ```python
    bittensor.http_auth.verify(headers, body, *, method, path, self_hotkey_ss58, expected_crypto_type, max_age, allowed_skew, require_receiver, nonce_store, now_ns)
    ```
  - What changes: bittensor.Synapse is not in 11.3; the SDK says: "v11 has no miner/validator networking stack (axon/dendrite/synapse); publish your endpoint with the ServeAxon intent, keep your own HTTP layer, and authenticate requests with bittensor.http_auth".
- [ ] **T128** line 115 · C-NEURON — axon, dendrite or Synapse networking stack
  - Code: `async def forward(self, synapse: bt.Synapse) -> bt.Synapse:`
  - Do: 11.3 has no miner/validator networking stack: serve your own HTTP endpoint, publish it with the ServeAxon intent and authenticate requests with bittensor.http_auth (sign on the caller, verify on the server).
  - 11.3 target: `bittensor.http_auth.verify`
    ```python
    bittensor.http_auth.verify(headers, body, *, method, path, self_hotkey_ss58, expected_crypto_type, max_age, allowed_skew, require_receiver, nonce_store, now_ns)
    ```
  - What changes: bittensor.Synapse is not in 11.3; the SDK says: "v11 has no miner/validator networking stack (axon/dendrite/synapse); publish your endpoint with the ServeAxon intent, keep your own HTTP layer, and authenticate requests with bittensor.http_auth".

### `template/mock.py`

- [ ] **T129** line 68 · C-NEURON — axon, dendrite or Synapse networking stack
  - Code: `synapse: bt.Synapse = bt.Synapse(),`
  - Do: 11.3 has no miner/validator networking stack: serve your own HTTP endpoint, publish it with the ServeAxon intent and authenticate requests with bittensor.http_auth (sign on the caller, verify on the server).
  - 11.3 target: `bittensor.http_auth.verify`
    ```python
    bittensor.http_auth.verify(headers, body, *, method, path, self_hotkey_ss58, expected_crypto_type, max_age, allowed_skew, require_receiver, nonce_store, now_ns)
    ```
  - What changes: bittensor.Synapse is not in 11.3; the SDK says: "v11 has no miner/validator networking stack (axon/dendrite/synapse); publish your endpoint with the ServeAxon intent, keep your own HTTP layer, and authenticate requests with bittensor.http_auth".
- [ ] **T130** line 68 · C-NEURON — axon, dendrite or Synapse networking stack
  - Code: `synapse: bt.Synapse = bt.Synapse(),`
  - Do: 11.3 has no miner/validator networking stack: serve your own HTTP endpoint, publish it with the ServeAxon intent and authenticate requests with bittensor.http_auth (sign on the caller, verify on the server).
  - 11.3 target: `bittensor.http_auth.verify`
    ```python
    bittensor.http_auth.verify(headers, body, *, method, path, self_hotkey_ss58, expected_crypto_type, max_age, allowed_skew, require_receiver, nonce_store, now_ns)
    ```
  - What changes: bittensor.Synapse is not in 11.3; the SDK says: "v11 has no miner/validator networking stack (axon/dendrite/synapse); publish your endpoint with the ServeAxon intent, keep your own HTTP layer, and authenticate requests with bittensor.http_auth".

### `template/protocol.py`

- [ ] **T131** line 43 · delete the Synapse class
  - Code: `class Dummy(bt.Synapse):`
  - Do: Delete class Dummy once DummyRequest and DummyResponse in template/protocol_v11.py, Handlers.dummy in template/protocol_v11_server.py and query_dummy in template/protocol_v11_client.py replace it and nothing imports it any more (the retire-import tasks). Delete the module when nothing in it is still used.
  - 11.3 target: `template/protocol_v11.py:DummyRequest`
    ```python
    DummyRequest(dummy_input: int)
    DummyResponse(dummy_output: typing.Optional[int] = None)
    ```
  - What changes: bittensor 11.3 has no Synapse: class Dummy fails as soon as its module is imported.

### `template/validator/forward.py`

- [ ] **T132** line 23 · stop loading the protocol module
  - Code: `from template.protocol import Dummy`
  - Do: Stop loading template.protocol here. Use the generated replacements: the DummyRequest/DummyResponse models from template/protocol_v11.py, query_dummy from template/protocol_v11_client.py, and Handlers and check_caller from template/protocol_v11_server.py. Move anything else this file takes from template/protocol.py into a module that stays.
  - 11.3 target: `template/protocol_v11.py:DummyRequest`
  - What changes: bittensor 11.3 has no Synapse, so template/protocol.py (which defines Dummy) fails when it is imported; this file loads it (line 23).

## 8. Tests (31)

Bring the tests to the migrated code.

### `template/mock.py`

- [ ] **T133** line 13 · C-MOCK — MockSubtensor
  - Code: `class MockSubtensor(bt.MockSubtensor):`
  - Do: 11.3 has no mock chain: test against a local node instead.
  - What changes: bittensor.MockSubtensor is not in 11.3; the SDK says: "removed — test against a local node instead".

### `tests/helpers.py`

- [ ] **T134** line 21 · B-MOVED — name that moved to a new 11.3 location
  - Code: `NeuronInfo,`
  - Do: Import it with `from bittensor import Neuron as NeuronInfo` instead.
  - 11.3 target: `bittensor.Neuron`
    ```python
    bittensor.Neuron(uid, hotkey, coldkey, active, validator_permit, last_update, total_stake, raw)
    ```
  - What changes: bittensor.NeuronInfo moved to bittensor.Neuron in 11.3. Field names differ; check each field you read.
- [ ] **T135** line 22 · B-UNKNOWN — bittensor name that 11.3 does not define
  - Code: `AxonInfo,`
  - Do: Each neuron of subtensor.subnets.metagraph(netuid) has the address it serves in .axon ("ip:port", or None), next to .hotkey and .coldkey; the chain's whole record is in the metagraph's .raw["axons"].
  - 11.3 target: `bittensor.MetagraphNeuron.axon`
    ```python
    bittensor.MetagraphNeuron.axon (attribute)
    ```
  - What changes: bittensor.AxonInfo is not in bittensor 11.3.16.
- [ ] **T136** line 23 · B-UNKNOWN — bittensor name that 11.3 does not define
  - Code: `PrometheusInfo,`
  - Do: subtensor.query(bittensor.storage.SubtensorModule.Prometheus, [netuid, hotkey_ss58]) reads the record, and the intent bittensor.ServePrometheus publishes it.
  - 11.3 target: `bittensor.storage.SubtensorModule.Prometheus`
    ```python
    bittensor.storage.SubtensorModule.Prometheus (attribute)
    ```
  - What changes: bittensor.PrometheusInfo is not in bittensor 11.3.16.
- [ ] **T137** line 24 · B-UNKNOWN — bittensor name that 11.3 does not define
  - Code: `__ss58_format__,`
  - Do: Find the 11.3 replacement for this name, unless a later 11.3 release added it.
  - What changes: bittensor.__ss58_format__ is not in bittensor 11.3.16, and not in 10.5.0 either.
- [ ] **T138** line 26 · B-UNKNOWN — bittensor name that 11.3 does not define
  - Code: `from bittensor.mock.wallet_mock import MockWallet as _MockWallet`
  - Do: 11.3 has no mock chain or mock wallet. Test against a local node, bittensor.Subtensor("local"), or put a unittest.mock.MagicMock() with the answers you need in the client's place (not spec=bittensor.Subtensor: only an instance has the groups such as .neurons).
  - What changes: bittensor.mock is not in bittensor 11.3.16, and 10.5.0 has no bittensor.mock.wallet_mock.
- [ ] **T139** line 27 · B-UNKNOWN — bittensor name that 11.3 does not define
  - Code: `from bittensor.mock.wallet_mock import get_mock_coldkey as _get_mock_coldkey`
  - Do: 11.3 has no mock chain or mock wallet. Test against a local node, bittensor.Subtensor("local"), or put a unittest.mock.MagicMock() with the answers you need in the client's place (not spec=bittensor.Subtensor: only an instance has the groups such as .neurons).
  - What changes: bittensor.mock is not in bittensor 11.3.16, and 10.5.0 has no bittensor.mock.wallet_mock.
- [ ] **T140** line 28 · B-UNKNOWN — bittensor name that 11.3 does not define
  - Code: `from bittensor.mock.wallet_mock import get_mock_hotkey as _get_mock_hotkey`
  - Do: 11.3 has no mock chain or mock wallet. Test against a local node, bittensor.Subtensor("local"), or put a unittest.mock.MagicMock() with the answers you need in the client's place (not spec=bittensor.Subtensor: only an instance has the groups such as .neurons).
  - What changes: bittensor.mock is not in bittensor 11.3.16, and 10.5.0 has no bittensor.mock.wallet_mock.
- [ ] **T141** line 29 · B-UNKNOWN — bittensor name that 11.3 does not define
  - Code: `from bittensor.mock.wallet_mock import get_mock_keypair as _get_mock_keypair`
  - Do: 11.3 has no mock chain or mock wallet. Test against a local node, bittensor.Subtensor("local"), or put a unittest.mock.MagicMock() with the answers you need in the client's place (not spec=bittensor.Subtensor: only an instance has the groups such as .neurons).
  - What changes: bittensor.mock is not in bittensor 11.3.16, and 10.5.0 has no bittensor.mock.wallet_mock.
- [ ] **T142** line 30 · B-UNKNOWN — bittensor name that 11.3 does not define
  - Code: `from bittensor.mock.wallet_mock import get_mock_wallet as _get_mock_wallet`
  - Do: 11.3 has no mock chain or mock wallet. Test against a local node, bittensor.Subtensor("local"), or put a unittest.mock.MagicMock() with the answers you need in the client's place (not spec=bittensor.Subtensor: only an instance has the groups such as .neurons).
  - What changes: bittensor.mock is not in bittensor 11.3.16, and 10.5.0 has no bittensor.mock.wallet_mock.
- [ ] **T143** line 36 · B-UNKNOWN — bittensor name that 11.3 does not define
  - Code: `def __mock_wallet_factory__(*args, **kwargs) -> _MockWallet:`
  - Do: 11.3 has no mock chain or mock wallet. Test against a local node, bittensor.Subtensor("local"), or put a unittest.mock.MagicMock() with the answers you need in the client's place (not spec=bittensor.Subtensor: only an instance has the groups such as .neurons).
  - What changes: bittensor.mock is not in bittensor 11.3.16, and 10.5.0 has no bittensor.mock.wallet_mock.
- [ ] **T144** line 39 · B-UNKNOWN — bittensor name that 11.3 does not define
  - Code: `mock_wallet = _get_mock_wallet()`
  - Do: 11.3 has no mock chain or mock wallet. Test against a local node, bittensor.Subtensor("local"), or put a unittest.mock.MagicMock() with the answers you need in the client's place (not spec=bittensor.Subtensor: only an instance has the groups such as .neurons).
  - What changes: bittensor.mock is not in bittensor 11.3.16, and 10.5.0 has no bittensor.mock.wallet_mock.
- [ ] **T145** line 76 · B-UNKNOWN — bittensor name that 11.3 does not define
  - Code: `"axon_info": AxonInfo(`
  - Do: Each neuron of subtensor.subnets.metagraph(netuid) has the address it serves in .axon ("ip:port", or None), next to .hotkey and .coldkey; the chain's whole record is in the metagraph's .raw["axons"].
  - 11.3 target: `bittensor.MetagraphNeuron.axon`
    ```python
    bittensor.MetagraphNeuron.axon (attribute)
    ```
  - What changes: bittensor.AxonInfo is not in bittensor 11.3.16.
- [ ] **T146** line 86 · B-UNKNOWN — bittensor name that 11.3 does not define
  - Code: `"prometheus_info": PrometheusInfo(`
  - Do: subtensor.query(bittensor.storage.SubtensorModule.Prometheus, [netuid, hotkey_ss58]) reads the record, and the intent bittensor.ServePrometheus publishes it.
  - 11.3 target: `bittensor.storage.SubtensorModule.Prometheus`
    ```python
    bittensor.storage.SubtensorModule.Prometheus (attribute)
    ```
  - What changes: bittensor.PrometheusInfo is not in bittensor 11.3.16.
- [ ] **T147** line 120 · B-UNKNOWN — bittensor name that 11.3 does not define
  - Code: `mock_neuron = NeuronInfo._neuron_dict_to_namespace(mock_neuron_d)`
  - Do: Find the 11.3 replacement for this name, unless a later 11.3 release added it.
  - What changes: bittensor.NeuronInfo moved to bittensor.Neuron in 11.3, which has no _neuron_dict_to_namespace, and 10.5.0's has none either.
- [ ] **T148** line 128 · B-UNKNOWN — bittensor name that 11.3 does not define
  - Code: `hotkey=_get_mock_hotkey(uid),`
  - Do: 11.3 has no mock chain or mock wallet. Test against a local node, bittensor.Subtensor("local"), or put a unittest.mock.MagicMock() with the answers you need in the client's place (not spec=bittensor.Subtensor: only an instance has the groups such as .neurons).
  - What changes: bittensor.mock is not in bittensor 11.3.16, and 10.5.0 has no bittensor.mock.wallet_mock.
- [ ] **T149** line 129 · B-UNKNOWN — bittensor name that 11.3 does not define
  - Code: `coldkey=_get_mock_coldkey(uid),`
  - Do: 11.3 has no mock chain or mock wallet. Test against a local node, bittensor.Subtensor("local"), or put a unittest.mock.MagicMock() with the answers you need in the client's place (not spec=bittensor.Subtensor: only an instance has the groups such as .neurons).
  - What changes: bittensor.mock is not in bittensor 11.3.16, and 10.5.0 has no bittensor.mock.wallet_mock.

### `tests/test_mock.py`

- [ ] **T150** line 10 · B-UNKNOWN — bittensor name that 11.3 does not define
  - Code: `@pytest.mark.parametrize("wallet", [bt.MockWallet(), None])`
  - Do: Find the 11.3 replacement for this name, unless a later 11.3 release added it.
  - What changes: bittensor.MockWallet is not in bittensor 11.3.16, and not in 10.5.0 either.
- [ ] **T151** line 13 · B-SUBTENSOR — Subtensor method or attribute that 11.3 does not have
  - Code: `neurons = subtensor.neurons(netuid=netuid)`
  - Do: Replace `subtensor.neurons(netuid=netuid)` with `subtensor.neurons.all(netuid=netuid, lite=False)`.
  - 11.3 target: `bittensor.Subtensor.neurons.all`
    ```python
    bittensor.Subtensor.neurons.all(netuid, block, *, lite)
    ```
  - What changes: Subtensor.neurons changed in bittensor 11.3: it is a namespace of neuron reads, not a method. subtensor.neurons.all(netuid, lite=False) lists the neurons as Neuron records (uid, hotkey, coldkey, active, validator_permit, last_update, total_stake), with the weights and bonds only in .raw; lite=True, the default, leaves them out.
- [ ] **T152** line 15 · B-SUBTENSOR — Subtensor method or attribute that 11.3 does not have
  - Code: `assert subtensor.subnet_exists(netuid)`
  - Do: use bittensor.Subtensor.query
  - 11.3 target: `bittensor.Subtensor.query`
    ```python
    bittensor.Subtensor.query(item, params, *, block, block_hash)
    ```
  - What changes: Subtensor.subnet_exists is not in bittensor 11.3. 10.x read the NetworksAdded storage item; in 11.3 that is bool(subtensor.query(bittensor.storage.SubtensorModule.NetworksAdded, [netuid])). subtensor.subnets.subnet(netuid) returns an object for every number: there it is the state that tells, None for a subnet that does not exist.
- [ ] **T153** line 18 · B-SUBTENSOR — Subtensor method or attribute that 11.3 does not have
  - Code: `assert subtensor.chain_endpoint == "mock_endpoint"`
  - Do: Replace `subtensor.chain_endpoint` with `subtensor.endpoint`.
  - 11.3 target: `bittensor.Subtensor.endpoint`
    ```python
    bittensor.Subtensor.endpoint (attribute)
    ```
  - What changes: Subtensor.chain_endpoint is not in bittensor 11.3. The URL the client connects to is now endpoint; network still names the network.
- [ ] **T154** line 23 · B-SUBTENSOR — Subtensor method or attribute that 11.3 does not have
  - Code: `assert subtensor.is_hotkey_registered(`
  - Do: Change the flagged code (lines 23-25) to `subtensor.neurons.uid(netuid=netuid, hotkey_ss58=wallet.hotkey.ss58_address) is not None`.
  - 11.3 target: `bittensor.Subtensor.neurons.uid`
    ```python
    bittensor.Subtensor.neurons.uid(hotkey_ss58, netuid, *, block)
    ```
  - What changes: Subtensor.is_hotkey_registered is not in bittensor 11.3. With a netuid this is neurons.uid(hotkey, netuid) is not None; without one use bool(subtensor.neurons.netuids_for_hotkey(hotkey)).
- [ ] **T155** line 28 · B-MOVED — name that moved to a new 11.3 location
  - Code: `assert type(neuron) == bt.NeuronInfo`
  - Do: Replace `bt.NeuronInfo` with `bittensor.Neuron`.
  - 11.3 target: `bittensor.Neuron`
    ```python
    bittensor.Neuron(uid, hotkey, coldkey, active, validator_permit, last_update, total_stake, raw)
    ```
  - What changes: bittensor.NeuronInfo moved to bittensor.Neuron in 11.3. Field names differ; check each field you read.
- [ ] **T156** line 29 · B-SUBTENSOR — Subtensor method or attribute that 11.3 does not have
  - Code: `assert subtensor.is_hotkey_registered(`
  - Do: Change the flagged code (lines 29-31) to `subtensor.neurons.uid(netuid=netuid, hotkey_ss58=neuron.hotkey) is not None`.
  - 11.3 target: `bittensor.Subtensor.neurons.uid`
    ```python
    bittensor.Subtensor.neurons.uid(hotkey_ss58, netuid, *, block)
    ```
  - What changes: Subtensor.is_hotkey_registered is not in bittensor 11.3. With a netuid this is neurons.uid(hotkey, netuid) is not None; without one use bool(subtensor.neurons.netuids_for_hotkey(hotkey)).
- [ ] **T157** line 43 · B-UNKNOWN — bittensor name that 11.3 does not define
  - Code: `assert type(axon) == bt.AxonInfo`
  - Do: Each neuron of subtensor.subnets.metagraph(netuid) has the address it serves in .axon ("ip:port", or None), next to .hotkey and .coldkey; the chain's whole record is in the metagraph's .raw["axons"].
  - 11.3 target: `bittensor.MetagraphNeuron.axon`
    ```python
    bittensor.MetagraphNeuron.axon (attribute)
    ```
  - What changes: bittensor.AxonInfo is not in bittensor 11.3.16.
- [ ] **T158** line 82 · B-UNKNOWN — bittensor name that 11.3 does not define
  - Code: `and type(synapse.dendrite) == bt.TerminalInfo`
  - Do: bittensor.http_auth.verify returns a Caller with the sender's hotkey in hotkey_ss58; address, status and timing are those of your HTTP server and client.
  - 11.3 target: `bittensor.http_auth.Caller`
    ```python
    bittensor.http_auth.Caller(hotkey_ss58, nonce_ns, crypto_type)
    ```
  - What changes: bittensor.TerminalInfo is not in bittensor 11.3.16.

### `tests/test_template_validator.py`

- [ ] **T159** line 27 · stop loading the protocol module
  - Code: `from template.protocol import Dummy`
  - Do: Stop loading template.protocol here. Use the generated replacements: the DummyRequest/DummyResponse models from template/protocol_v11.py, query_dummy from template/protocol_v11_client.py, and Handlers and check_caller from template/protocol_v11_server.py. Move anything else this file takes from template/protocol.py into a module that stays.
  - 11.3 target: `template/protocol_v11.py:DummyRequest`
  - What changes: bittensor 11.3 has no Synapse, so template/protocol.py (which defines Dummy) fails when it is imported; this file loads it (line 27).
- [ ] **T160** line 68 · B-METAGRAPH — Metagraph constructor or attribute that 11.3 does not have
  - Code: `self.neuron.metagraph.axons[uid] for uid in self.miner_uids`
  - Do: Replace `self.neuron.metagraph.axons` with `[n.axon for n in self.neuron.metagraph.neurons]`.
  - 11.3 target: `bittensor.MetagraphNeuron.axon`
    ```python
    bittensor.MetagraphNeuron.axon (attribute)
    ```
  - What changes: Metagraph.axons is not in bittensor 11.3.
- [ ] **T161** line 83 · B-METAGRAPH — Metagraph constructor or attribute that 11.3 does not have
  - Code: `axons=[self.metagraph.axons[uid] for uid in self.miner_uids],`
  - Do: Replace `self.metagraph.axons` with `[n.axon for n in self.metagraph.neurons]`.
  - 11.3 target: `bittensor.MetagraphNeuron.axon`
    ```python
    bittensor.MetagraphNeuron.axon (attribute)
    ```
  - What changes: Metagraph.axons is not in bittensor 11.3.
- [ ] **T162** line 99 · B-METAGRAPH — Metagraph constructor or attribute that 11.3 does not have
  - Code: `axons=[self.metagraph.axons[uid] for uid in self.miner_uids],`
  - Do: Replace `self.metagraph.axons` with `[n.axon for n in self.metagraph.neurons]`.
  - 11.3 target: `bittensor.MetagraphNeuron.axon`
    ```python
    bittensor.MetagraphNeuron.axon (attribute)
    ```
  - What changes: Metagraph.axons is not in bittensor 11.3.
- [ ] **T163** line 111 · B-LOG-CONFIG — bittensor logging configuration
  - Code: `with self.assertLogs(bt.logging, level="WARNING") as cm:`
  - Do: Configure the standard library instead: logging.basicConfig(level=...) for your own code and logging.getLogger('bittensor').setLevel(...) for the SDK's logs.
  - What changes: bittensor.logging is not in 11.3; the SDK says: "use the standard `logging` module; the SDK logs under the 'bittensor' logger namespace".

## 9. Dependencies (1)

Last: declare what the migrated code imports, and pin bittensor 11.

### `requirements.txt`

- [ ] **T164** line 1 · declare the packages the scaffold imports
  - Code: `starlette>=0.30.0`
  - Do: Declare fastapi (the server), httpx (the client) in requirements.txt, and an ASGI server to run the app, such as uvicorn.
  - What changes: The generated scaffold imports packages bittensor 11.3 does not install: the server is a FastAPI app, the client sends with httpx, the models are pydantic models.
