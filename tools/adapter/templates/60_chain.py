

# ---- The chain: bittensor 10's questions, answered by bittensor 11's RpcSubstrate


class ScaleType:
    """A stored value as bittensor 10 hands it out: `.value` is plain Python, the rest reads through it."""

    __slots__ = ("value",)
    __hash__ = None

    def __init__(self, value: Any):
        self.value = value

    @property
    def value_serialized(self) -> Any:
        return self.value

    @property
    def value_object(self) -> Any:
        value = self.value
        if isinstance(value, dict):
            return {name: ScaleType(item) for name, item in value.items()}
        if isinstance(value, tuple):
            return tuple(ScaleType(item) for item in value)
        if isinstance(value, list):
            return [ScaleType(item) if isinstance(item, dict) else item for item in value]
        return value

    def serialize(self) -> Any:
        return self.value

    decode = serialize

    def __repr__(self):
        return f"<ScaleType(value={self.value})>"

    def __str__(self):
        return str(self.value)

    def __getitem__(self, item):
        return self.value_object[item]

    def __iter__(self):
        return iter(self.value_object)

    def __len__(self):
        if isinstance(self.value, (list, bytes, bytearray)):
            return len(self.value)
        raise TypeError(f"object of type {type(self.value).__name__!r} has no len()")

    def __bool__(self):
        # Only an empty list is falsy: a stored 0, False or None is not. Ask `.value`.
        return not isinstance(self.value, (list, bytes, bytearray)) or len(self.value) > 0

    def __index__(self):
        if type(self.value) is int:
            return self.value
        raise TypeError(f"{type(self.value).__name__!r} object cannot be interpreted as an integer")

    def __eq__(self, other):
        return self.value == getattr(other, "value_serialized", other)

    def __lt__(self, other):
        return self.value < getattr(other, "value_serialized", other)

    def __le__(self, other):
        return self.value <= getattr(other, "value_serialized", other)

    def __gt__(self, other):
        return self.value > getattr(other, "value_serialized", other)

    def __ge__(self, other):
        return self.value >= getattr(other, "value_serialized", other)


class QueryMapResult:
    """The pairs of a storage map. As in bittensor 10, `.records` holds the first page until the
    result has been read to its end; iterate, or call `retrieve_all_records()`."""

    def __init__(self, pairs: Iterable[tuple], page_size: int = 100):
        self._pairs = [[key, value] for key, value in pairs]
        self._read = 0
        self.page_size = page_size
        self.records = self._pairs[:page_size]

    @property
    def loading_complete(self) -> bool:
        return self._read >= len(self._pairs)

    def __iter__(self):
        return self

    def __next__(self):
        if self.loading_complete:
            raise StopIteration
        if self._read >= len(self.records):
            self.records.extend(self._pairs[self._read : self._read + self.page_size])
        self._read += 1
        return self._pairs[self._read - 1]

    def __getitem__(self, item):
        return self.records[item]

    def retrieve_all_records(self) -> list:
        for _ in self:
            pass
        return self.records


class AsyncQueryMapResult(QueryMapResult):
    def __aiter__(self):
        return self

    async def __anext__(self):
        try:
            return next(self)
        except StopIteration:
            raise StopAsyncIteration from None

    async def retrieve_all_records(self) -> list:
        return super().retrieve_all_records()


class StorageKey(NamedTuple):
    pallet: str
    storage_function: str
    params: list


class _ConnectionFailed(SubstrateRequestException, ConnectionError):
    """The endpoint did not answer: caught by code that expects either class."""


class _Runtime:
    """What the chain's metadata says exists, in the shapes bittensor 10 looks it up in."""

    metadata_v15 = True

    def __init__(self, metadata: Any):
        self.storage = {pallet.name: {item.name for item in pallet.storage} for pallet in metadata.pallets}
        self.constants = {(pallet.name, name) for pallet in metadata.pallets for name in pallet.constants}
        self.calls = {
            (pallet.name, call.name): {argument.name: argument.type_ident for argument in call.args}
            for pallet in metadata.pallets
            for call in pallet.calls
        }
        self.runtime_api_map = {api.name: {name: name for name in api.methods} for api in metadata.runtime_apis}


