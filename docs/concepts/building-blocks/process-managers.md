# Process Managers

## The Problem They Solve

Event handlers react to domain events and execute side effects, updating
another aggregate, sending a notification, syncing a projection. Each handler
processes one event in isolation, with no memory of what happened before or
what should happen next.

This works for simple, one-step reactions. But many business processes are
multi-step workflows that span multiple aggregates:

- **Order fulfillment**: Accept order → reserve inventory → charge payment →
  create shipment → mark complete.
- **User onboarding**: Create account → verify email → provision resources →
  send welcome notification.
- **Payment reconciliation**: Receive payment → match to invoice → update
  ledger → notify customer.

These workflows share a common structure: each step produces an event, and
that event determines what the *next* step should be. If a step fails, earlier
steps may need to be reversed. The workflow needs to record which step it
has reached.

Event handlers cannot do this. They are stateless. They don't know which step
they're on, what happened before, or what should happen next. You need a
component that tracks the progress of the entire process. The component also
correlates events from different aggregates to the same running instance, and
picks the next action at each step. That is a process manager.

## When to Use a Process Manager vs. an Event Handler

| | Event Handler | Process Manager |
|---|---------------|----------------|
| **State** | Stateless, each event processed in isolation | Stateful, remembers what happened so far |
| **Steps** | Single reaction to one event | Multi-step workflow across many events |
| **Scope** | Reacts to events from one aggregate (`part_of`) | Reacts to events from multiple aggregates (`stream_categories`) |
| **Lifecycle** | No concept of "started" or "done" | Explicit lifecycle with `start`, `end`, `mark_as_complete()` |
| **Failure handling** | No built-in compensation | Coordinates compensating commands to undo earlier steps |
| **Correlation** | N/A; each event is independent | Routes events to the correct instance via correlation keys |

**Use an event handler** when a single event triggers a single reaction that
doesn't depend on past or future events. Examples: "When an order ships,
decrease inventory." "When a user registers, send a welcome email."

**Use a process manager** when you need to coordinate a sequence of steps
across multiple aggregates, track progress, and handle failures by unwinding
earlier steps. Examples: "When an order is placed, reserve inventory, then
charge payment, then create shipment, and if any step fails, undo the previous
ones."

## How the Event Chain Works

The core mechanism of a process manager is the **command-event loop**. The PM
doesn't call aggregate methods directly. Instead, the PM issues commands. The
aggregates process those commands and raise events. The PM receives those
events through its stream subscriptions.

Here is the complete round-trip for one step in an order fulfillment workflow:

```
                    ┌──────────────────────────────────────────────┐
                    │              Event Store                     │
                    │                                              │
                    │  ecommerce::order stream                     │
                    │    └─ OrderPlaced ──────────────────┐        │
                    │                                     │        │
                    │  ecommerce::payment stream          │        │
                    │    └─ PaymentConfirmed ─────────┐   │        │
                    │                                 │   │        │
                    │  ecommerce::shipping stream     │   │        │
                    │    └─ ShipmentDelivered ────┐   │   │        │
                    └────────────────────────────┼───┼───┼─────────┘
                                                 │   │   │
                              ┌──────────────────┘   │   │
                              │   ┌──────────────────┘   │
                              │   │   ┌──────────────────┘
                              ▼   ▼   ▼
                    ┌─────────────────────────────┐
                    │    OrderFulfillmentPM        │
                    │                             │
                    │  on_order_placed()           │──► RequestPayment command
                    │  on_payment_confirmed()      │──► CreateShipment command
                    │  on_shipment_delivered()      │──► end=True: complete
                    └─────────────────────────────┘
                              │           │
                              ▼           ▼
                    ┌─────────────┐ ┌─────────────┐
                    │   Payment   │ │  Shipping   │
                    │  aggregate  │ │  aggregate  │
                    │             │ │             │
                    │ Processes   │ │ Processes   │
                    │ command,    │ │ command,    │
                    │ raises      │ │ raises      │
                    │ event       │ │ event       │
                    └─────────────┘ └─────────────┘
```

The chain runs in six steps:

1. **`OrderPlaced` event** is raised by the `Order` aggregate and written to
   the `ecommerce::order` stream.

2. The PM subscribes to `ecommerce::order`, so **the event is delivered to
   `on_order_placed()`**. The handler issues a `RequestPayment` command.

3. The `RequestPayment` command is processed by the `Payment` aggregate's
   command handler. The aggregate mutates and raises **`PaymentConfirmed`**,
   which is written to the `ecommerce::payment` stream.

4. The PM subscribes to `ecommerce::payment`, so **`PaymentConfirmed` is
   delivered to `on_payment_confirmed()`**. The handler issues a
   `CreateShipment` command.

5. The `CreateShipment` command is processed by the `Shipping` aggregate's
   command handler. The aggregate raises **`ShipmentDelivered`**, written to
   the `ecommerce::shipping` stream.

6. The PM subscribes to `ecommerce::shipping`, so **`ShipmentDelivered` is
   delivered to `on_shipment_delivered()`**. That handler is marked
   `end=True`, so the PM is complete once it returns. The workflow is done.

**This is why the PM subscribes to multiple stream categories.** Each command
the PM issues targets a different aggregate. That aggregate's response (an
event) appears on its own stream. The PM must subscribe to all those streams
to see the results of the commands it issued.

## Facts

### Process managers are stateful coordinators. { data-toc-label="Stateful" }

