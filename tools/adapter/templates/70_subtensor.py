

# ---- core/subtensor.py and core/async_subtensor.py
#
# bittensor 10 has two copies of its client, a blocking and an awaiting one. Here every method is
# written once, as a recipe: `yield` marks a question to the chain, and a driver brings the answer.


class _At(str):
    """A block hash given in place of a block number (AsyncSubtensor's `block_hash`, `reuse_block`)."""


class _Together(tuple):
    """Questions that do not depend on each other; the awaiting client asks them side by side."""


def _blocking(recipe: Callable) -> Callable:
    """The recipe as an ordinary function: what it yields is the answer already."""

    @wraps(recipe)
    def call(*args: Any, **kwargs: Any) -> Any:
        running, answer = recipe(*args, **kwargs), None
        try:
            while True:
                answer = running.send(answer)
        except StopIteration as done:
            return done.value

    call.recipe = recipe
    return call


async def _answer(question: Any) -> Any:
    if isinstance(question, _Together):
        return await asyncio.gather(*map(_answer, question))
    return await question if inspect.isawaitable(question) else question


def _awaiting(recipe: Callable) -> Callable:
    """The recipe as a coroutine function: what it yields is awaited first."""

    @wraps(recipe)
    async def call(*args: Any, **kwargs: Any) -> Any:
        running = recipe(*args, **kwargs)
        try:
            question = next(running)
            while True:
                try:
                    answer = await _answer(question)
                except BaseException as error:
                    question = running.throw(error)
                else:
                    question = running.send(answer)
        except StopIteration as done:
            return done.value

    call.recipe = recipe
    return call


_BLOCK_ONLY = frozenset("get_block_hash get_ema_tao_inflow get_revealed_commitment metagraph wait_for_block".split())


def _awaiting_at(recipe: Callable) -> Callable:
    """`_awaiting` for AsyncSubtensor, whose methods take `block_hash` and `reuse_block` after `block`."""
    call = _awaiting(recipe)
    signature = inspect.signature(recipe)
    if "block" not in signature.parameters or "block_hash" in signature.parameters or recipe.__name__ in _BLOCK_ONLY:
        return call
    parameters = []
    for parameter in signature.parameters.values():
        parameters.append(parameter)
        if parameter.name == "block":
            parameters[-1] = parameter.replace(default=None)
            parameters.append(parameter.replace(name="block_hash", default=None, annotation="Optional[str]"))
            parameters.append(parameter.replace(name="reuse_block", default=False, annotation="bool"))
    signature = signature.replace(parameters=parameters)

    @wraps(recipe)
    async def call_at(*args: Any, **kwargs: Any) -> Any:
        given = signature.bind(*args, **kwargs)
        block_hash = given.arguments.pop("block_hash", None)
        reuse_block = given.arguments.pop("reuse_block", False)
        if block_hash is not None or reuse_block:
            found = await args[0].determine_block_hash(given.arguments.get("block"), block_hash, reuse_block)
            given.arguments["block"] = None if found is None else _At(found)
        return await call(*given.args, **given.kwargs)

    call_at.__signature__ = signature
    call_at.recipe = recipe
    return call_at


def _driven(drive: Callable) -> Callable:
    """Class decorator: every inherited recipe becomes a method, asked the way `drive` asks."""

    def dress(client: type) -> type:
        for base in reversed(client.__mro__[1:]):
            for name, recipe in vars(base).items():
                if inspect.isgeneratorfunction(recipe) and name not in vars(client):
                    setattr(client, name, drive(recipe))
        return client

    return dress


def _identity(stored: dict) -> ChainIdentity:
    """bittensor 10 reads every text that starts with `0x` as hex. Where that fails it has no answer at
    all, not even for the other identities of the chain; here such a text stays as it is."""
    fields = {}
    for name, value in stored.items():
        try:
            fields |= decode_hex_identity_dict({name: value})
        except ValueError:
            fields[name] = value
    return ChainIdentity.from_dict(fields)


class _Recipes:
    _awaits = False  # whether the driver awaits, for the few places where v10's two copies differ


