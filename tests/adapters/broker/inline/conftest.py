import time

import pytest

from protean.adapters.broker import inline


class Clock:
    """Stand in for the ``time`` module the inline broker reads."""

    def __init__(self) -> None:
        self._now = time.time()

    def time(self) -> float:
        return self._now

    def advance(self, seconds: float) -> None:
        self._now += seconds


@pytest.fixture
def clock(monkeypatch) -> Clock:
    """Give the inline broker a clock that moves only when the test advances it."""
    clock = Clock()
    monkeypatch.setattr(inline, "time", clock)
    return clock
