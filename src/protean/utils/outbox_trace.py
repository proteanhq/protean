"""Internal recorder of outbox steps for the TLA+ check of ``specs/Outbox.tla``.

``specs/check.sh`` runs TLC on the log with the trace spec
``specs/OutboxTrace.tla``. TLC confirms that ``Outbox.tla`` permits the recorded
behaviour. The check also confirms that the log shows a redelivery after a crash
between the broker publish and the mark. The protocol exists for that window. The
check rejects a seeded mark without a publish.
"""

from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Literal, TypedDict

Action = Literal["claim", "publish", "mark", "crash", "lock_expire"]
"""Step of the outbox two-phase publish.

- ``claim``: ``OutboxRepository.claim_batch`` claimed a row and marked it PROCESSING
  atomically under a lock, held by the recorded worker.
- ``publish``: the processor tried the broker publish.
- ``mark``: the processor set the row's final status inside the commit.
- ``crash``: a worker dropped the message without marking it.
- ``lock_expire``: the claim lock on a crashed row expired, and the row became
  claimable again.

``crash`` and ``lock_expire`` are process events with no code branch, so the test
harness records them. The processor records the other steps, in the order they run.
"""


class OutboxEvent(TypedDict):
    """One recorded step of the outbox two-phase publish.

    The converter maps each distinct ``worker`` and ``message`` value to a small
    integer, so their exact form does not matter.
    """

    action: Action
    worker: str
    message: str
    outcome: str | None
    """Result of a ``publish`` or ``mark`` step, and ``None`` for the other steps.

    For ``publish`` it is ``"ok"`` when the broker received the message and ``"fail"``
    when it did not. For ``mark`` it is the final status: ``"published"``,
    ``"failed"`` or ``"abandoned"``.
    """


# The claim step records from a worker thread, because ``claim_batch`` runs through
# ``asyncio.to_thread``. The lock keeps concurrent appends and the swap in capture()
# safe.
_lock = threading.Lock()
_events: list[OutboxEvent] | None = None


def is_active() -> bool:
    """Return whether a capture is in progress."""
    return _events is not None


def record(
    *,
    action: Action,
    worker: str,
    message: str,
    outcome: str | None = None,
) -> None:
    """Append one outbox step to the log of the active capture.

    Does nothing unless a :func:`capture` is in progress. The outbox path can
    therefore call it on every step.
    """
    if _events is None:
        return  # Most calls find no capture in progress and return here.
    with _lock:
        # Read the log again under the lock, because a nested capture() can swap it
        # after the check above. The append then never goes to a list that capture()
        # has already swapped out.
        events = _events
        if events is None:
            return
        events.append(
            OutboxEvent(action=action, worker=worker, message=message, outcome=outcome)
        )


@contextmanager
def capture() -> Iterator[list[OutboxEvent]]:
    """Turn the recorder on for the block and yield the shared log.

    The previous log comes back on exit, so captures can nest. An error in the block
    cannot leave the recorder on. The swap takes the same lock as the appends.
    """
    global _events
    fresh: list[OutboxEvent] = []
    with _lock:
        previous = _events
        _events = fresh
    try:
        yield fresh
    finally:
        with _lock:
            _events = previous
