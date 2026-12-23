# Bittensor 11 migration: automatic rewrite

`work` · bittensor 10.5.0 -> 11.3.16 · written

| Findings before | Rewritten | Not rewritten | Left for tasks | Files changed |
|---:|---:|---:|---:|---:|
| 40 | 6 | 1 | 33 | 2 |

## Rewritten

### `neurons/miner.py` (5)

- L56 `self.subtensor.get_current_block()` -> `self.subtensor.block`
- L31 `bt.logging.info(f"Miner ready on netuid {config.netuid}")` -> `logger.info(f"Miner ready on netuid {config.netuid}")`
- L35 `bt.logging.debug(f"Reversed {len(synapse.text)} characters for {synapse.dendrite.hotkey}")` -> `logger.debug(f"Reversed {len(synapse.text)} characters for {synapse.dendrite.hotkey}")`
- L54 `bt.logging.success(f"Serving on port {self.axon.port}")` -> `logger.info(f"Serving on port {self.axon.port}")` (level changed: success -> info)
- L59 `bt.logging.trace(f"Metagraph synced at block {block}")` -> `logger.debug(f"Metagraph synced at block {block}")` (level changed: trace -> debug)
- added: `import logging`, `logger = logging.getLogger(__name__)`

### `neurons/validator.py` (1)

- L61 `bt.logging.error(f"set_weights failed: {message}")` -> `logger.error(f"set_weights failed: {message}")`
- added: `import logging`, `logger = logging.getLogger(__name__)`

## Not rewritten

### 33 other finding(s) still need work; the pin changes last (1)

- `requirements.txt:1` A-DEP-PIN `bittensor==10.5.0`

## Follow-up

- **B-LOG-SETUP** `neurons/miner.py`: No standard library logging setup was found in neurons/miner.py, neurons/validator.py or the local modules they import; the rewritten log calls show nothing below WARNING until the program configures logging.
  Configure logging where the miner and validator start, e.g. logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"). The rewritten calls log through the standard library, which shows nothing below WARNING until it is configured; bittensor 10 showed INFO and DEBUG once switched on.

## Left for tasks

33 findings in tiers B, C and U need hand work: `python3 -m auditor migrate scan work` lists them with their targets.

## Scaffold

bittensor 11.3 replacements for the Synapse protocol: request and response models, a FastAPI router whose routes verify each request's signature before anything else, and an httpx client that signs exactly what it sends. Each file offered here compiled, scanned clean against 11.3 and passed the integrity check that `migrate verify` repeats; none of it was run.

New files (written):

- `reverse_subnet/protocol_v11.py` (models from `reverse_subnet/protocol.py`)
- `reverse_subnet/protocol_v11_server.py` (server from `reverse_subnet/protocol.py`)
- `reverse_subnet/protocol_v11_client.py` (client from `reverse_subnet/protocol.py`)

### Scaffold tasks (5)

#### forward (1)

- `neurons/miner.py:33` Port forward into Handlers.reverse (reverse_subnet/protocol_v11_server.py): it receives a ReverseRequest and the verified caller, and returns a ReverseResponse.

#### blacklist (1)

- `neurons/miner.py:38` Port blacklist into check_caller (reverse_subnet/protocol_v11_server.py). check_caller already refuses unregistered hotkeys and, unless require_validator_permit=False, hotkeys without a validator permit; add any other rule it had (a minimum stake, an allow list).

#### priority (1)

- `neurons/miner.py:47` priority has no replacement: bittensor 11.3 has no request priority queue. If it ranked callers by stake, limit concurrent requests in your server instead.

#### call-site (1)

- `neurons/validator.py:43` Replace this dendrite call with `await query_reverse(wallet, neurons, ReverseRequest(...), timeout=12)` from reverse_subnet/protocol_v11_client.py; it returns one ReverseResponse or None per neuron. The call passed deserialize=True: apply your port of Reverse.deserialize to each response.

#### deserialize (1)

- `reverse_subnet/protocol.py:14` Reverse.deserialize was not copied: query_reverse() returns ReverseResponse objects; port deserialize() as a function over them.

## Diff

Lines that look like keys or seed phrases are shown as <redacted>; --diff FILE writes the exact patch.