class _CallFunction(NamedTuple):
    parameters: dict

    def get_param_info(self) -> dict:
        return dict(self.parameters)


def _plain(value: Any) -> Any:
    """Parameters as Python's own numbers and lists; bittensor 11 refuses numpy's."""
    if isinstance(value, (list, tuple)):
        return type(value)(map(_plain, value)) if type(value) in (list, tuple) else [_plain(v) for v in value]
    if isinstance(value, dict):
        return {name: _plain(item) for name, item in value.items()}
    if isinstance(value, ScaleType):
        return value.value
    if hasattr(value, "tolist"):
        return value.tolist()
    return int(value) if isinstance(value, float) else value


def _texts(value: Any) -> Any:
    """Stored bytes are text if they can be, else hex. bittensor 11 also gives hex for a text that itself
    starts with `0x`, such as somebody's address; bittensor 10 gives the text, and so does this."""
    if isinstance(value, str):
        if not value.startswith("0x3078"):
            return value
        try:
            return bytes.fromhex(value[2:]).decode()
        except ValueError:
            return value
    if isinstance(value, dict):  # `Raw5` and the like hold bytes of a fixed number: hex in both
        fixed = {name for name in value if re.fullmatch(r"Raw\d+", str(name))}
        return {_texts(name): item if name in fixed else _texts(item) for name, item in value.items()}
    return type(value)(map(_texts, value)) if type(value) in (list, tuple) else value


def _as_v10(error: Exception) -> Exception:
    """The error bittensor 10 would have raised in its place."""
    cause = error.__cause__ if isinstance(error, _sdk.BittensorError) and error.__cause__ else error
    kinds = {kind.__name__ for kind in type(cause).__mro__}
    if "StateDiscardedError" in kinds:
        return StateDiscardedError(cause.block_hash)
    if "BlockNotFound" in kinds:
        return BlockNotFound(str(error))
    if isinstance(error, _sdk.RpcConnectionError):
        return _ConnectionFailed(str(error))
    if isinstance(error, _sdk.BittensorError) or "SubstrateRequestException" in kinds:
        return SubstrateRequestException(str(error))
    return error


def _block_log(log: str) -> ScaleType:
    """An entry of a block header's digest as bittensor 10 decodes it: `{"Seal": (engine, data)}`."""
    raw = bytes.fromhex(log.removeprefix("0x"))
    kind = {0: "Other", 4: "Consensus", 5: "Seal", 6: "PreRuntime", 8: "RuntimeEnvironmentUpdated"}.get(raw[0])
    if len(raw) == 1 or kind is None:
        return ScaleType(kind or log)
    engine, rest = (b"", raw[1:]) if kind == "Other" else (raw[1:5], raw[5:])
    data = rest[(1, 2, 4, 5)[rest[0] & 0b11] :]  # without its compact length
    try:
        shown = data.decode()
    except ValueError:
        shown = "0x" + data.hex()
    return ScaleType({kind: ("0x" + engine.hex(), shown) if engine else shown})


class _Rpc(getattr(_sdk, "RpcSubstrate", object)):
    """bittensor 11's connection. Its results leave out what was signed, the receipt and the node's own
    words for a refusal; these hooks add them. Should they ever stop being called, `_send` and
    `_refusal` do without."""

    async def _submit_and_report(self, extrinsic: Any, **options: Any) -> Any:
        try:
            result = await super()._submit_and_report(extrinsic, **options)
        except Exception as error:
            error.extrinsic = extrinsic
            raise
        result.data["extrinsic"] = extrinsic
        return result

    def _result_from_report(self, report: Any, waited: bool) -> Any:
        result = super()._result_from_report(report, waited)
        result.data["receipt"] = report if waited else None
        return result

    def _failed_submit(self, error: Exception, *args: Any, **kwargs: Any) -> Any:
        result = super()._failed_submit(error, *args, **kwargs)
        result.data["refusal"] = error
        return result


