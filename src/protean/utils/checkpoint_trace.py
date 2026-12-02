"""Recorder of ``$all`` checkpoint advances for the TLA+ check of ``Checkpoint.tla``.

``specs/Checkpoint.tla`` models the settle-then-process low-watermark of ADR-0025.
The recorder stores only what the code saw and computes no verdict.
``specs/checkpoint_trace.py`` expands each recorded batch into the transitions the
model replays. It writes a ``commit`` for each newly visible position, an
``abandon`` for each hole and an ``advance`` for each real cursor move.
``specs/check.sh`` runs TLC on the log with the trace spec
``specs/CheckpointTrace.tla``. TLC confirms that ``Checkpoint.tla`` permits the
recorded behaviour.
"""

from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from typing import TypedDict


class CheckpointEvent(TypedDict):
    """Raw observation of the gap-safe advance in one ``_gap_safe_batch`` call.

    ``cursor`` is the read watermark the batch started from. ``safe`` is the
    settled watermark the cursor advances to. Both are floored at 0, because a
    fresh subscription starts at -1, and -1 and 0 both mean "nothing processed
    yet". ``present`` holds the sorted ``global_position`` values in the batch,
    all above the cursor. It includes snapshot rows, which the batch does not
    return. ``abandoned`` holds the sorted holes the batch skipped. The gap timer
    of each of those holes had elapsed. Every position is a raw
    ``global_position`` value. TLC checks the advance against
    ``specs/Checkpoint.tla``.
    """

    cursor: int
    present: list[int]
    abandoned: list[int]
    safe: int


# The log is process-wide and guarded by a lock, like the log of
# ``protean.utils.occ_trace``. The checkpoint driver runs on one thread. A
# concurrent driver would also be safe, because every swap and append takes the
# lock.
_lock = threading.Lock()
_events: list[CheckpointEvent] | None = None


def is_active() -> bool:
    """Return whether a capture is in progress.

    The subscription calls it before it emits an event.
    """
    return _events is not None


def record(
    *,
    cursor: int,
    present: list[int],
    abandoned: list[int],
    safe: int,
) -> None:
    """Append one batch's observed gap-safe advance to the log of the active capture.

    Does nothing unless a :func:`capture` is in progress, so the subscription can
    call it on every batch. The event holds sorted copies of *present* and
    *abandoned*. A later change to the caller's lists does not reach the event.
    """
    if _events is None:
        return  # Skip the lock when no capture is in progress, the common case.
    with _lock:
        # Read the log again under the lock. Then a concurrent or nested capture()
        # cannot make this append go to a list it has already restored. The log is
        # None here only when record() races the exit of capture(), which a single
        # driver never does.
        events = _events
        if events is None:
            return
        events.append(
            CheckpointEvent(
                cursor=cursor,
                present=sorted(present),
                abandoned=sorted(abandoned),
                safe=safe,
            )
        )


@contextmanager
def capture() -> Iterator[list[CheckpointEvent]]:
    """Turn the recorder on for the block and yield the shared log.

    The previous log returns on exit, so captures nest. An error in the block
    cannot leave the recorder on. The swap takes the same lock as the appends, so
    a nested or concurrent capture cannot overwrite it.
    """
    global _events
    fresh: list[CheckpointEvent] = []
    with _lock:
        previous = _events
        _events = fresh
    try:
        yield fresh
    finally:
        with _lock:
            _events = previous
