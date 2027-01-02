---
name: process-manager
description: "Define a Protean process manager, a stateful, event-driven coordinator that manages multi-step business processes spanning multiple aggregates. Process managers maintain their own event-sourced state, correlate related events to the same running instance via correlation keys, have a defined lifecycle (start, intermediate, end), and issue commands to drive other aggregates forward. Unlike stateless event handlers, process managers remember what has happened and decide what to do next. Use when you need to coordinate a multi-aggregate workflow, manage a saga, orchestrate a business process, track process state across events, implement eventual consistency with compensation, or when the user asks to 'create a process manager', 'coordinate aggregates', 'manage a workflow', 'add a saga', 'track order fulfillment', or 'orchestrate a multi-step process'."
license: Apache-2.0
compatibility: Requires Python 3.12+, protean framework
metadata:
  author: proteanhq
  version: "0.1"
  category: element
  diagnostic_codes:
    - PROCESS_MANAGER_UNCLOSED
---

# Process Manager

A process manager coordinates a business process that spans several aggregates. It reacts to their events, keeps its own state between them, and issues commands to move the process forward. This skill defines process managers: correlation, lifecycle and command issuance.

## Basic structure

```python
from decimal import Decimal

from protean import Aggregate, Domain, Event, ProcessManager, handle
from protean.fields import field

domain = Domain(__file__, "ecommerce")

class OrderPlaced(Event, part_of="Order"):
    order_id: str
    customer_id: str
    total: Decimal = field(precision=19, scale=4)

class PaymentConfirmed(Event, part_of="Payment"):
    payment_id: str
    order_id: str

class Order(Aggregate):
    customer_id: str
    total: Decimal = field(precision=19, scale=4)

class Payment(Aggregate):
    order_id: str

class OrderFulfillmentPM(
    ProcessManager,
    stream_categories=["ecommerce::order", "ecommerce::payment"],
):
    order_id: str | None = None
    status: str = field(max_length=20, default="new")

    @handle(OrderPlaced, start=True, correlate="order_id")
    def on_order_placed(self, event: OrderPlaced) -> None:
        self.order_id = event.order_id
        self.status = "awaiting_payment"

    @handle(PaymentConfirmed, correlate="order_id", end=True)
    def on_payment_confirmed(self, event: PaymentConfirmed) -> None:
        self.status = "completed"
```

## Key rules

1. **Stream categories come from options or from the handled events**: Pass `stream_categories`, as in `class MyPM(ProcessManager, stream_categories=["domain::order", "domain::payment"])`, or pass `aggregates=[Order, Payment]` and Protean takes their stream categories. With neither option, `domain.init()` sets the stream categories of the aggregates that the handled events belong to
2. **Use `@handle` with PM-specific parameters**: Each handler uses `@handle(EventClass, start=..., correlate=..., end=...)`. These three parameters control lifecycle and routing
3. **Every handler must specify `correlate`**: Maps events to PM instances: `correlate="order_id"` (string) or `correlate={"order_id": "ext_order_ref"}` (dict when names differ)
4. **At least one handler must have `start=True`**: The entry point that creates new PM instances. Protean enforces at least one; a PM with none fails at `domain.init()` with `IncorrectUsageError`. If a non-start event arrives with no existing PM, it is silently skipped
5. **Handler methods take self and event**: Signature: `def method_name(self, event: EventType) -> None`
6. **No return values**: Process managers follow fire-and-forget pattern. Return values are discarded
7. **Import `handle` from `protean`**: `from protean import handle` (not from `protean.core` or `protean.utils`)
8. **Issue commands via `current_domain.process()`**: Import from `protean`: `from protean import current_domain`. Call `current_domain.process(CommandClass(...))` to drive other aggregates
9. **Always define at least one terminal state**: Mark the terminating handler `end=True`. `check` reports `PROCESS_MANAGER_UNCLOSED` for a process manager with no `end=True` handler, even when a handler calls `self.mark_as_complete()`. Without a terminal state, the PM accepts events indefinitely
10. **PM fields are persisted as transition events**: After each handler runs, the framework auto-generates a transition event capturing all field values and persists it to the PM's own stream
11. **Completed PMs skip subsequent events**: Once a PM is marked complete, any further events for that correlation value are silently skipped

