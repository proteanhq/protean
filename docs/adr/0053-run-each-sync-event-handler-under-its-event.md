# ADR-0053: Run each synchronous event handler with its event as the current message

**Status:** Accepted

**Date:** December 2026

Supersedes [ADR-0016](0016-breadth-first-synchronous-event-dispatch.md).

## Context

Protean keeps the message a handler is processing in `g.message_in_context`,
the current message. Protean and user code read it while a handler runs:

- the `correlation_id` and `causation_id` of each event the handler raises and
  each command it dispatches
- the IDs on the handler's `protean.access` log record
- user log lines through `ProteanCorrelationFilter`, and OpenTelemetry span
  attributes
- handler code that reads `g.message_in_context` for the message metadata

The async engine sets each handled event as the current message. The
propagation table in the correlation and causation guide follows from that rule.
A command that an event handler dispatches has the event's `headers.id` as its
`causation_id`.

Before this decision, synchronous dispatch kept the message that was current
when it queued a handler, which is the command that raised the event. ADR-0016
recorded that choice as its decision 3, so that causation stayed as it was
before breadth-first dispatch. Under `event_processing = "sync"`, a sync event
handler then ran with the command as the current message:

- A `PlaceOrder` command handler raises `OrderPlaced`. The `OrderPlaced` handler
  raises `OrderConfirmed`. The event store kept the `PlaceOrder` ID as the
  `causation_id` of `OrderConfirmed`. Async processing keeps the `OrderPlaced`
  ID.
- The `protean.access` record for the `OrderPlaced` handler had an empty
  `causation_id`, the root command's own. Async processing gives the record the
  `causation_id` of `OrderPlaced`.

The same command produced a different causation tree in each mode, and the
sync tree broke the documented propagation rules.

## Decision

1. Synchronous dispatch runs each event handler with its event as the current
   message, as the async engine does. The drain restores the previous current
   message after each handler, on success and on failure. Sync and async
   processing then produce the same causation chain, and both follow the
   documented propagation rules.
2. Every synchronous dispatch site queues `(event, handler)` pairs and calls the
   drain. Only the outermost drain runs the queue. A nested drain, such as a
   handler's own unit of work commit, returns at once. The queue and the drain
   flag live on the domain-context `g`, so they last across nested unit of work
   commits and re-entrant `process()` calls. This carries ADR-0016's decision 1
   forward unchanged.
3. The drain runs the queue in FIFO order, so each handler commits before the
   next runs. A process manager saves the transition for its current step before
   Protean handles the next step's event. A projector for an originating event
   runs before the projector for a nested event. This carries ADR-0016's
   decision 2 forward unchanged.
4. Breadth-first dispatch is the only synchronous behaviour, and no
   configuration flag selects another. Depth-first dispatch left multi-step
   process managers broken. This carries ADR-0016's decision 4 forward
   unchanged.

## Consequences

**Positive:**

- The same command produces the same causation tree under sync and async
  processing. A test that runs in sync mode checks the lineage that production
  stores.
- The `protean.access` record, user log lines and span attributes of a sync
  event handler carry the IDs of the event it handles.
- `g.message_in_context` in a sync event handler holds the handled event.

**Negative:**

- A message that a sync event handler raises or dispatches stores the event's
  `headers.id` as its `causation_id`. Before this decision it stored the
  command's ID. A query or test that walked the old sync chain needs the new
  shape.
- A command that a sync event handler dispatches takes the event's stream as
  its `origin_stream`. An event that a sync event handler raises no longer
  inherits the command's `origin_stream`. Async processing behaves the same way.
- A command that a sync event handler dispatches no longer inherits the root
  command's deadline. A version-conflict retry of a sync event handler no longer
  stops at the root command's deadline. Async processing behaves the same way.

## Alternatives Considered

- **Read the IDs from the handled event only in the `protean.access` record.**
  Rejected: stored causation, user log lines and span attributes in sync
  processing would still break the documented rules and differ from async.
- **Keep the command as the current message, as ADR-0016 decided.** Rejected:
  sync and async processing then store different causation trees for one
  command.