class _ClientRecipes(_Recipes):
    def _number_of(self, block: Optional[int]) -> int:
        """The height that `block` stands for: none given means the head."""
        if isinstance(block, _At):
            return (yield self._chain.get_block_number(block))
        return block or (yield self.get_current_block())

    def _external_ip(self) -> Any:
        return asyncio.get_running_loop().run_in_executor(None, get_external_ip) if self._awaits else get_external_ip()

    def _pause(self, seconds: float) -> Any:
        return asyncio.sleep(seconds) if self._awaits else time.sleep(seconds)

    def _send(
        self,
        call: tuple[str, str, dict],
        wallet: Wallet,
        *,
        sign_with: str,
        mev_protection: bool,
        period: Optional[int],
        raise_error: bool,
        wait_for_inclusion: bool,
        wait_for_finalization: bool,
        calling_function: str,
    ) -> ExtrinsicResponse:
        """v10's `sign_and_send_extrinsic` for the calls this file makes itself: weights, axon info,
        commitments, transfers and registrations. bittensor 11 signs, sends and waits."""
        if mev_protection:
            raise ValueError(
                "Nothing was sent: bittensor_v10 does not carry mev_protection over. bittensor 11 has it as "
                "`shielded=True` for the calls that move funds."
            )
        response = ExtrinsicResponse(extrinsic_function=calling_function)
        waits = wait_for_inclusion or wait_for_finalization
        signer = getattr(wallet, sign_with)
        try:
            result = yield self._chain.submit(
                call,
                signer,
                period=period,
                wait_for_inclusion=wait_for_inclusion,
                wait_for_finalization=wait_for_finalization,
            )
            response.extrinsic = result.data.get("extrinsic", None if "refusal" in result.data else call)
            if result.success and not waits:
                fee = yield self._chain.estimate_fee((yield self._chain.compose(call)), signer, period=None)
        except Exception as error:
            # Once signed, the call may be on the chain, whatever went wrong after that. As under bittensor 10
            # the response holds it then: code that must not pay twice looks for it.
            for problem in (error, error.__cause__):
                response.extrinsic = response.extrinsic or getattr(problem, "extrinsic", None)
            if response.extrinsic is None or raise_error:
                raise
            response.success, response.message, response.error = False, format_error_message(error), error
            return response
        finally:
            # async-substrate-interface counts a key's transactions itself, and has not seen this one.
            forget = getattr(self._substrate, "clear_nonce_cache_for_account", None)
            if forget is not None:
                forget(signer.ss58_address)
        receipt = result.data.get("receipt")
        response.extrinsic_receipt = receipt and (_AsyncReceipt if self._awaits else _Receipt)(receipt)
        if result.success and not waits:
            response.extrinsic_fee = Balance.from_rao(fee.rao)
            response.message = "Not waiting for finalization or inclusion."
            logging.debug(response.message)
            return response
        if result.success:
            response.extrinsic_fee = Balance.from_rao(result.fee.rao)
            response.message = "Success"
            return response
        error = _refusal(result, waits)
        if raise_error:
            raise error if isinstance(error, Exception) else ChainError.from_error(error)
        response.success = False
        response.message = format_error_message(error)
        response.error = error
        return response

    def _connect(self, network: Optional[str], config: Optional[Config], log_verbose: bool, **options: Any) -> None:
        if config is None:
            config = self.config()
        self._config = deepcopy(config)
        self.chain_endpoint, self.network = self.setup_config(network, self._config)
        self.log_verbose = log_verbose
        self._check_and_log_network_settings()
        logging.debug(
            f"Connecting to network: [blue]{self.network}[/blue], "
            f"chain_endpoint: [blue]{self.chain_endpoint}[/blue]> ..."
        )
        self._options = options
        self._substrate: Any = None
        self._native: Any = None
        self._chain = (_Chain if self._awaits else _BlockingChain)(self.chain_endpoint, **options)

    @property
    def substrate(self) -> Any:
        """bittensor 10's own connection, for code that uses it directly. It needs the package
        async-substrate-interface, which bittensor 11 no longer brings."""
        if self._substrate is None:
            self._substrate = _open_substrate(self.chain_endpoint, self._awaits, **self._options)
        return self._substrate

    @substrate.setter
    def substrate(self, connection: Any) -> None:
        self._substrate = connection

    @property
    def v11(self) -> Any:
        """The bittensor 11 client for the same endpoint, for what this file does not carry over.
        The awaiting one opens like any bittensor 11 client: `async with subtensor.v11 as client:`."""
        if self._native is None:
            client = _sdk.Client if self._awaits else _sdk.SyncClient
            self._native = client(self.chain_endpoint, **{k: v for k, v in self._options.items() if v})
        return self._native

    def __getattr__(self, name: str) -> Any:
        if name not in _LEFT_OUT:
            raise AttributeError(f"{type(self).__name__!r} object has no attribute {name!r}")
        instead = _LEFT_OUT[name]
        client = "`async with subtensor.v11 as client:` opens" if self._awaits else "`subtensor.v11` is"
        raise AttributeError(
            f"bittensor_v10 does not carry {type(self).__name__}.{name} over."
            + (f" bittensor 11 has {instead}; {client} its client." if instead else "")
            + " `python3 -m auditor migrate scan` shows how to write it for bittensor 11."
        )


