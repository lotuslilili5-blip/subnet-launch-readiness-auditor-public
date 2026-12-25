# ---- extras/subtensor_api


#:groups extras/subtensor_api


class _Group:
    """One group of `SubtensorApi`, such as `api.queries`. In bittensor 10 each is a class of its own that
    copies its methods from the client."""

    def __init__(self, subtensor: Any, group: str):
        self._subtensor, self._group = subtensor, group
        for name in _GROUPS[group].split():
            if name not in _LEFT_OUT:
                setattr(self, name, getattr(subtensor, name))

    def __getattr__(self, name: str) -> Any:
        if name in _LEFT_OUT and name in _GROUPS[self._group].split():
            return getattr(self._subtensor, name)  # which says what to do instead
        raise AttributeError(f"{self._group!r} object has no attribute {name!r}")


class _Grouped:
    """What `SubtensorApi` leaves to its client: bittensor 10 copies these too, which would open the connection."""

    inner_subtensor: Any

    @property
    def substrate(self) -> Any:
        return self.inner_subtensor.substrate

    @substrate.setter
    def substrate(self, connection: Any) -> None:
        self.inner_subtensor.substrate = connection

    @property
    def v11(self) -> Any:
        return self.inner_subtensor.v11

    def __getattr__(self, name: str) -> Any:
        if name in _LEFT_OUT:
            return getattr(self.inner_subtensor, name)  # which says what to do instead
        raise AttributeError(f"{type(self).__name__!r} object has no attribute {name!r}")


#:take extras/subtensor_api/utils.py add_legacy_methods


#:take extras/subtensor_api/__init__.py SubtensorApi
