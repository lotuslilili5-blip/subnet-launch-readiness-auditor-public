

# ---- utils/btlogging


#:names - Fore Back Style TransitionNotAllowed State StateMachine
class _Colours:
    """The colour codes that colorama gives v10."""

    def __init__(self, **codes: int):
        for name, code in codes.items():
            setattr(self, name, f"\033[{code}m")


Fore = _Colours(RED=31, GREEN=32, YELLOW=33, BLUE=34, MAGENTA=35, WHITE=37, RESET=39)
Back = _Colours(RED=41, RESET=49)
Style = _Colours(BRIGHT=1, RESET_ALL=0)


class TransitionNotAllowed(Exception):
    pass


class State:
    """The part of python-statemachine that LoggingMachine uses."""

    def __init__(self, initial: bool = False):
        self.initial = initial

    def __set_name__(self, owner, name):
        self.name = self.id = self.value = name

    def __repr__(self):
        return f"State({self.name!r}, id={self.id!r}, value={self.value!r}, initial={self.initial})"

    def to(self, target: State) -> _Event:
        return _Event({self: target})


class _Event:
    def __init__(self, moves: dict):
        self.moves = moves

    def __or__(self, other: _Event) -> _Event:
        return _Event({**self.moves, **other.moves})

    def __set_name__(self, owner, name):
        self.name = name

    def __get__(self, machine, owner):
        return self if machine is None else functools.partial(machine._send, self)


class StateMachine:
    def __init__(self):
        states = [value for value in vars(type(self)).values() if isinstance(value, State)]
        self.current_state = next(state for state in states if state.initial)
        self._events: deque = deque()
        self._busy = False

    @property
    def current_state_value(self) -> str:
        return self.current_state.value

    def _send(self, event: _Event) -> None:
        # An event sent from a hook waits until the running one is done.
        self._events.append(event)
        if self._busy:
            return
        self._busy = True
        try:
            while self._events:
                self._run(self._events.popleft())
        finally:
            self._events.clear()
            self._busy = False

    def _run(self, event: _Event) -> None:
        source = self.current_state
        if source not in event.moves:
            raise TransitionNotAllowed(f"Can't {event.name} when in {source.name}.")
        nothing = lambda *args: None  # noqa: E731
        self.before_transition(event.name, source)
        getattr(self, f"before_{event.name}", nothing)()
        self.current_state = event.moves[source]
        getattr(self, f"after_{event.name}", nothing)()
        self.after_transition(event.name, self.current_state)


#:take utils/btlogging/defines.py *
#:take utils/btlogging/format.py TRACE_LEVEL_NUM SUCCESS_LEVEL_NUM _trace _success
if not (_ON_V10 and hasattr(stdlogging, "TRACE")):  # bittensor 10 has done it, a stand-in has not
    stdlogging.SUCCESS, stdlogging.TRACE = SUCCESS_LEVEL_NUM, TRACE_LEVEL_NUM
    stdlogging.addLevelName(SUCCESS_LEVEL_NUM, "SUCCESS")
    stdlogging.addLevelName(TRACE_LEVEL_NUM, "TRACE")
    stdlogging.Logger.success, stdlogging.Logger.trace = _success, _trace
#:take utils/btlogging/format.py emoji_map color_map log_level_color_prefix LOG_FORMATS LOG_TRACE_FORMATS DEFAULT_LOG_FORMAT DEFAULT_TRACE_FORMAT BtStreamFormatter BtFileFormatter
#:take utils/btlogging/helpers.py *
#:take utils/btlogging/console.py *
#:take utils/btlogging/loggingmachine.py *
#:take utils/btlogging/levels.py *
#:names utils/btlogging/__init__.py logging
logging = None if _ON_V10 or not _IS_FIRST else LoggingMachine(LoggingMachine.config())