Each process manager instance has its own fields and persisted state. When
an event arrives, the framework loads the correct instance, runs the handler,
and saves the updated state. This lets the process manager remember what has
happened so far and decide what to do next.

### Process managers correlate events to instances. { data-toc-label="Correlation" }

Every handler declares a `correlate` parameter that extracts an identity value
from the incoming event (e.g., `correlate="order_id"`). This value is used to
find the correct process manager instance, or to create one when a start event
arrives.

### Process managers listen to multiple streams. { data-toc-label="Multi-Stream" }

A single process manager subscribes to events from several aggregate
streams because the commands it issues cause events on *those other
aggregates' streams*. The PM needs to see those response events to know when
to proceed to the next step.

### Process managers can span bounded contexts. { data-toc-label="Cross-Domain" }

When multiple domains are co-located in the same repository and share the
same event store, a process manager can handle events from other bounded
contexts using `register_external_event()`. This gives the PM typed access
to external events without importing from the other domain's package. When
domains are distributed as independent services, use subscribers to
translate external messages into internal commands or events that the PM
reacts to. See [Multi-Domain Applications](../../guides/multi-domain-applications.md#cross-domain-communication)
for guidance on choosing between the two approaches.

### Process managers are event-sourced. { data-toc-label="Event-Sourced" }

State is persisted as a sequence of auto-generated transition events in the
event store. After each handler runs, the framework captures a snapshot of
the process manager's fields and appends it to the PM's own stream. Loading
an instance replays these transitions to rebuild state.

```mermaid
sequenceDiagram
  autonumber
  participant ES as Event Store
  participant PM as Process Manager
  participant PMStream as PM Stream
  participant D as Domain

  ES->>PM: Deliver event
  PM->>PMStream: Load PM instance (replay transitions)
  PMStream-->>PM: Reconstituted state
  PM->>PM: Run handler method
  PM->>D: Issue command(s) via domain.process()
  PM->>PMStream: Persist transition event
```

The stream of an instance is named `<stream category>-<correlation value>`. Each
transition event holds three values:

- **`state`**: The values of all fields of the process manager.
- **`handler_name`**: The name of the handler method that ran.
- **`is_complete`**: Whether the process manager is complete.

### Process managers have a lifecycle. { data-toc-label="Lifecycle" }

Every process manager begins with a **start** event, handled by a handler
marked with `start=True`. A process manager can have more than one start
handler. It runs through intermediate states as subsequent events arrive, and
ends when a handler marked with `end=True` returns or a handler calls
`mark_as_complete()`. Once complete, subsequent events for that instance are
skipped. Protean also skips an event that has no instance yet and whose handler
is not marked `start=True`. A skipped event runs no handler and stores no
transition. Mark at least one terminating handler `end=True`: `protean check`
reports a process manager without one as `PROCESS_MANAGER_UNCLOSED`.

### Process managers issue commands, not mutations. { data-toc-label="Issue Commands" }

Handlers in a process manager issue commands via `current_domain.process()` to
trigger actions in other aggregates. This keeps the PM as a pure coordinator.
It decides *what* should happen next, and the target aggregate's command
handler decides *how*.

### Each handler processes one event type. { data-toc-label="Single Event Type" }

Like event handlers, each method in a process manager is bound to exactly
one event type through the `@handle` decorator. The decorator also carries
the `start`, `correlate`, and `end` parameters that govern lifecycle and
routing.

### Process managers run within a Unit of Work. { data-toc-label="Transactions" }

Each handler executes inside its own Unit of Work. If the handler fails, the
PM's transition is rolled back. A command the handler issued before the
failure survives the rollback on the memory event store, Message-DB and a
`sql` store on its own database: each writes it at once, outside the Unit of
Work. A `sql` store that shares the `default` database holds the command until
the commit, so the rollback discards it too. Keep issued commands idempotent
so re-issuing one is safe.

## Best Practices

### Keep process managers focused on coordination. { data-toc-label="Coordination Only" }

A process manager should orchestrate (not contain) business logic. The domain
logic belongs in the aggregates and domain services. The process manager's job
is to decide which commands to issue and when, based on the events it has seen.

### Always define a terminal state. { data-toc-label="Terminal State" }

Every process manager should have at least one path to completion, either
through `mark_as_complete()` or `end=True`. Without a terminal state, the
process manager will accept events indefinitely, which usually indicates a
design gap.

### Use meaningful correlation keys. { data-toc-label="Meaningful Keys" }

The correlation field should represent the natural identity of the business
process, typically the ID of the aggregate that initiated it. All events
participating in the process must carry this field so they can be routed to the
correct instance.

### Design for idempotency. { data-toc-label="Idempotency" }

Events may be delivered more than once. A well-designed process manager
handler should produce the same outcome whether it processes an event once
or multiple times, just like any other event handler.

### Handle compensation explicitly. { data-toc-label="Compensation" }

When a step fails (e.g., payment declined), the process manager should issue
compensating commands to undo earlier steps rather than leaving the process
in an inconsistent intermediate state. Use `end=True` or
`mark_as_complete()` to close out failed processes cleanly.

---

## Next steps

For practical details on defining and using process managers in Protean, see the guide:

- [Process Managers](../../guides/consume-state/process-managers.md): Define a process manager, issue commands, match events to an instance, and complete the process.

For design guidance:

- [Coordinating Long-Running Processes](../../patterns/coordinating-long-running-processes.md): Patterns for resilient multi-step workflows with idempotency, compensation, and timeout handling.