async def _ready(value: Any) -> Any:
    return value


def _reason(report: Any) -> Any:
    """Why a call failed in its block, in bittensor 10's words. Where it had none, in those of bittensor 11."""
    error = report.error_message
    if not error or error["type"] != "System":
        return error
    said = {"BadOrigin": "Bad origin", "CannotLookup": "Cannot lookup"}
    if error["name"] in said:
        return {**error, "docs": said[error["name"]]}
    for event in (one["event"] for one in report.triggered_events):
        if event["event_id"] == "ExtrinsicFailed" and "Token" in event["attributes"]["dispatch_error"]:
            return {**error, "name": "Token", "docs": event["attributes"]["dispatch_error"]["Token"]}
    return error


class _Receipt:
    """bittensor 11's report of a call in a block, read as bittensor 10's receipt."""

    def __init__(self, report: Any):
        self._report = report

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_"):  # also `_report` itself, in a copy that is only being made
            raise AttributeError(name)
        return _reason(self._report) if name == "error_message" else getattr(self._report, name)

    def __str__(self) -> str:
        return (
            f"{'Async' * isinstance(self, _AsyncReceipt)}ExtrinsicReceipt({self.extrinsic_hash}), "
            f"block_hash={self.block_hash}, block_number={self.block_number}), finalized={self.finalized})"
        )

    __repr__ = __str__

    def get_extrinsic_identifier(self) -> str:
        """Block and place in it, such as `134324-2`."""
        return f"{self._report.block_number}-{self._report.extrinsic_idx}"


class _AsyncReceipt(_Receipt):
    """The same from the awaiting client, where bittensor 10 has most of it behind `await`."""

    def __getattr__(self, name: str) -> Any:
        value = super().__getattr__(name)
        return value if name in ("extrinsic_hash", "block_hash", "block_number", "finalized") else _ready(value)

    async def get_extrinsic_identifier(self) -> str:
        return super().get_extrinsic_identifier()


def _refusal(result: Any, waits: bool) -> Union[dict, Exception]:
    """Why a call failed, in v10's form: a dict when it failed in a block, an exception before that."""
    refusal, receipt = result.data.get("refusal"), result.data.get("receipt")
    if refusal is not None:
        answer = getattr(refusal, "payload", None) or {}
        if "error" in answer and not waits:
            answer = answer["error"]["message"]  # all that v10 kept when it did not wait
        error = SubstrateRequestException(str(answer or refusal))
        return chain_error_from_substrate_exception(error) or error
    if receipt is not None and receipt.error_message:
        return _reason(receipt)
    error = result.error
    return {"type": "Module", "name": getattr(error, "name", None) or "UnknownError", "docs": [result.message]}


def _open_substrate(url: str, awaits: bool, fallback_endpoints=None, archive_endpoints=None, retry_forever=False):
    try:
        import async_substrate_interface as interface
        from async_substrate_interface import substrate_addons as addons
    except ImportError:
        raise ImportError(
            "Subtensor.substrate needs async-substrate-interface, which bittensor 11 does not bring: "
            "pip install 'async-substrate-interface>=2.0.4,<3'"
        ) from None
    options: dict[str, Any] = {
        "url": url,
        "ss58_format": SS58_FORMAT,
        "type_registry": TYPE_REGISTRY,
        "use_remote_preset": True,
        "chain_name": "Bittensor",
    }
    if not (fallback_endpoints or archive_endpoints or retry_forever):
        return (interface.AsyncSubstrateInterface if awaits else interface.SubstrateInterface)(**options)
    return (addons.RetryAsyncSubstrate if awaits else addons.RetrySyncSubstrate)(
        **options, fallback_chains=fallback_endpoints, archive_nodes=archive_endpoints, retry_forever=retry_forever
    )


#:recipes core/subtensor.py Subtensor _SubtensorRecipes(_ClientRecipes) core/async_subtensor.py AsyncSubtensor


#:left-out


