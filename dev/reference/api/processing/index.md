# Processing priorities

Priority-based event routing for production and backfill lanes. Events can be routed to different processing streams based on priority, enabling bulk migrations without disrupting real-time event processing.

See [Priority Lanes](https://docs.proteanhq.com/dev/concepts/async-processing/priority-lanes/index.md) for the conceptual explanation.

## Priority

Bases: `IntEnum`

Rank messages for processing, with a higher value for a higher priority.

The outbox publishes higher-priority messages first. Priority never reorders messages that share a partition key. Those messages publish in commit order. When priority lanes are enabled, a value below `server.priority_lanes.threshold` (default 0) routes the event to the backfill lane. The engine reads the backfill lane only when the primary lane is empty.

| ATTRIBUTE  | DESCRIPTION                                                           |
| ---------- | --------------------------------------------------------------------- |
| `BULK`     | Bulk imports, re-indexing and mass data operations. Backfill lane.    |
| `LOW`      | Background tasks, data migrations and non-urgent work. Backfill lane. |
| `NORMAL`   | The default for production traffic. Primary lane.                     |
| `HIGH`     | Time-sensitive operations. Primary lane.                              |
| `CRITICAL` | System-critical operations such as payments. Primary lane.            |

______________________________________________________________________

## processing_priority

```
processing_priority(priority: Priority | int) -> Generator[None, None, None]
```

Set the processing priority for every command processed inside the block.

Events raised by those commands carry this priority.

In nested blocks the innermost priority applies. The block restores the previous priority on exit, also when the block raises.

Example

> > > with processing_priority(Priority.LOW): ... domain.process(CreateCustomer(name="Migration User"))

Source code in `src/protean/utils/processing.py`

```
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
```

______________________________________________________________________

## current_priority

```
current_priority() -> int
```

Return the priority of the innermost `processing_priority` block.

Outside any block the function returns `Priority.NORMAL`.

Source code in `src/protean/utils/processing.py`

```
def current_priority() -> int:
    """Return the priority of the innermost ``processing_priority`` block.

    Outside any block the function returns ``Priority.NORMAL``.
    """
    return _processing_priority.get()
```
