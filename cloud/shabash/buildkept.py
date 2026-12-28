"""Keep answers across builds, dropping only what no build has asked for in a while.

Nothing is dropped while a build runs: one that starts while another runs turns nothing (watched.begin_build).

Standalone, so the hook can use what keeps its answers here (belowfiles, listread, threaddocs, taskcommits).
"""

from __future__ import annotations

from collections.abc import MutableMapping  # Kept's base, loaded already with functools and re (collections)

TYPE_CHECKING = False  # true only for a type checker: the imports below are for hints, and typing isn't loaded
if TYPE_CHECKING:
    from typing import Callable, Iterator, TypeVar

    _K = TypeVar("_K")  # Kept's key
    _V = TypeVar("_V")  # and answer
else:
    _K = _V = object  # the same class with typing unloaded: only a type checker reads them

KEPT_MAX = 20_000  # answers in one set of a Kept before a turn: well above a person's lists, or a team's commits


class Kept(MutableMapping[_K, _V]):
    """Answers kept across builds and never dropped while a build runs, for a server that runs for days.

    next_build(), when a build starts with no other running (watched.begin_build), starts a new set once the one now
    holds KEPT_MAX answers. The set before it is kept until the next turn, and an answer in it that's asked for again
    moves into the new set. So a build never loses an answer it asked for, whatever order it asks in and however many
    it asks for, and only an answer nobody asked for through a whole turn goes. Emptying it when full, or dropping the
    least recently used, fails there: a build that asks for more than fit, in the same order each time, finds none of
    them. It holds what was asked for since the last turn and in the turn before. A process that makes no build turns
    when a set is full. Once one has started a build, what it asks for between builds is held too, past KEPT_MAX, until
    one next starts with no other running. Made once a module, as it loads. Safe on the server's threads: a turn swaps
    two sets, so an answer being read or written is in one of them, and one moved by another thread meanwhile is at
    worst worked out again.
    """

    def __init__(self) -> None:
        self._now: dict[_K, _V] = {}
        self._before: dict[_K, _V] = {}
        _TURNS.append(self.turn)

    def __getitem__(self, key: _K) -> _V:
        now = self._now
        if key in now:
            return now[key]
        return now.setdefault(key, self._before.pop(key))  # KeyError: neither set has it

    def __setitem__(self, key: _K, got: _V) -> None:
        if len(self._now) >= KEPT_MAX and not _BUILDS:
            self.turn()
        self._now[key] = got
        self._before.pop(key, None)

    def __delitem__(self, key: _K) -> None:
        if self._now.pop(key, self) is self and self._before.pop(key, self) is self:
            raise KeyError(key)

    def __iter__(self) -> Iterator[_K]:
        return iter([*self._now, *self._before])  # a copy: a turn or an ask can change either set meanwhile

    def __len__(self) -> int:
        return len(self._now) + len(self._before)  # no answer is in both: one asked again leaves the set before

    def drop(self, key: _K) -> None:
        """Drop an answer if it's kept, whatever another thread does with it meanwhile."""
        self._now.pop(key, None)
        self._before.pop(key, None)

    def turn(self) -> None:
        """Start a new set once the one now is full, dropping the set before it.

        It's full at KEPT_MAX answers.
        """
        if len(self._now) >= KEPT_MAX:
            self._before, self._now = self._now, {}


_TURNS: list[Callable[[], None]] = []  # every Kept's turn, for next_build
_BUILDS: list[bool] = []  # not empty once this process has started a build: from then on only next_build turns


def next_build() -> None:
    """Let the answers kept from earlier builds turn over, as a build starts.

    watched.begin_build calls it when no other build is running.
    """
    _BUILDS[:] = [True]
    for turn in _TURNS:
        turn()