class _Chain:
    """The part of async-substrate-interface that bittensor 10 used, over one RpcSubstrate."""

    maps = AsyncQueryMapResult

    def __init__(self, url: str, fallback_endpoints=None, archive_endpoints=None, retry_forever=False):
        self.url = url
        self.last_block_hash: Optional[str] = None
        self._options = {
            "fallback_endpoints": list(fallback_endpoints or []),
            "archive_endpoints": list(archive_endpoints or []),
            "retry_forever": retry_forever,
        }
        self._rpc: Any = None
        self._loop: Any = None
        self._opening: Any = None
        self._runtimes: dict[int, _Runtime] = {}

    async def open(self) -> Any:
        """The connection, opened on first use and again on another event loop or in a forked child."""
        loop = asyncio.get_running_loop()
        if self._loop is not loop:
            self._left_behind = self._rpc  # it belongs to the other loop: neither used nor closed here
            self._loop, self._opening, self._rpc = loop, asyncio.Lock(), None
        async with self._opening:
            if self._rpc is None:
                rpc = _Rpc(self.url, **self._options)
                try:
                    await rpc.connect()
                except Exception as error:
                    raise _as_v10(error) from error
                self._rpc = rpc
        return self._rpc

    async def close(self) -> None:
        rpc, self._rpc = self._rpc, None
        if rpc is not None and self._loop is asyncio.get_running_loop():
            await rpc.close()

    async def _ask(self, question: str, *arguments: Any, **options: Any) -> Any:
        rpc = await self.open()
        try:
            return await getattr(rpc, question)(*arguments, **options)
        except Exception as error:
            translated = _as_v10(error)
            if translated is error:
                raise
            raise translated from error

    async def _ask_storage(self, question: str, module: str, item: str, params: Any, block_hash: Optional[str]) -> Any:
        self.last_block_hash = block_hash or self.last_block_hash
        try:
            return _texts(
                await self._ask(question, module, item, _plain(params if params is not None else []), block_hash)
            )
        except ValueError as error:
            if type(error).__name__ != "StorageFunctionNotFound":
                raise
            if module not in (await self.init_runtime(block_hash)).storage:
                raise SubstrateRequestException(f'Pallet "{module}" not found') from error
            raise StorageFunctionNotFound(f'Storage function "{module}.{item}" not found') from error

    async def query(self, module: str, storage_function: str, params=None, block_hash=None) -> ScaleType:
        return ScaleType(await self._ask_storage("query", module, storage_function, params, block_hash))

    async def query_map(self, module: str, storage_function: str, params=None, block_hash=None, page_size=100):
        pairs = await self._ask_storage("query_map", module, storage_function, params, block_hash)
        return self.maps(pairs, page_size)

    def create_storage_key(self, pallet: str, storage_function: str, params=None, block_hash=None) -> StorageKey:
        return StorageKey(pallet, storage_function, params or [])

    async def query_multi(self, storage_keys: list[StorageKey], block_hash=None) -> list[tuple[StorageKey, Any]]:
        if not storage_keys:
            return []
        module, item, _ = storage_keys[0]
        values = await self._ask_storage("query_batch", module, item, [key.params for key in storage_keys], block_hash)
        return list(zip(storage_keys, values))

    async def runtime_call(self, api: str, method: str, params=None, block_hash=None) -> Any:
        self.last_block_hash = block_hash or self.last_block_hash
        return _texts(await self._ask("runtime_call", api, method, _plain(params or []), block_hash))

    async def compose(self, call: tuple[str, str, dict]) -> Any:
        if call[2].get("value", 0) < 0:  # an amount, which bittensor 10 refused in these words
            raise OverflowError("can't convert negative int to unsigned")
        return await self._ask("compose", call)

    async def submit(self, call: tuple[str, str, dict], keypair: Any, **options: Any) -> Any:
        return await self._ask("submit", await self.compose(call), keypair, **options)

    async def estimate_fee(self, composed: Any, keypair: Any, **options: Any) -> Any:
        return await self._ask("estimate_fee", composed, keypair, **options)

    async def get_constant(self, module_name: str, constant_name: str, block_hash=None) -> Optional[ScaleType]:
        value = await self._ask("constant", module_name, constant_name, block_hash)
        if value is None and (module_name, constant_name) not in (await self.init_runtime(block_hash)).constants:
            return None
        return ScaleType(_texts(value))

    async def get_chain_head(self) -> str:
        self.last_block_hash = await self._ask("block_hash")
        return self.last_block_hash

    async def get_block_hash(self, block_id: Optional[int]) -> Optional[str]:
        if block_id is None:
            return await self.get_chain_head()
        try:
            return await self._ask("block_hash", int(block_id))
        except BlockNotFound:
            return None

    async def get_block_number(self, block_hash: Optional[str] = None) -> int:
        if block_hash is None:
            return await self._ask("block_number")
        block = await self._ask("get_block", None, block_hash)
        return block["header"]["number"]

    async def get_block(self, block_hash=None, block_number=None, ignore_decoding_errors=False) -> Optional[dict]:
        block = await self._ask("get_block", block_number, block_hash)
        if block is None:
            return None
        extrinsics = [None if item is None else ScaleType(_texts(item)) for item in block["extrinsics"]]
        logs = [_block_log(log) for log in block["header"]["digest"]["logs"]]
        return {"extrinsics": extrinsics, "header": {**block["header"], "digest": {"logs": logs}}}

    async def get_block_handler(self, block_hash, header_only=False, subscription_handler=None) -> Any:
        async for block in (await self.open()).blocks():
            answer = subscription_handler(block)
            if answer is not None:
                return answer

    async def rpc_request(self, method: str, params: Optional[list], block_hash: Optional[str] = None) -> dict:
        request = [*(params or []), *([block_hash] if block_hash else [])]
        try:
            return {"jsonrpc": "2.0", "result": await (await self.open()).raw.rpc_request(method, request)}
        except Exception as error:
            raise _as_v10(error) from error

    async def init_runtime(self, block_hash: Optional[str] = None) -> _Runtime:
        version = await self._ask("spec_version", block_hash)
        if version not in self._runtimes:
            self._runtimes[version] = _Runtime(await (await self.open()).raw.metadata_ir(block_hash))
        return self._runtimes[version]

    async def get_metadata_storage_function(self, module_name: str, storage_name: str, block_hash=None) -> Optional[str]:
        items = (await self.init_runtime(block_hash)).storage.get(module_name, ())
        return storage_name if storage_name in items else None

    async def get_metadata_call_function(self, module_name: str, call_function_name: str, block_hash=None):
        parameters = (await self.init_runtime(block_hash)).calls.get((module_name, call_function_name))
        return None if parameters is None else _CallFunction(parameters)


