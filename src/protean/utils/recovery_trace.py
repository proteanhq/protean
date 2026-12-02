"""Internal recorder of recovery steps for the TLA+ check of ``specs/Recovery.tla``.

``specs/check.sh`` runs TLC on the log with the trace spec
``specs/RecoveryTrace.tla``. TLC confirms that ``Recovery.tla`` permits the recorded
behaviour. The check also confirms that the log shows a redelivery after a crash
between the record and the durable flush. The protocol exists for that window. The
check rejects a seeded advance without a record.
"""

from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Literal, TypedDict

Action = Literal[
    "handle_ok",
    "fail",
    "record",
    "advance",
    "flush",
    "recover",
    "crash",
]
"""Step of the subscription failure-recovery protocol.

- ``handle_ok``: the cursor moved past a message that did not fail, after a
  successful handle or a skipped sync or idempotent message.
- ``fail``: the handler failed on the message at the cursor.
- ``record``: the subscription wrote a durable ``Failed`` record to the recovery
  stream.
- ``advance``: the read cursor moved past a failed position.
- ``flush``: the durable cursor checkpoint moved forward (``write_position``).
- ``recover``: the recovery pass took a position to a final state.
- ``crash``: the test harness dropped and rebuilt the subscription.

``crash`` is a process event with no code branch, so the test harness records it.
``EventStoreSubscription`` records the other steps, in the order they run.
"""


class RecoveryEvent(TypedDict):
    """One recorded step of the recovery protocol."""

    action: Action
    position: int
    """Global position of the step.

    For ``flush`` and ``crash`` it is the durable cursor, which the model ignores.
    """
    delivered: bool | None
    """For ``recover``, ``True`` when the retry resolved the position and ``False``
    when it ran out of retries. ``None`` for the other steps.
    """


# The recording runs on one thread. The lock keeps the contract the same as in
# ``occ_trace``, and it costs nothing when no capture is in progress.
_lock = threading.Lock()
_events: list[RecoveryEvent] | None = None


def is_active() -> bool:
    """Return whether a capture is in progress."""
    return _events is not None


def record(
    *,
    action: Action,
    position: int,
    delivered: bool | None = None,
) -> None:
    """Append one recovery step to the log of the active capture.

    Does nothing unless a :func:`capture` is in progress. The subscription can
    therefore call it on every recovery step.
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
            RecoveryEvent(action=action, position=position, delivered=delivered)
        )


@contextmanager
def capture() -> Iterator[list[RecoveryEvent]]:
    """Turn the recorder on for the block and yield the shared log.

    The previous log comes back on exit, so captures can nest. An error in the block
    cannot leave the recorder on. The swap takes the same lock as the appends.
    """
    global _events
    fresh: list[RecoveryEvent] = []
    with _lock:
        previous = _events
        _events = fresh
    try:
        yield fresh
    finally:
        with _lock:
            _events = previous