## Process manager options

| Option | Purpose | Required |
|--------|---------|----------|
| `stream_categories` | List of stream categories to subscribe to | No (`domain.init()` takes them from `aggregates` or from the handled events) |
| `aggregates` | List of aggregate classes (categories inferred) | Alternative to `stream_categories` |
| `stream_category` | Stream name the PM's own transition events are written to; derived from the class name if unset | No |
| `subscription_type` | `"stream"` or `"event_store"` | No |
| `subscription_profile` | `"production"`, `"fast"`, `"batch"`, `"debug"`, `"projection"` | No |
| `subscription_config` | Custom config dict (messages_per_tick, max_retries, etc.) | No |
| `sequential_by` | `True` opts into per-instance sequential processing, partitioned by the field the subscribed category's `correlate` spec maps to | No |
| `suppress_checks` | Diagnostic codes to suppress for this process manager | No |

A stream subscription needs `[outbox] enabled = true` in the domain configuration. In a domain with synchronous processing, `[outbox] enabled = false` is also valid. `domain.init()` raises `ConfigurationError` for a stream handler when no setting turns the outbox on or off. The `production`, `fast`, `batch` and `debug` profiles select a stream subscription.

## Quick example: Dictionary correlation

When PM field names differ from event field names, use a dictionary:

```python
class Invoice(Aggregate):
    ext_order_ref: str

class ExternalPaymentReceived(Event, part_of=Invoice):
    ext_order_ref: str

class ReconciliationCompleted(Event, part_of=Invoice):
    ext_order_ref: str

class PaymentReconciliationPM(ProcessManager, aggregates=[Invoice]):
    order_id: str | None = None
    status: str = field(max_length=20, default="pending")

    @handle(
        ExternalPaymentReceived,
        start=True,
        correlate={"order_id": "ext_order_ref"},
    )
    def on_payment_received(self, event: ExternalPaymentReceived) -> None:
        self.order_id = event.ext_order_ref
        self.status = "received"

    @handle(
        ReconciliationCompleted,
        correlate={"order_id": "ext_order_ref"},
        end=True,
    )
    def on_reconciled(self, event: ReconciliationCompleted) -> None:
        self.status = "reconciled"
```

This extracts `event.ext_order_ref` and uses its value to find the PM instance whose `order_id` holds it.

## Quick example: Issuing commands

Process managers drive other aggregates forward by issuing commands:

```python
# fragment
from protean import current_domain

@handle(OrderPlaced, start=True, correlate="order_id")
def on_order_placed(self, event: OrderPlaced) -> None:
    self.order_id = event.order_id
    self.status = "awaiting_payment"
    current_domain.process(
        RequestPayment(order_id=event.order_id, amount=event.total)
    )
```

If the handler fails after issuing a command, the process manager's own state change rolls back. Every built-in event store except a `sql` store that shares the `default` database writes the command at once, outside the Unit of Work, so the command survives while the transition does not. A `sql` store that shares `default` holds the command until the commit, so the rollback discards the command with the transition. Keep issued commands idempotent so re-issuing one is safe.

## Process manager vs event handler

| Aspect | Event Handler | Process Manager |
|--------|---------------|-----------------|
| **State** | Stateless | Stateful (event-sourced) |
| **Correlation** | None | Explicit via `correlate` |
| **Lifecycle** | N/A | start → intermediate → end |
| **Persistence** | None | Auto-generated transition events |
| **Multi-stream** | Typically single aggregate | Multiple aggregate streams |

**Use an event handler** when each event is handled independently with no memory of prior events.

