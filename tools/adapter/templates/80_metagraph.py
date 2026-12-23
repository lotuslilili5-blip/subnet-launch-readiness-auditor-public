

# ---- core/metagraph.py


class _Unpickler(pickle.Unpickler):
    """Reads metagraph files that bittensor 10 saved, too."""

    def find_class(self, module: str, name: str) -> Any:
        return globals()[name] if V10_PATHS.get(name) == module else super().find_class(module, name)


#:take core/metagraph.py METAGRAPH_STATE_DICT_NDARRAY_KEYS get_save_dir latest_block_path MetagraphMixin NonTorchMetagraph


#:recipes core/metagraph.py Metagraph _MetagraphRecipes(_Recipes) core/metagraph.py AsyncMetagraph


#:names core/metagraph.py Metagraph AsyncMetagraph
@_driven(_blocking)
class Metagraph(_MetagraphRecipes, NonTorchMetagraph):
    """bittensor 10's metagraph for a blocking client."""

    def __init__(
        self,
        netuid: int,
        mechid: int = 0,
        network: str = DEFAULT_NETWORK,
        lite: bool = True,
        sync: bool = True,
        subtensor: Optional[Subtensor] = None,
    ):
        super().__init__(netuid, mechid, network, lite, sync, subtensor)
        if self.should_sync:
            self.sync()


@_driven(_awaiting)
class AsyncMetagraph(_MetagraphRecipes, NonTorchMetagraph):
    """bittensor 10's metagraph for an awaiting client."""

    _awaits = True

    async def __aenter__(self) -> Self:
        if self.should_sync:
            await self.sync(block=None, lite=self.lite, subtensor=self.subtensor)
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb) -> None:
        pass


#:take core/metagraph.py async_metagraph