class _Loop:
    """One background thread per process, whose event loop answers the blocking client."""

    _guard = threading.Lock()
    _loop: Optional[asyncio.AbstractEventLoop] = None

    @classmethod
    def run(cls, work: Any) -> Any:
        with cls._guard:
            if cls._loop is None:
                cls._loop = asyncio.new_event_loop()
                threading.Thread(target=cls._loop.run_forever, name="bittensor_v10", daemon=True).start()
        future = asyncio.run_coroutine_threadsafe(work, cls._loop)
        try:
            return future.result()
        except BaseException:
            future.cancel()  # Ctrl-C while waiting
            raise

    @classmethod
    def start_over(cls) -> None:
        """In a forked child: the thread did not come along, and the connections are the parent's."""
        cls._guard, cls._left_behind, cls._loop = threading.Lock(), cls._loop, None


if not _ON_V10 and hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=_Loop.start_over)


class _BlockingChain:
    """The same chain for code that does not await."""

    def __init__(self, *args: Any, **kwargs: Any):
        self._chain = _Chain(*args, **kwargs)
        self._chain.maps = QueryMapResult

    def __getattr__(self, name: str) -> Any:
        member = getattr(self._chain, name)
        if not inspect.iscoroutinefunction(member):
            return member
        return lambda *args, **kwargs: _Loop.run(member(*args, **kwargs))