**Use a process manager** when you need to track state across multiple events from different aggregates to coordinate a multi-step business process.

## Error handling

Override `handle_error` classmethod for custom error recovery during async processing:

```python
import logging

logger = logging.getLogger(__name__)

class Account(Aggregate):
    email: str = field(max_length=254)

class AccountCreated(Event, part_of=Account):
    account_id: str

class EmailVerified(Event, part_of=Account):
    account_id: str

class OnboardingPM(ProcessManager, aggregates=[Account]):
    account_id: str | None = None
    status: str = field(max_length=20, default="new")

    @handle(AccountCreated, start=True, correlate="account_id")
    def on_account_created(self, event) -> None:
        self.account_id = event.account_id
        self.status = "awaiting_email"

    @handle(EmailVerified, correlate="account_id", end=True)
    def on_email_verified(self, event) -> None:
        self.status = "verified"

    @classmethod
    def handle_error(cls, exc: Exception, message) -> None:
        logger.error(f"Onboarding PM failed: {exc}")
```

Only the server engine calls `handle_error`. With `event_processing = "sync"`, `handle_error` does not run. The events go out when the unit of work commits. The handler's exception then reaches the code that commits it, such as the caller of `domain.process()` or the end of a `with UnitOfWork()` block. It arrives as the cause of a `TransactionError` (from `protean.exceptions`). When more than one handler fails, the cause is an `ExceptionGroup` that holds each exception.

## Common mistakes

### Business logic in the process manager

```python
# fragment
from decimal import Decimal


# WRONG: PM is doing business validation
@handle(PaymentConfirmed, correlate="order_id")
def on_payment_confirmed(self, event):
    if event.amount < self.total * Decimal("0.95"):
        current_domain.process(RejectPayment(...))
```

Instead: Keep business logic in aggregates. PM only coordinates.

### Missing terminal state

A PM without `end=True` or `mark_as_complete()` on any handler never finishes, and its stream keeps growing (Key rule 9). The `PROCESS_MANAGER_UNCLOSED` diagnostic reads the `@handle(..., end=True)` flag only. It never inspects `mark_as_complete()` calls, so a PM that completes that way alone is still reported. Mark the terminating handler `end=True` to clear it, or pass `suppress_checks=("PROCESS_MANAGER_UNCLOSED",)` as a class keyword when completion is genuinely decided at runtime.

### Correlation matches by value

Each handler's `correlate` is resolved independently, by `getattr(event, field_name)`, and the PM instance is looked up purely by that value. `OrderPlaced` using `order_id` and `PaymentConfirmed` using `payment_order_id` route to the same instance correctly as long as both hold the same value. Dictionary correlate, `correlate={"order_id": "payment_order_id"}`, resolves the same way; use it to document the mapping for readers.

## Detailed references

### Core Concepts
- [Correlation](references/correlation.md): String vs dictionary correlation, routing mechanics
- [Lifecycle Management](references/lifecycle.md): Start events, completion, transition events
- [Command Issuance](references/command-issuance.md): Issuing commands, coordinator pattern, command persistence
- [Anti-patterns](references/anti-patterns.md): Common mistakes and how to avoid them

### Complete Examples
- [Basic PM (Order Fulfillment)](assets/pm_basic/domain.py): Full lifecycle with string correlation
- [Dictionary Correlation](assets/pm_dict_correlation/domain.py): Mapping different field names
- [Command Issuance](assets/pm_command_issuance/domain.py): Issuing commands via current_domain.process()
- [Error Handling](assets/pm_error_handling/domain.py): Custom handle_error classmethod

### Related Skills
- `event-handler`: Stateless event handlers (contrast with stateful PM)
- `event`: Events are the input to process managers
- `aggregate`: Process managers coordinate aggregates
- `command`: Process managers issue commands to drive aggregates
- `command-handler`: Commands issued by PMs are processed by command handlers

## Verify your work

- [Verify with check](../../references/verify-with-check.md): run `check` and resolve what it reports