#:names core/subtensor.py Subtensor
@_driven(_blocking)
class Subtensor(SubtensorMixin, _SubtensorRecipes):
    """bittensor 10's blocking client."""

    def __init__(
        self,
        network: Optional[str] = None,
        config: Optional[Config] = None,
        log_verbose: bool = False,
        fallback_endpoints: Optional[list[str]] = None,
        retry_forever: bool = False,
        archive_endpoints: Optional[list[str]] = None,
        mock: bool = False,
    ):
        self._connect(
            network,
            config,
            log_verbose,
            fallback_endpoints=fallback_endpoints,
            archive_endpoints=archive_endpoints,
            retry_forever=retry_forever,
        )
        if not mock:
            self._chain.open()
        if self.log_verbose:
            logging.set_trace()
            logging.info(f"Connected to {self.network} network and {self.chain_endpoint}.")

    def close(self) -> None:
        for name in ("_chain", "_substrate", "_native"):  # a test may build one without __init__
            connection = getattr(self, name, None)
            if connection is not None:
                connection.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()

    @property
    def block(self) -> int:
        return self.get_current_block()

    def determine_block_hash(self, block: Optional[int]) -> Optional[str]:
        return None if block is None else self.get_block_hash(block=block)


#:names core/async_subtensor.py AsyncSubtensor
@_driven(_awaiting_at)
class AsyncSubtensor(SubtensorMixin, _SubtensorRecipes):
    """bittensor 10's awaiting client."""

    _awaits = True

    def __init__(
        self,
        network: Optional[str] = None,
        config: Optional[Config] = None,
        log_verbose: bool = False,
        fallback_endpoints: Optional[list[str]] = None,
        retry_forever: bool = False,
        archive_endpoints: Optional[list[str]] = None,
        websocket_shutdown_timer: Optional[float] = 5.0,
        mock: bool = False,
    ):
        self._connect(
            network,
            config,
            log_verbose,
            fallback_endpoints=fallback_endpoints,
            archive_endpoints=archive_endpoints,
            retry_forever=retry_forever,
        )
        if self.log_verbose:
            logging.set_trace()
            logging.info(f"Connected to {self.network} network and {self.chain_endpoint}.")

    if TYPE_CHECKING:

        def __getattribute__(self, name: str) -> Any: ...

    async def initialize(self) -> Self:
        logging.info(f"[magenta]Connecting to Substrate:[/magenta] [blue]{self}[/blue][magenta]...[/magenta]")
        try:
            await self._chain.open()
        except ConnectionError as error:
            logging.error(
                "[red]Error[/red]: Connection refused when connecting to substrate. "
                f"Verify your chain and network settings: {self}. Error: {error}"
            )
            raise
        return self

    async def close(self) -> None:
        for name in ("_chain", "_substrate", "_native"):  # a test may build one without __init__
            connection = getattr(self, name, None)
            if connection is not None:
                await connection.close()

    async def __aenter__(self) -> Self:
        return await self.initialize()

    async def __aexit__(self, exc_type, exc_val, exc_tb) -> None:
        await self.close()

    @property
    async def block(self) -> int:
        return await self.get_current_block()

    async def determine_block_hash(
        self, block: Optional[int] = None, block_hash: Optional[str] = None, reuse_block: bool = False
    ) -> Optional[str]:
        if isinstance(block, _At):
            return block
        if block is not None and block_hash is not None:
            retrieved_block_hash = await self.get_block_hash(block)
            if retrieved_block_hash != block_hash:
                raise ValueError(
                    "You have supplied a `block_hash` and a `block`, but the block does not map to the same hash as "
                    f"the one you supplied. You supplied `block_hash={block_hash}` for `block={block}`, but this block"
                    f"maps to the block hash {retrieved_block_hash}."
                )
            return retrieved_block_hash
        if block_hash is not None:
            return block_hash
        if block is not None and reuse_block:
            raise ValueError("Cannot specify both reuse_block and block")
        if block is not None:
            return await self.get_block_hash(block)
        return self._chain.last_block_hash if reuse_block else None

    async def sim_swap(
        self,
        origin_netuid: int,
        destination_netuid: int,
        amount: Balance,
        block_hash: Optional[str] = None,
        *,
        block: Optional[int] = None,
    ) -> SimSwapResult:
        at = _At(block_hash or await self.determine_block_hash(block) or await self._chain.get_chain_head())
        return await _awaiting(_SubtensorRecipes.sim_swap)(self, origin_netuid, destination_netuid, amount, at)


#:take core/async_subtensor.py get_async_subtensor