```diff
--- a/neurons/miner.py
+++ b/neurons/miner.py
@@ -7,6 +7,9 @@
 import bittensor as bt
 
 from reverse_subnet.protocol import Reverse
+import logging
+
+logger = logging.getLogger(__name__)
 
 
 def get_config() -> bt.Config:
@@ -28,11 +31,11 @@
         self.metagraph = self.subtensor.metagraph(config.netuid)
         self.axon = bt.Axon(wallet=self.wallet, config=config)
         self.axon.attach(forward_fn=self.forward, blacklist_fn=self.blacklist, priority_fn=self.priority)
-        bt.logging.info(f"Miner ready on netuid {config.netuid}")
+        logger.info(f"Miner ready on netuid {config.netuid}")
 
     async def forward(self, synapse: Reverse) -> Reverse:
         synapse.reversed_text = synapse.text[::-1]
-        bt.logging.debug(f"Reversed {len(synapse.text)} characters for {synapse.dendrite.hotkey}")
+        logger.debug(f"Reversed {len(synapse.text)} characters for {synapse.dendrite.hotkey}")
         return synapse
 
     async def blacklist(self, synapse: Reverse) -> typing.Tuple[bool, str]:
@@ -51,12 +54,12 @@
     def run(self) -> None:
         self.axon.serve(netuid=self.config.netuid, subtensor=self.subtensor)
         self.axon.start()
-        bt.logging.success(f"Serving on port {self.axon.port}")
+        logger.info(f"Serving on port {self.axon.port}")
         while True:
-            block = self.subtensor.get_current_block()
+            block = self.subtensor.block
             if block % 100 == 0:
                 self.metagraph.sync(subtensor=self.subtensor)
-                bt.logging.trace(f"Metagraph synced at block {block}")
+                logger.debug(f"Metagraph synced at block {block}")
             time.sleep(12)
 
 
--- a/neurons/validator.py
+++ b/neurons/validator.py
@@ -8,6 +8,9 @@
 import bittensor as bt
 
 from reverse_subnet.protocol import Reverse
+import logging
+
+logger = logging.getLogger(__name__)
 
 
 def get_config() -> bt.Config:
@@ -58,7 +61,7 @@
                     wait_for_inclusion=True,
                 )
                 if not success:
-                    bt.logging.error(f"set_weights failed: {message}")
+                    logger.error(f"set_weights failed: {message}")
             await asyncio.sleep(60)
             metagraph = await subtensor.metagraph(config.netuid)
 
--- /dev/null
+++ b/reverse_subnet/protocol_v11.py
@@ -0,0 +1,23 @@
+# slra-scaffold/2 models from reverse_subnet/protocol.py
+"""Request and response models replacing the bittensor 10 Synapse classes in reverse_subnet/protocol.py.
+
+bittensor 11.3 has no Synapse. For Reverse, the validator sends a ReverseRequest and the
+miner answers with a ReverseResponse, as JSON bodies signed with bittensor.http_auth
+(see the _server and _client modules beside this one). Generated by `python3 -m auditor
+migrate apply --scaffold`; check each model against the scaffold tasks in its report.
+"""
+
+import pydantic
+import typing
+
+
+class ReverseRequest(pydantic.BaseModel):
+    """What the validator sends (bittensor 10: Reverse, reverse_subnet/protocol.py:8)."""
+
+    text: str
+
+
+class ReverseResponse(pydantic.BaseModel):
+    """What the miner returns (bittensor 10: Reverse, reverse_subnet/protocol.py:8)."""
+
+    reversed_text: typing.Optional[str] = None
--- /dev/null
+++ b/reverse_subnet/protocol_v11_server.py
@@ -0,0 +1,129 @@
+# slra-scaffold/2 server from reverse_subnet/protocol.py
+"""bittensor 11.3 HTTP endpoint replacing the bittensor 10 axon for reverse_subnet/protocol.py.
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
+from .protocol_v11 import ReverseRequest, ReverseResponse
+
+
+class Handlers(Protocol):
+    """Your miner's code: one method per route, called only for verified, allowed callers."""
+
+    async def reverse(self, request: ReverseRequest, caller: bittensor.http_auth.Caller) -> ReverseResponse:
+        """Port of neurons/miner.py:33 forward."""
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
+    Replaces the bittensor 10 blacklist functions (neurons/miner.py:38 blacklist): port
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
+    """The routes for the Synapses of reverse_subnet/protocol.py; each verifies the request first."""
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
+    @router.post("/reverse")
+    async def reverse(request: Request) -> Response:
+        raw = await request.body()
+        headers = {name.lower(): value for name, value in request.headers.items()}
+        try:
+            caller = bittensor.http_auth.verify(
+                headers,
+                raw,
+                method="POST",
+                path="/reverse",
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
+            payload = ReverseRequest.model_validate_json(raw)
+        except pydantic.ValidationError as error:
+            return JSONResponse({"error": str(error)}, status_code=422)
+        result = await handlers.reverse(payload, caller)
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
+++ b/reverse_subnet/protocol_v11_client.py
@@ -0,0 +1,62 @@
+# slra-scaffold/2 client from reverse_subnet/protocol.py
+"""bittensor 11.3 client replacing the bittensor 10 dendrite for reverse_subnet/protocol.py.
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
+from .protocol_v11 import ReverseRequest, ReverseResponse
+
+# bittensor 10's dendrite default, in seconds
+DEFAULT_TIMEOUT = 12.0
+
+
+async def query_reverse(
+    wallet: bittensor.Wallet,
+    neurons: Sequence[bittensor.MetagraphNeuron],
+    request: ReverseRequest,
+    *,
+    timeout: float = DEFAULT_TIMEOUT,
+) -> list[Optional[ReverseResponse]]:
+    """Send ``request`` to each neuron; one ReverseResponse or None per neuron, in order.
+
+    Replaces ``dendrite(axons=..., synapse=Reverse(...))``.
+    """
+    body = request.model_dump_json().encode()
+    async with httpx.AsyncClient(timeout=timeout) as client:
+        sends = (_send_reverse(client, wallet, neuron, body) for neuron in neurons)
+        return list(await asyncio.gather(*sends))
+
+
+async def _send_reverse(
+    client: httpx.AsyncClient,
+    wallet: bittensor.Wallet,
+    neuron: bittensor.MetagraphNeuron,
+    body: bytes,
+) -> Optional[ReverseResponse]:
+    if neuron.axon is None:
+        return None
+    headers = bittensor.http_auth.sign(wallet, method="POST", path="/reverse", body=body, receiver_ss58=neuron.hotkey)
+    headers["Content-Type"] = "application/json"
+    try:
+        response = await client.post(f"http://{neuron.axon}/reverse", content=body, headers=headers)
+    except httpx.HTTPError:
+        return None
+    if response.status_code != 200:
+        return None
+    try:
+        return ReverseResponse.model_validate_json(response.content)
+    except pydantic.ValidationError:
+        return None
```
