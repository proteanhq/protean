"""Recorder of aggregate version checks for the TLA+ check of ``specs/OCC.tla``.

``specs/check.sh`` runs TLC on the log with the trace spec ``specs/OCCTrace.tla``.
TLC confirms that ``OCC.tla`` permits the recorded behaviour.
"""

from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from threading import get_ident
from typing import Literal, TypedDict

Outcome = Literal["committed", "conflicted"]


class OCCEvent(TypedDict):
    """Optimistic-concurrency check of one unit of work on one aggregate version.

    The Memory and SQLAlchemy adapters record one event for each version-checked
    aggregate write, under the lock or transaction of the write. They read almost
    every value from the store, so the log does not share an assumption with the
    spec. The one exception is the SQLAlchemy ``version_after`` on a commit.
    """

    stream: str
    """Groups the events that contend for one aggregate.

    The check builds one trace per stream.
    """
    writer: str
    """Identifies the unit of work, for diagnosis only."""
    base: int
    """The version this writer read as its expected base."""
    outcome: Outcome
    version_after: int | None
    """The stored version after the write (``base + 1`` on a commit), or ``None``
    when a conflict left no readable row.

    The Memory adapter reads it back after its merge, and both adapters read the
    live version on a conflict. The SQLAlchemy adapter records ``base + 1`` on a
    commit, which its ``version_id_col`` guard sets. The commit ends the transaction
    before the adapter can read the row back.
    """


# The log is process-wide, because the check reads the interleaving of the concurrent
# writer threads from one shared log.
_lock = threading.Lock()
_events: list[OCCEvent] | None = None


def is_active() -> bool:
    """Return whether a capture is in progress.

    The adapters call it before they do any recording work.
    """
    return _events is not None


def record(
    *,
    stream: str,
    base: int,
    outcome: Outcome,
    version_after: int | None,
    writer: str | None = None,
) -> None:
    """Append one optimistic-concurrency check to the log of the active capture.

    Does nothing unless a :func:`capture` is in progress. An adapter can therefore
    call it without a guard. A ``writer`` of ``None`` records the current thread id,
    which tags each concurrent unit of work uniquely.
    """
    if _events is None:
        return  # Most calls find no capture in progress and return here.
    with _lock:
        # Read the log again under the lock, because a concurrent or nested capture()
        # can swap it after the check above. The append then never goes to a list
        # that capture() has already swapped out. The log is None here only when
        # record() races the exit of capture(). A single driver never does that.
        events = _events
        if events is None:
            return
        events.append(
            OCCEvent(
                stream=stream,
                writer=writer if writer is not None else str(get_ident()),
                base=base,
                outcome=outcome,
                version_after=version_after,
            )
        )


@contextmanager
def capture() -> Iterator[list[OCCEvent]]:
    """Turn the recorder on for the block and yield the shared log.

    The previous log comes back on exit, so captures can nest. An error in the block
    cannot leave the recorder on. Every writer thread started in the block appends to
    the yielded list. The swap takes the same lock as the appends, so a nested or
    concurrent capture cannot overwrite it.
    """
    global _events
    fresh: list[OCCEvent] = []
    with _lock:
        previous = _events
        _events = fresh
    try:
        yield fresh
    finally:
        with _lock:
            _events = previous
