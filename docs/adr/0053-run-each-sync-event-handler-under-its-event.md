# ADR-0053: Run each synchronous handler with its event as the current message

**Status:** Accepted

**Date:** December 2026

Supersedes [ADR-0016](0016-breadth-first-synchronous-event-dispatch.md).

## Context

Protean keeps the message a handler is processing in `g.message_in_context`,
the current message. Protean and user code read it while a handler runs:

- the `correlation_id` and `causation_id` of each event the handler raises and
  each command it dispatches
- the `correlation_id` and `causation_id` on the handler's `protean.access` log
  record
- user log lines through `ProteanCorrelationFilter`, and OpenTelemetry span
  attributes
- the deadline that stops a version-conflict retry of the handler
- the `protean.security` channel, which logs a failed invariant or a domain
  exception only while a current message is set
- handler code that reads `g.message_in_context` for the message metadata

The async engine sets each handled event as the current message. The
propagation table in the correlation and causation guide follows from that rule.
A command that an event handler dispatches has the event's `headers.id` as its
`causation_id`.

Before this decision, synchronous dispatch kept the message that was current
when it queued a handler. ADR-0016 recorded that choice as its decision 3, so
that causation stayed as it was before breadth-first dispatch. For an event
raised in a command handler, that message was the command. For an event raised
in an application service or in a plain unit of work, no message was current.
Under `event_processing = "sync"`, a sync event handler then ran with the wrong
current message:

- A `PlaceOrder` command handler raises `OrderPlaced`. The `OrderPlaced` handler
  raises `OrderConfirmed`. The event store kept the `PlaceOrder` ID as the
  `causation_id` of `OrderConfirmed`. Async processing keeps the `OrderPlaced`
  ID.
- The `protean.access` record for the `OrderPlaced` handler had an empty
  `causation_id`, the root command's own. Async processing gives the record the
  `causation_id` of `OrderPlaced`.
- An application service raises `CustomerRegistered`, and its handler
  dispatches `SendWelcomeEmail`. The command stored no `causation_id` and
  started a new `correlation_id`. Async processing gives it the event's ID and
  the event's `correlation_id`.

The same domain call produced a different causation tree in each mode, and the
sync tree broke the documented propagation rules.

## Decision

1. Synchronous dispatch runs each handler class of an event with the event as
   the current message. The rule covers event handlers, process managers and
   projectors. The drain restores the previous current message after each
   handler, on success and on failure. Sync and async processing then store
   the same correlation and causation IDs, and both follow the documented
   propagation rules.
2. Every synchronous dispatch site queues `(event, handler)` pairs and calls the
   drain. The sites are the unit of work commit and the three `testing.py`
   helpers that feed events to handlers. Only the outermost drain runs the
   queue. A nested drain, such as a handler's own unit of work commit, returns
   at once. The queue and the drain flag live on the domain-context `g`, so
   they last across nested unit of work commits and re-entrant `process()`
   calls. ADR-0016 decision 1 made this rule.
3. The drain runs the queue in FIFO order, so each handler commits before the
   next runs. A process manager saves the transition for its current step before
   Protean handles the next step's event. A projector for an originating event
   runs before the projector for a nested event. ADR-0016 decision 2 made this
   rule.
4. Breadth-first dispatch is the only synchronous behaviour, and no
   configuration flag selects another. Depth-first dispatch left multi-step
   process managers broken. This departs from the opt-in flag that ADR-0004
   sets as the default path for a behaviour change. ADR-0016 decision 4 made
   this rule.

## Consequences

**Positive:**

- The same domain call stores the same causation tree under sync and async
  processing. A test that runs in sync mode checks the lineage that production
  stores.
- The `protean.access` record, user log lines and span attributes of a sync
  event handler carry the `correlation_id` and `causation_id` of the event it
  handles.
- `g.message_in_context` in a sync event handler holds the handled event.

**Negative:**

- A message that a sync event handler raises or dispatches stores the event's
  `headers.id` as its `causation_id`. Before this decision it stored the
  command's ID, or no ID when no command was current. A query or test that
  walked the old sync chain needs the new shape.
- A command that a sync event handler dispatches takes the event's stream as
  its `origin_stream`. An event that a sync event handler raises no longer
  inherits the command's `origin_stream`. Async processing behaves the same way.
- A command that a sync event handler dispatches no longer inherits the root
  command's deadline. A version-conflict retry of a sync event handler no longer
  stops at the root command's deadline. Async processing behaves the same way.
- A sync event handler run from an application service, a plain unit of work or
  a `testing.py` helper now has a current message. A failed invariant or a
  domain exception in that handler then logs to `protean.security`, as it does
  under async processing.
- The sync current message differs from the async one in two fields. Its
  `metadata.event_store` is empty, because the drain builds the message from
  the event object and leaves out the event store positions. The drain opens no domain
  context from the message's `extensions`, so `g` holds no value that an
  enricher set, such as a tenant ID.
- A nested `current_domain.process(command, asynchronous=False)` returns before
  its downstream cascade runs, because the outer drain runs that cascade. Code
  that reads a downstream side effect right after a nested `process()` call
  must read it after the enclosing handler returns. ADR-0016 introduced this
  order.

## Alternatives Considered

- **Read the IDs from the handled event only in the `protean.access` record.**
  Rejected: stored causation, user log lines and span attributes in sync
  processing would still break the documented rules and differ from async.
- **Keep the command as the current message, as ADR-0016 decided.** Rejected:
  sync and async processing then store different causation trees for one
  command.
