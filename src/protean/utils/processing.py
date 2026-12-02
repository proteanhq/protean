"""Set the processing priority that routes events to the primary or backfill lane.

The backfill lane is a separate Redis Stream. A single command can set its own
priority with ``domain.process(command, priority=...)``, with no
``processing_priority`` block.
"""

from __future__ import annotations

import logging
from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar
from enum import IntEnum

logger = logging.getLogger(__name__)


class Priority(IntEnum):
    """Rank messages for processing, with a higher value for a higher priority.

    The outbox publishes higher-priority messages first. Priority never reorders
    messages that share a partition key. Those messages publish in commit order. When
    priority lanes are enabled, a value below ``server.priority_lanes.threshold``
    (default 0) routes the event to the backfill lane. The engine reads the backfill
    lane only when the primary lane is empty.

    Attributes:
        BULK: Bulk imports, re-indexing and mass data operations. Backfill lane.
        LOW: Background tasks, data migrations and non-urgent work. Backfill
            lane.
        NORMAL: The default for production traffic. Primary lane.
        HIGH: Time-sensitive operations. Primary lane.
        CRITICAL: System-critical operations such as payments. Primary lane.
    """

    BULK = -100
    LOW = -50
    NORMAL = 0
    HIGH = 50
    CRITICAL = 100


# ``threading.local`` would share one value across the asyncio tasks of a thread. A
# ContextVar gives each task its own copy and carries the value through ``await``.
_processing_priority: ContextVar[int] = ContextVar(
    "processing_priority", default=Priority.NORMAL
)


@contextmanager
def processing_priority(priority: Priority | int) -> Generator[None, None, None]:
    """Set the processing priority for every command processed inside the block.

    Events raised by those commands carry this priority.

    In nested blocks the innermost priority applies. The block restores the previous
    priority on exit, also when the block raises.

    Example:
        >>> with processing_priority(Priority.LOW):
        ...     domain.process(CreateCustomer(name="Migration User"))
    """
    token = _processing_priority.set(int(priority))
    try:
        yield
    finally:
        _processing_priority.reset(token)


def current_priority() -> int:
    """Return the priority of the innermost ``processing_priority`` block.

    Outside any block the function returns ``Priority.NORMAL``.
    """
    return _processing_priority.get()
