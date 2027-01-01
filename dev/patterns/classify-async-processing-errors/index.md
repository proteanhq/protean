# Classify and Handle Async Processing Errors

## The Problem

An e-commerce platform uses a projector to maintain an `OrderDashboard` projection:

```
import datetime
import logging
import socket
from typing import Any

from protean import (
    Aggregate,
    Domain,
    Event,
    EventHandler,
    Projection,
    Projector,
    handle,
)
from protean.core.projector import on
from protean.fields import auto, field
from protean.utils.eventing import Message
from protean.utils.globals import current_domain

logger = logging.getLogger(__name__)

domain = Domain(name="Storefront")
type OrderId = str


class OrderPlaced(Event, part_of="Order"):
    order_id: OrderId
    customer_id: str
    customer_name: str
    items: list[dict[str, Any]] = field(default_factory=list)
    total: float


class OrderShipped(Event, part_of="Order"):
    order_id: OrderId
    shipped_at: datetime.datetime


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    customer_id: str
    customer_name: str
    items: list[dict[str, Any]] = field(default_factory=list)
    total: float
    status: str = "new"


class OrderDashboard(Projection):
    order_id: OrderId = auto(identifier=True)
    customer_name: str | None = None
    status: str
    total: float | None = None
    shipped_at: datetime.datetime | None = None


class Inventory(Aggregate):
    product_id: str = auto(identifier=True)
    on_hand: int = 0
    reserved: int = 0

    def reserve(self, order_id, quantity):
        self.on_hand -= quantity
        self.reserved += quantity


class Shipment(Aggregate):
    order_id: OrderId
    customer_id: str
    items: list[dict[str, Any]] = field(default_factory=list)
    status: str = "pending"


class OrderDashboardProjector(
    Projector,
    projector_for=OrderDashboard,
    aggregates=[Order],
):
    @on(OrderPlaced)
    def on_order_placed(self, event: OrderPlaced):
        repo = current_domain.repository_for(OrderDashboard)
        repo.add(
            OrderDashboard(
                order_id=event.order_id,
                customer_name=event.customer_name,
                status="placed",
                total=event.total,
            )
        )

    @on(OrderShipped)
    def on_order_shipped(self, event: OrderShipped):
        repo = current_domain.repository_for(OrderDashboard)
        dashboard = repo.get(event.order_id)
        dashboard.status = "shipped"
        dashboard.shipped_at = event.shipped_at
        repo.add(dashboard)
```

On Tuesday, the Elasticsearch cluster is unreachable for an hour. The projector fails on an `OrderShipped` event with a connection timeout. The engine logs the exception and calls the default (no-op) `handle_error`. The subscription retries the event on its recovery passes, each one inside the outage, and then records the position as exhausted. The order stays stuck at "placed" in the dashboard while the write side has already moved to "shipped".

The exhausted position shows up in `protean eventstore dlq list` and in the subscription's `dlq_depth`. The team has no alert on either, so nobody looks.

On Thursday, a developer deploys a new event version that adds a `currency` field to `OrderPlaced`. The projector has not been updated. Every new order fails with a schema mismatch, but the team only monitors HTTP error rates. Async handler failures are invisible.

By Friday, the read model is 72 hours behind the write model. Customer support is working from wrong data.

This is not exotic. It is the *default behavior* of any async pipeline that parks its failures where no alert watches them. The Protean engine is resilient (it never crashes on a handler exception) but resilience without observability is silent data drift.

The root causes are different in kind:

- The Elasticsearch timeout is **transient**. Retrying would succeed.
- The schema mismatch is a **data error**. Retrying will never fix it.
- A bug in the projector's logic is a **logic error**. It needs a code fix, not a retry.

Treating all three the same way (log and continue) is the real problem.

______________________________________________________________________

## The Pattern

Override `handle_error()` in every production handler. Classify each failure into one of three categories and respond accordingly:

| Category        | Examples                                                            | Strategy                                           |
| --------------- | ------------------------------------------------------------------- | -------------------------------------------------- |
| **Transient**   | Network timeouts, lock contention, broker unavailability            | Let the framework retry the message                |
| **Data error**  | Schema mismatch, missing fields, invalid payload                    | Route to DLQ for manual inspection, alert the team |
| **Logic error** | Business rule violations, incorrect calculations, unexpected `None` | Alert immediately, fix the code, replay            |

