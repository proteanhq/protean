"""Doubling wait between polls that find no work, reset when work arrives."""

import math


class AdaptiveBackoff:
    """A wait that doubles on each idle poll, up to a cap, and resets on activity.

    Args:
        base: The wait to start from and to reset to. A wait of zero cannot
            double, so with a ``base`` of 0 the wait stays 0 unless *start* is
            given.
        cap: The longest wait. The constructor sets a ``cap`` below ``base``,
            or a ``cap`` of NaN, to ``base``. The wait then never grows. The
            caller decides whether to warn about such a cap.
        start: With a ``base`` of 0, the wait the first idle poll sets. Later
            idle polls double it from there.
    """

    def __init__(self, base: float, cap: float, start: float | None = None) -> None:
        self._base = float(base)
        cap = float(cap)
        # ``max(nan, base)`` returns NaN, and ``min(wait, nan)`` never caps.
        self._cap = self._base if math.isnan(cap) else max(cap, self._base)
        self._start = start
        self.current: float = self._base

    @property
    def base(self) -> float:
        """The wait after activity, and before the first idle poll."""
        return self._base

    @property
    def cap(self) -> float:
        """The longest wait. Never below ``base``."""
        return self._cap

    def on_idle(self) -> float:
        """Grow the wait after an idle poll, and return it.

        A wait above 0 doubles. A wait of 0 becomes *start*, or stays 0 without
        *start*. The wait never exceeds ``cap``.
        """
        if self.current == 0:
            grown = float(self._start) if self._start is not None else 0.0
        else:
            grown = self.current * 2
        self.current = min(grown, self._cap)
        return self.current

    def on_activity(self) -> float:
        """Reset the wait after a poll that found work, and return it."""
        return self.reset()

    def reset(self) -> float:
        """Set the wait back to ``base``, and return it."""
        self.current = self._base
        return self.current