Classify each exception with these questions, in order:

```
Exception raised in handler
    |
    +-- Is it transient?
    |       Yes --> Log WARNING, let the framework retry it.
    |
    +-- Is it a data problem?
    |       Yes --> Send to DLQ. Alert the team.
    |
    +-- Is it a logic bug?
            Yes --> Alert immediately. Fix the code. Replay.
```

### Why this matters for projectors

Projectors maintain read models. A failed projector update means the read side has diverged from the write side. Unlike a failed event handler (where the consequence might be a delayed side effect) a failed projector creates **stale data that users see**. Projector error handling is therefore especially critical. A transient failure should retry quickly, and a persistent failure should alert immediately.

### The `handle_error` contract

Protean's `HandlerMixin` provides a `handle_error` classmethod that the engine calls whenever a handler raises an exception:

```
# fragment
@classmethod
def handle_error(cls, exc: Exception, message: Message) -> None:
    """Called by the engine when this handler raises an exception.

    The default implementation does nothing. Override to classify
    and respond to errors.
    """
```

The engine processes a failure in these steps:

1. `handler_cls._handle(message)` raises an exception.
1. The engine logs the exception with full traceback.
1. The `TraceEmitter` emits a `handler.failed` trace event.
1. `handler_cls.handle_error(exc, message)` is called inside a `try/except`: If *it* also fails, that secondary exception is logged but does not crash the engine.
1. The subscription keeps the message for another attempt. A stream subscription retries it after `retry_delay_seconds`. An event-store subscription reads on past it and retries it on a later recovery pass. When the attempts run out, the message goes to the DLQ, or the event-store subscription records its position as exhausted. A partitioned stream halts the partition instead, and `enable_dlq = false` or `enable_recovery = false` discards the message.

This means `handle_error` is your **classification hook**. It runs after the failure is already recorded in traces and logs. Its job is to decide what happens next: nothing (for transient errors the framework will retry), DLQ routing, or immediate alerting.

______________________________________________________________________

## Applying the Pattern

### Classifying errors

Build helpers that recognize common failure signatures:

```
TRANSIENT_EXCEPTION_TYPES = (
    ConnectionError,
    TimeoutError,
    socket.timeout,
    OSError,
)

TRANSIENT_PATTERNS = (
    "deadlock",
    "lock timeout",
    "connection reset",
    "too many connections",
)

DATA_ERROR_TYPES = (
    KeyError,
    TypeError,
    ValueError,
)

DATA_ERROR_PATTERNS = (
    "missing required field",
    "invalid type",
    "schema",
    "deserialization",
)


def _is_transient(exc: Exception) -> bool:
    """Determine if an exception is transient and likely to succeed on retry."""
    if isinstance(exc, ExceptionGroup):
        # Retrying re-runs every sibling that an idempotency marker does not
        # skip, so it only helps when all of them failed transiently.
        return all(_is_transient(inner) for inner in exc.exceptions)
    if isinstance(exc, TRANSIENT_EXCEPTION_TYPES):
        return True
    msg = str(exc).lower()
    return any(p in msg for p in TRANSIENT_PATTERNS)


def _is_data_error(exc: Exception) -> bool:
    """Determine if an exception is caused by bad message data."""
    if isinstance(exc, ExceptionGroup):
        # One member blaming the message data is enough: a retry will hit the
        # same bad payload.
        return any(_is_data_error(inner) for inner in exc.exceptions)
    if isinstance(exc, DATA_ERROR_TYPES):
        return True
    msg = str(exc).lower()
    return any(p in msg for p in DATA_ERROR_PATTERNS)
```

Classify the members of an `ExceptionGroup`

When an event handler or projector has several `@handle` methods for one event and more than one of them fails, `handle_error` receives an `ExceptionGroup` holding each failure. A classifier that only asks `isinstance(exc, ConnectionError)` sees the group, matches nothing, and treats a passing network blip as a logic error. Recurse into `exc.exceptions`, as the functions above do. `except*` matches a group too, but `handle_error` receives the exception as an argument and does not raise it. To use `except*`, you first re-raise the exception inside a `try`.

Note

This classification is domain-specific. If your projection store is Elasticsearch, add `ConnectionTimeout` and `TransportError` to the transient list. If you use a third-party API, add its rate-limit and gateway-timeout exceptions.

### Transient errors: let the framework retry

Transient errors resolve themselves. Protean retries a failed message in two places:

- **In the handler.** With `transient_retry` turned on (it is off by default), a handler that raises `ConnectionError`, `TimeoutError` or `SendError` runs again in place, with exponential backoff, before the failure leaves the handler. `handle_error` only sees the failure once these retries run out. See [Transient retry](https://docs.proteanhq.com/dev/guides/server/error-handling/#transient-retry).
- **In the subscription.** The subscription that delivered the message tries it again after a failure. `max_retries` sets when the subscription gives up. The two subscription types retry differently:
  - A stream subscription retries straight away, waiting `retry_delay_seconds` between attempts. It stops after `max_retries` attempts in total.
  - An event store subscription moves past the failed message and retries it on a later recovery pass. A pass runs every `recovery_interval_seconds` and waits `retry_delay_seconds` before each retry. It retries `max_retries` times after the first failure, so it makes one attempt more than a stream subscription with the same value. With `enable_recovery` set to `False`, it does not retry at all.

See [Server Configuration](https://docs.proteanhq.com/dev/reference/server/configuration/#configuration-options-reference) for the defaults.

The subscription retries every failure, whatever `handle_error` decides. `handle_error` cannot stop a retry, and the engine calls it again after each failed attempt. A data or logic error therefore reaches your alert more than once, so deduplicate alerts by message id.

For transient errors, the best action in `handle_error` is minimal logging:

```
# Stand-ins for the team's alerting tools. They record each alert so a test
# can see which path a failure took.
alerts: list[tuple[str, str, Exception]] = []


def _alert_data_error(handler_name, exc, message):
    alerts.append(("data", handler_name, exc))


def _alert_logic_error(handler_name, exc, message):
    alerts.append(("logic", handler_name, exc))


def _alert_stale_projection(handler_name, exc, message):
    alerts.append(("stale", handler_name, exc))


class InventoryEventHandler(
    EventHandler,
    part_of=Inventory,
    stream_category=Order.meta_.stream_category,
):
    @handle(OrderPlaced)
    def reserve_inventory(self, event: OrderPlaced):
        repo = current_domain.repository_for(Inventory)
        for item in event.items:
            inventory = repo.get(item["product_id"])
            inventory.reserve(
                order_id=event.order_id,
                quantity=item["quantity"],
            )
            repo.add(inventory)

    @classmethod
    def handle_error(cls, exc: Exception, message: Message) -> None:
        if _is_transient(exc):
            logger.warning(
                "Transient error in %s, will retry: %s",
                cls.__name__,
                exc,
            )
            return

        if _is_data_error(exc):
            logger.error(
                "Data error in %s, message_id=%s: %s",
                cls.__name__,
                message.metadata.headers.id if message.metadata else "unknown",
                exc,
                exc_info=exc,
            )
            _alert_data_error(cls.__name__, exc, message)
            return

        # Logic error: alert immediately
        logger.critical(
            "Logic error in %s, message_id=%s: %s",
            cls.__name__,
            message.metadata.headers.id if message.metadata else "unknown",
            exc,
            exc_info=exc,
        )
        _alert_logic_error(cls.__name__, exc, message)
```

The handler is `part_of=Inventory`, but `OrderPlaced` belongs to `Order`. By default, an event handler reads its own aggregate's stream. This handler sets `stream_category` to name the order stream. Without it, the engine would never deliver `OrderPlaced` to the handler.

The log calls pass `exc_info=exc`. That attaches the traceback of the exception `handle_error` received. `exc_info=True` reads the exception being handled at that moment instead, which is empty when the method runs outside an `except` block, as it does in a test.

### Data errors: route to DLQ

Data errors will never succeed on retry. Protean's `StreamSubscription` moves messages to DLQ streams (`{stream_category}:dlq`) after exhausting retries. In `handle_error`, you can alert proactively when you recognize a data problem:

```
class ShippingEventHandler(
    EventHandler,
    part_of=Shipment,
    stream_category=Order.meta_.stream_category,
):
    @handle(OrderPlaced)
    def create_shipment(self, event: OrderPlaced):
        repo = current_domain.repository_for(Shipment)
        repo.add(
            Shipment(
                order_id=event.order_id,
                customer_id=event.customer_id,
                items=event.items,
                status="pending",
            )
        )

    @classmethod
    def handle_error(cls, exc: Exception, message: Message) -> None:
        if _is_transient(exc):
            logger.warning("Transient error in %s: %s", cls.__name__, exc)
            return

        if _is_data_error(exc):
            logger.error(
                "Data error in %s -- message will move to DLQ. "
                "message_id=%s, type=%s, error=%s",
                cls.__name__,
                message.metadata.headers.id if message.metadata else "unknown",
                message.metadata.headers.type if message.metadata else "unknown",
                exc,
                exc_info=exc,
            )
            _alert_data_error(cls.__name__, exc, message)
            return

        _alert_logic_error(cls.__name__, exc, message)
```

Warning

Do not silently swallow data errors. DLQ messages that nobody monitors are the same as lost messages.

### Logic errors: alert immediately, don't retry

Logic errors are bugs: a projector dividing by zero, a handler assuming a field that no longer exists. They fail identically on every retry.

```
class OrderDashboardProjector(
    Projector,
    projector_for=OrderDashboard,
    aggregates=[Order],
):
    @on(OrderPlaced)
    def on_order_placed(self, event: OrderPlaced):
        repo = current_domain.repository_for(OrderDashboard)
        repo.add(
            OrderDashboard(
                order_id=event.order_id,
                customer_name=event.customer_name,
                status="placed",
                total=event.total,
            )
        )

    @on(OrderShipped)
    def on_order_shipped(self, event: OrderShipped):
        repo = current_domain.repository_for(OrderDashboard)
        dashboard = repo.get(event.order_id)
        dashboard.status = "shipped"
        dashboard.shipped_at = event.shipped_at
        repo.add(dashboard)


    @classmethod
    def handle_error(cls, exc: Exception, message: Message) -> None:
        if _is_transient(exc):
            logger.warning(
                "Transient error in %s (projection may be stale): %s",
                cls.__name__,
                exc,
            )
            return

        # For projectors, any non-transient error means a stale read model
        logger.critical(
            "%s in %s -- projection is stale. message_id=%s, error=%s",
            "Data error" if _is_data_error(exc) else "Logic error (BUG)",
            cls.__name__,
            message.metadata.headers.id if message.metadata else "unknown",
            exc,
            exc_info=exc,
        )
        _alert_stale_projection(cls.__name__, exc, message)
```

Note the escalation: transient errors log at `WARNING`, data errors at `ERROR`, logic errors at `CRITICAL`. This maps directly to monitoring thresholds.

### A reusable error classification mixin

To avoid repeating the classification logic in every handler, extract it into a mixin:

```
# A handler or a projector gets a ``Message``. A subscriber gets the raw payload.
type FailedMessage = Message | dict[str, Any]


class ErrorClassificationMixin:
    """Classifies handler exceptions into transient, data, and logic errors.

    Subclasses override ``on_transient_error``, ``on_data_error``, or
    ``on_logic_error`` to customize behavior per handler.
    """

    _extra_transient_types: tuple = ()
    _extra_data_error_types: tuple = ()

    @classmethod
    def handle_error(cls, exc: Exception, message: FailedMessage) -> None:
        if cls._classify_transient(exc):
            cls.on_transient_error(exc, message)
        elif cls._classify_data_error(exc):
            cls.on_data_error(exc, message)
        else:
            cls.on_logic_error(exc, message)

    @classmethod
    def _classify_transient(cls, exc: Exception) -> bool:
        # Retrying re-runs every sibling that an idempotency marker does not
        # skip, so it only helps when all of them failed transiently.
        if isinstance(exc, ExceptionGroup):
            return all(cls._classify_transient(e) for e in exc.exceptions)
        types = TRANSIENT_EXCEPTION_TYPES + cls._extra_transient_types
        if isinstance(exc, types):
            return True
        msg = str(exc).lower()
        return any(p in msg for p in TRANSIENT_PATTERNS)

    @classmethod
    def _classify_data_error(cls, exc: Exception) -> bool:
        # A group means several sibling methods failed. One member blaming the
        # message data is enough, since a retry hits the same payload.
        if isinstance(exc, ExceptionGroup):
            return any(cls._classify_data_error(e) for e in exc.exceptions)
        types = DATA_ERROR_TYPES + cls._extra_data_error_types
        if isinstance(exc, types):
            return True
        msg = str(exc).lower()
        return any(p in msg for p in DATA_ERROR_PATTERNS)

    @classmethod
    def on_transient_error(cls, exc: Exception, message: FailedMessage) -> None:
        logger.warning("Transient error in %s: %s", cls.__name__, exc)

    @classmethod
    def on_data_error(cls, exc: Exception, message: FailedMessage) -> None:
        logger.error("Data error in %s: %s", cls.__name__, exc, exc_info=exc)

    @classmethod
    def on_logic_error(cls, exc: Exception, message: FailedMessage) -> None:
        logger.critical("Logic error in %s: %s", cls.__name__, exc, exc_info=exc)
```

Use it in handlers:

```
class _PagerDuty:
    """Stand-in for the PagerDuty client. It records each incident."""

    def __init__(self):
        self.incidents = []

    def trigger(self, **incident):
        self.incidents.append(incident)


pagerduty = _PagerDuty()
class InventoryEventHandler(
    ErrorClassificationMixin,
    EventHandler,
    part_of=Inventory,
    stream_category=Order.meta_.stream_category,
):
    @handle(OrderPlaced)
    def reserve_inventory(self, event: OrderPlaced):
        repo = current_domain.repository_for(Inventory)
        for item in event.items:
            inventory = repo.get(item["product_id"])
            inventory.reserve(order_id=event.order_id, quantity=item["quantity"])
            repo.add(inventory)

    @classmethod
    def on_logic_error(cls, exc: Exception, message: FailedMessage) -> None:
        super().on_logic_error(exc, message)
        pagerduty.trigger(
            summary=f"Logic error in {cls.__name__}: {exc}",
            severity="critical",
        )
```

For projectors, add a subclass that elevates all non-transient errors:

```
class ProjectorErrorMixin(ErrorClassificationMixin):
    """Elevated alerting for projector failures -- any non-transient error
    means the read model is stale and users see wrong data."""

    @classmethod
    def on_data_error(cls, exc: Exception, message: FailedMessage) -> None:
        super().on_data_error(exc, message)
        _alert_stale_projection(cls.__name__, exc, message)

    @classmethod
    def on_logic_error(cls, exc: Exception, message: FailedMessage) -> None:
        super().on_logic_error(exc, message)
        _alert_stale_projection(cls.__name__, exc, message)


class OrderDashboardProjector(
    ProjectorErrorMixin,
    Projector,
    projector_for=OrderDashboard,
    aggregates=[Order],
):
    @on(OrderPlaced)
    def on_order_placed(self, event: OrderPlaced):
        repo = current_domain.repository_for(OrderDashboard)
        repo.add(
            OrderDashboard(
                order_id=event.order_id,
                status="placed",
                total=event.total,
            )
        )
```

### Subscribers follow the same pattern

Subscribers that consume messages from external brokers also have `handle_error`. The same classification applies:

```
class MarkOrderPaid(Command, part_of="Order"):
    order_id: OrderId
    amount: float


class PaymentCompletedSubscriber(
    ErrorClassificationMixin,
    Subscriber,
    stream="payments::completed",
):
    def __call__(self, payload: dict) -> None:
        current_domain.process(
            MarkOrderPaid(order_id=payload["order_id"], amount=payload["amount"])
        )
```

A subscriber's `handle_error` receives the raw broker payload, a `dict`, as its `message`. The mixin's default hooks do not read the message, so they work for both. An override on a subscriber that reads `message.metadata` would fail, so read the payload's keys there instead.

### Using the TraceEmitter

The engine's `TraceEmitter` emits structured trace events to Redis for every handler exception. The Observatory dashboard tracks these in real time:

- **`handler.failed`**: Handler name, message ID, stream, duration, error.
- **`message.dlq`**: Emitted when a stream or broker subscription moves a message to the DLQ after its retries run out.
- **`message.nacked`**: Emitted on each retry attempt.

Monitor the ratio of `handler.failed` to `handler.completed`. A sudden spike indicates a systemic problem (deployment bug, infrastructure outage). A steady low rate of failures indicates data quality issues.

______________________________________________________________________

## Anti-Patterns

### Silently swallowing errors

```
# fragment
# WRONG: No handle_error override in production.
class AccountEventHandler(EventHandler, part_of=Account):

    @handle(AccountCreated)
    def on_account_created(self, event: AccountCreated):
        ...

    # Failures are logged by the engine but nobody is alerted.
```

**Why it's wrong:** If nobody reads the logs, the failure is invisible. The read model diverges silently.

**Fix:** Always override `handle_error` in production handlers.

### Retrying logic errors

```
# fragment
# WRONG: Retrying a division by zero will never succeed.
@classmethod
def handle_error(cls, exc: Exception, message: Message) -> None:
    cls._handle(message)  # Same input, same bug
```

**Why it's wrong:** Logic errors are deterministic. Retrying wastes resources and delays the real fix.

**Fix:** Classify the error first. Only transient errors benefit from retry.

### No monitoring on DLQ depth

```
# fragment
# WRONG: Messages go to DLQ but nobody checks.
@classmethod
def handle_error(cls, exc: Exception, message: Message) -> None:
    if not _is_transient(exc):
        logger.error("Sending to DLQ: %s", exc)
        # ... but no alert, no metric, no dashboard
```

**Why it's wrong:** a DLQ holds failures, it does not resolve them. Unmonitored DLQ depth grows silently.

**Fix:** Alert on DLQ depth. Export `message.dlq` trace events to your monitoring system.

### Catching exceptions inside the handler method

```
# fragment
# WRONG: Swallowing exceptions inside the handler.
@handle(OrderPlaced)
def on_order_placed(self, event: OrderPlaced):
    try:
        repo = current_domain.repository_for(OrderDashboard)
        repo.add(OrderDashboard(order_id=event.order_id, status="placed"))
    except Exception as exc:
        logger.error("Failed: %s", exc)
        # Swallowed! Engine thinks handler succeeded.
        # handle_error is never called. No retry, no DLQ.
```

**Why it's wrong:** The engine emits `handler.completed` instead of `handler.failed`. The `handle_error` hook is never invoked. The message is acknowledged and lost.

**Fix:** Let exceptions propagate. The engine's error pipeline (log, trace, `handle_error`, continue) is designed to catch them.

### Custom retry logic in handle_error

```
# fragment
# WRONG: Rolling your own retry loop.
@classmethod
def handle_error(cls, exc: Exception, message: Message) -> None:
    for attempt in range(3):
        try:
            time.sleep(2 ** attempt)
            cls._handle(message)
            return
        except Exception:
            continue
```

**Why it's wrong:** The subscription already retries failed messages, and `transient_retry` retries transient failures with exponential backoff. A custom retry loop blocks the engine's event loop and bypasses the `TraceEmitter`.

**Fix:** Trust the framework's retry infrastructure. Configure `max_retries` on the subscription, or turn on `transient_retry`, instead.

______________________________________________________________________

## Summary

| Error Category  | Recognition                                                   | Strategy                                             | Retry helps? | Alert Level |
| --------------- | ------------------------------------------------------------- | ---------------------------------------------------- | ------------ | ----------- |
| **Transient**   | `ConnectionError`, `TimeoutError`, deadlock messages          | Let the framework retry the message                  | Yes          | `WARNING`   |
| **Data error**  | `KeyError`, `TypeError`, schema/deserialization messages      | Route to DLQ, alert team                             | No           | `ERROR`     |
| **Logic error** | Everything else (bugs, unexpected `None`, wrong calculations) | Alert immediately, fix code, replay from event store | No           | `CRITICAL`  |

The default `handle_error` is a no-op by design. It keeps the engine running. In production, override it in every handler to classify failures, route to the right recovery path, and ensure that no error goes unnoticed. Transient errors heal themselves. Data errors need human inspection. Logic errors need code fixes. Treating them all the same way produces silent data drift.

______________________________________________________________________

Related reading

**Patterns:**

- [Idempotent Event Handlers](https://docs.proteanhq.com/dev/patterns/idempotent-event-handlers/index.md): Safe replay when retrying.
- [Message Tracing](https://docs.proteanhq.com/dev/patterns/message-tracing/index.md): Correlation and causation IDs for debugging failed handlers.

**Concepts:**

- [Engine](https://docs.proteanhq.com/dev/concepts/async-processing/engine/index.md): How the async processing engine works.
- [Outbox](https://docs.proteanhq.com/dev/concepts/async-processing/outbox/index.md): Reliable message delivery with retry.

**Guides:**

- [Event Handlers](https://docs.proteanhq.com/dev/guides/consume-state/event-handlers/index.md): Defining and configuring event handlers.
