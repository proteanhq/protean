# Event Sourcing Tests

ES

Protean provides a fluent test DSL for event-sourced aggregates through the `protean.testing` module. It lets you write integration tests that exercise the full command processing pipeline (command handler, aggregate method, repository, unit of work, and event store) in three words:

```
# fragment
from protean.testing import given


def test_given_after_process(order_created, order_confirmed, initiate_payment):
    order = given(Order, order_created, order_confirmed).process(initiate_payment)

    assert order.accepted
    assert order.status == "PAYMENT_PENDING"
```

*"Given an Order after order_created and order_confirmed, process initiate_payment."*

Every `.process()` call runs through the real pipeline (command handler, aggregate loading, event store writes) with no mocks. For testing non-event-sourced aggregates, see [Application Tests](https://docs.proteanhq.com/dev/guides/testing/application-tests/index.md).

The examples on this page test this event-sourced `Order`:

The domain under test

```
# fragment
from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Event,
    ValueObject,
    apply,
    handle,
)
from protean.exceptions import ValidationError
from protean.fields import Float, Identifier, String
from protean.fields import ValueObject as ValueObjectField
from protean.utils.globals import current_domain

domain = Domain(name="Ordering")


class Pricing(ValueObject):
    grand_total: Float(required=True)


class OrderCreated(Event, part_of="Order"):
    order_id: Identifier(required=True)
    customer: String(required=True)
    amount: Float(required=True)


class OrderConfirmed(Event, part_of="Order"):
    order_id: Identifier(required=True)


class PaymentPending(Event, part_of="Order"):
    order_id: Identifier(required=True)
    payment_id: String(required=True)


class PaymentFailed(Event, part_of="Order"):
    order_id: Identifier(required=True)
    payment_id: String(required=True)


class Order(Aggregate, event_sourced=True):
    order_id: Identifier(identifier=True)
    customer: String(max_length=100)
    pricing = ValueObjectField(Pricing)
    status: String(max_length=20)

    @classmethod
    def create(cls, order_id, customer, amount):
        order = cls._create_new(order_id=order_id)
        order.raise_(OrderCreated(order_id=order_id, customer=customer, amount=amount))
        return order

    def confirm(self):
        self.raise_(OrderConfirmed(order_id=self.order_id))

    def initiate_payment(self, payment_id):
        if self.status != "CONFIRMED":
            raise ValidationError(
                {"status": ["Order must be confirmed before payment"]}
            )
        self.raise_(PaymentPending(order_id=self.order_id, payment_id=payment_id))

    @apply
    def on_created(self, event: OrderCreated):
        self.order_id = event.order_id
        self.customer = event.customer
        self.pricing = Pricing(grand_total=event.amount)
        self.status = "CREATED"

    @apply
    def on_confirmed(self, event: OrderConfirmed):
        self.status = "CONFIRMED"

    @apply
    def on_payment_pending(self, event: PaymentPending):
        self.status = "PAYMENT_PENDING"

    @apply
    def on_payment_failed(self, event: PaymentFailed):
        self.status = "CONFIRMED"


class CreateOrder(Command, part_of=Order):
    order_id: Identifier(identifier=True)
    customer: String(required=True)
    amount: Float(required=True)


class ConfirmOrder(Command, part_of=Order):
    order_id: Identifier(identifier=True)


class InitiatePayment(Command, part_of=Order):
    order_id: Identifier(identifier=True)
    payment_id: String(required=True)


class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(CreateOrder)
    def create_order(self, command: CreateOrder):
        order = Order.create(command.order_id, command.customer, command.amount)
        current_domain.repository_for(Order).add(order)
        return order.order_id  # the DSL finds the new aggregate by this id

    @handle(ConfirmOrder)
    def confirm_order(self, command: ConfirmOrder):
        repo = current_domain.repository_for(Order)
        order = repo.get(command.order_id)
        order.confirm()
        repo.add(order)

    @handle(InitiatePayment)
    def initiate_payment(self, command: InitiatePayment):
        repo = current_domain.repository_for(Order)
        order = repo.get(command.order_id)
        order.initiate_payment(command.payment_id)
        repo.add(order)
```

## The Three Words

### `given(AggregateCls, *events)`

Entry point. Pass the aggregate class and zero or more past domain events that constitute the aggregate's history:

```
# fragment
given(Order)                                    # no history (create command)
given(Order, order_created)                     # one history event
given(Order, order_created, order_confirmed)    # multiple history events
```

### `.after(*events)`

Accumulate more history events. Maps to BDD "And given" steps. Returns self for chaining:

```
# fragment
given(Order).after(order_created).after(order_confirmed)
```

### `.process(command)`

Dispatch a command through the domain's full processing pipeline. Seeds the event store with given events, then calls `domain.process(command)`. Returns self:

```
# fragment
order = given(Order, order_created, order_confirmed).process(initiate_payment)
```

The given events must leave the aggregate in a state that a load accepts. When they leave a required field unset or break a `post` invariant, `.process()` raises `ValidationError`.

## Multi-Command Chaining

Call `.process()` multiple times to build up aggregate state through the real pipeline, no hand-crafted event fixtures needed:

```
# fragment
def test_multi_command_chaining():
    oid = str(uuid4())
    order = (
        given(Order)
        .process(CreateOrder(order_id=oid, customer="Alice", amount=99.99))
        .process(ConfirmOrder(order_id=oid))
        .process(InitiatePayment(order_id=oid, payment_id="pay-001"))
    )

    assert order.accepted
    assert order.status == "PAYMENT_PENDING"
```

Each `.process()` runs the command through the real pipeline. The event store collects the events from each command, as it does in production.

After chaining:

- `.events` contains events from the **last** `.process()` call only.
- `.all_events` contains events from **all** `.process()` calls.
- `.accepted` / `.rejected` reflects the **last** `.process()` call.

```
# fragment
def test_events_hold_only_the_last_command():
    oid = str(uuid4())
    order = (
        given(Order)
        .process(CreateOrder(order_id=oid, customer="Alice", amount=99.99))
        .process(ConfirmOrder(order_id=oid))
    )

    # .events has only the last command's events
    assert OrderConfirmed in order.events
    assert OrderCreated not in order.events

    # .all_events has everything
    assert order.all_events.types == [OrderCreated, OrderConfirmed]
```

### When to Use Which Pattern

| Pattern                                    | Use when                                                                                                                                       |
| ------------------------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------- |
| `given(Order, e1, e2).process(cmd)`        | You need precise control over history, specific event field values, edge-case states, or states that can't easily be reached through commands. |
| `given(Order).process(cmd1).process(cmd2)` | You're testing a lifecycle or user journey. The setup steps aren't the focus; the final command is.                                            |
| `Order.from_events([e1, e2])`              | Unit testing aggregate logic directly, without the command pipeline.                                                                           |

Both patterns coexist. Event-based `given()` gives you precise control over the aggregate's history. Its fixtures need an update when the aggregate changes which events a command raises. Command chaining gives lifecycle-level testing, and a chained test keeps working through that change.

## Asserting Outcomes

After `.process()`, the result object provides:

### Aggregate State

Attribute access is proxied to the underlying aggregate:

```
# fragment
def test_aggregate_state(order_created, order_confirmed, initiate_payment):
    order = given(Order, order_created, order_confirmed).process(initiate_payment)

    assert order.status == "PAYMENT_PENDING"
    assert order.customer == "Alice"
    assert order.pricing.grand_total == 99.99  # deep access works
    assert isinstance(order.aggregate, Order)  # the raw aggregate
```

### Accepted or Rejected

```
# fragment
def test_accepted_command(order_created, order_confirmed, initiate_payment):
    order = given(Order, order_created, order_confirmed).process(initiate_payment)

    assert order.accepted  # command processed without exception
    assert not order.rejected  # command raised no exception
    assert order.rejection is None  # the exception object, or None
    assert order.rejection_messages == []  # error strings, empty when accepted
```

### Rejection Messages

For cleaner error assertions, use `.rejection_messages`, a flat list of error strings extracted from the exception:

```
# fragment
def test_rejection_messages(order_created, initiate_payment):
    order = given(Order, order_created).process(initiate_payment)

    assert order.rejected
    assert "Order must be confirmed before payment" in order.rejection_messages
```

This works with `ValidationError` (flattens the `messages` dict) and other exception types (wraps as `[str(exc)]`). Returns `[]` when the command was accepted.

### Events (EventLog)

New events raised by the command are available via `.events`. The `EventLog` class supports Python's container operations, such as `in`, truthiness, and indexing:

```
# fragment
def test_event_log(order_created, order_confirmed, initiate_payment):
    order = given(Order, order_created, order_confirmed).process(initiate_payment)

    # Presence check
    assert PaymentPending in order.events

    # Truthiness: truthy when non-empty, falsy when empty
    assert order.events

    # Access by type (first match; raises KeyError if missing)
    assert order.events[PaymentPending].payment_id == "pay-001"

    # Safe access (returns None if missing)
    assert order.events.get(PaymentFailed) is None

    # First and last event
    assert order.events.first is order.events[0]
    assert order.events.last is order.events[-1]

    # Ordered type list
    assert order.events.types == [PaymentPending]

    # Count
    assert len(order.events) == 1

    # All events of a type
    assert len(order.events.of_type(PaymentPending)) == 1

    # Iteration
    for event in order.events:
        print(event)

    # Access by index
    assert order.events[0].payment_id == "pay-001"
```

### Raw Aggregate

If you need the aggregate instance directly:

```
# fragment
def test_raw_aggregate(order_created, order_confirmed, initiate_payment):
    order = given(Order, order_created, order_confirmed).process(initiate_payment)

    assert isinstance(order.aggregate, Order)
```

## Complete Examples

### Testing a Create Command

When testing a command that creates a new aggregate, use `given()` with no history events. The command handler must return the aggregate identifier so that the DSL can locate the aggregate in the event store:

```
# fragment
def test_create_order():
    order = given(Order).process(
        CreateOrder(order_id="ord-1", customer="Alice", amount=99.99)
    )

    assert order.accepted
    assert OrderCreated in order.events
    assert order.status == "CREATED"
    assert order.customer == "Alice"
```

### Testing a Command with History

Seed the aggregate's history and then process a command that depends on that state:

```
# fragment
def test_confirm_order(order_created):
    order = given(Order, order_created).process(
        ConfirmOrder(order_id=order_created.order_id)
    )

    assert order.accepted
    assert OrderConfirmed in order.events
    assert order.status == "CONFIRMED"
```

### Testing Command Rejection

When a command violates a business rule, the exception is captured and the aggregate reflects the pre-command state:

```
# fragment
def test_cannot_pay_unconfirmed_order(order_created, initiate_payment):
    order = given(Order, order_created).process(initiate_payment)

    assert order.rejected
    assert "Order must be confirmed before payment" in order.rejection_messages
    assert not order.events
    assert order.status == "CREATED"  # unchanged
```

### Testing with Multiple History Events

Use `.after()` or pass multiple events to `given()`:

```
# fragment
def test_payment_on_confirmed_order(order_created, order_confirmed, initiate_payment):
    order = given(Order, order_created).after(order_confirmed).process(initiate_payment)

    assert order.accepted
    assert PaymentPending in order.events
    assert order.events[PaymentPending].payment_id == "pay-001"
```

### Testing Event Attributes

Access event fields through the `EventLog`:

```
# fragment
def test_payment_event_carries_payment_id(order_created, order_confirmed):
    order = given(Order, order_created, order_confirmed).process(
        InitiatePayment(order_id=order_created.order_id, payment_id="pay-42")
    )

    event = order.events[PaymentPending]
    assert event.payment_id == "pay-42"
    assert event.order_id == order_created.order_id
```

### Testing a Full Lifecycle

Use multi-command chaining to test a complete user journey:

```
# fragment
def test_order_lifecycle():
    oid = str(uuid4())
    order = (
        given(Order)
        .process(CreateOrder(order_id=oid, customer="Alice", amount=99.99))
        .process(ConfirmOrder(order_id=oid))
        .process(InitiatePayment(order_id=oid, payment_id="pay-001"))
    )

    assert order.accepted
    assert order.status == "PAYMENT_PENDING"
    assert order.all_events.types == [OrderCreated, OrderConfirmed, PaymentPending]
```

### Testing Rejection Mid-Chain

When a chained command fails, the aggregate reflects the state from prior successful commands:

```
# fragment
def test_cannot_pay_without_confirming():
    oid = str(uuid4())
    order = (
        given(Order)
        .process(CreateOrder(order_id=oid, customer="Alice", amount=99.99))
        .process(InitiatePayment(order_id=oid, payment_id="pay-001"))
    )

    assert order.rejected
    assert "Order must be confirmed before payment" in order.rejection_messages
    assert order.status == "CREATED"  # reflects state after CreateOrder
```

## Process Managers and Projections

`given()` also tests a process manager and a projection. Both run the events you pass and need no command. The examples add these elements to the domain above:

The process manager and the projection under test

```
# fragment
from protean import ProcessManager


class PaymentTracking(ProcessManager, stream_categories=["ordering::order"]):
    order_id: Identifier()
    status: String(default="new")

    @handle(OrderConfirmed, start=True, correlate="order_id")
    def on_order_confirmed(self, event: OrderConfirmed) -> None:
        self.order_id = event.order_id
        self.status = "awaiting_payment"

    @handle(PaymentPending, correlate="order_id")
    def on_payment_pending(self, event: PaymentPending) -> None:
        self.status = "payment_pending"

    @handle(PaymentFailed, correlate="order_id", end=True)
    def on_payment_failed(self, event: PaymentFailed) -> None:
        self.status = "failed"


from protean import Projection, Projector
from protean.core.projector import on


class OrderSummary(Projection):
    order_id: Identifier(identifier=True)
    customer: String()
    status: String()


class OrderSummaryProjector(Projector, projector_for=OrderSummary, aggregates=[Order]):
    @on(OrderCreated)
    def on_order_created(self, event: OrderCreated) -> None:
        current_domain.repository_for(OrderSummary).add(
            OrderSummary(
                order_id=event.order_id, customer=event.customer, status="CREATED"
            )
        )

    @on(OrderConfirmed)
    def on_order_confirmed(self, event: OrderConfirmed) -> None:
        repo = current_domain.repository_for(OrderSummary)
        summary = repo.get(event.order_id)
        summary.status = "CONFIRMED"
        repo.add(summary)
```

### Testing a Process Manager

Pass the process manager class first, and then the events it reacts to:

```
# fragment
from ordering_es import (
    OrderConfirmed,
    OrderCreated,
    OrderSummary,
    PaymentFailed,
    PaymentPending,
    PaymentTracking,
)

from protean.testing import given


def test_payment_tracking_waits_for_the_payment():
    tracking = given(
        PaymentTracking,
        OrderConfirmed(order_id="o1"),
        PaymentPending(order_id="o1", payment_id="pay-1"),
    )

    assert tracking.status == "payment_pending"
    assert tracking.transition_count == 2
    assert not tracking.is_complete


def test_payment_tracking_ends_when_the_payment_fails():
    tracking = given(
        PaymentTracking,
        OrderConfirmed(order_id="o1"),
        PaymentFailed(order_id="o1", payment_id="pay-1"),
    )

    assert tracking.status == "failed"
    assert tracking.is_complete
```

The result gives you the state of the process manager, `transition_count` and `is_complete`.

### Testing a Projection

Pass only events, then name the projection and the record to load in `.then()`. The events go through their projectors and event handlers first:

```
# fragment
def test_the_summary_follows_the_order():
    summary = given(
        OrderCreated(order_id="o1", customer="Alice", amount=99.99),
        OrderConfirmed(order_id="o1"),
    ).then(OrderSummary, order_id="o1")

    assert summary.found
    summary.has(customer="Alice", status="CONFIRMED")


def test_an_unknown_order_has_no_summary():
    summary = given(
        OrderCreated(order_id="o1", customer="Alice", amount=99.99),
    ).then(OrderSummary, order_id="o2")

    assert summary.not_found
```

`.has()` compares the record's fields, and fails the test when a value differs or the record is missing.

## Test Setup

### conftest.py for Event-Sourced Tests

Event-sourced tests use the same `DomainFixture` setup as other Protean tests. `.process(command)` passes `asynchronous=False` to `domain.process()`, so the handler runs in process whatever `command_processing` is set to. In your project these fixtures go in `tests/conftest.py`, and they import `domain` from your application's package (`ordering_es` here):

```
# fragment
from uuid import uuid4

import pytest
from ordering_es import InitiatePayment, OrderConfirmed, OrderCreated, domain

from protean.integrations.pytest import DomainFixture


@pytest.fixture(scope="session")
def app_fixture():
    domain.config["event_processing"] = "sync"
    domain.config["command_processing"] = "sync"

    fixture = DomainFixture(domain)
    fixture.setup()
    yield fixture
    fixture.teardown()


@pytest.fixture(autouse=True)
def _ctx(app_fixture):
    with app_fixture.domain_context():
        yield
```

### Event Fixtures

Define reusable event fixtures for your aggregate's history in the same `conftest.py`, so every test module can use them:

```
# fragment
@pytest.fixture
def order_id():
    return str(uuid4())


@pytest.fixture
def order_created(order_id):
    return OrderCreated(order_id=order_id, customer="Alice", amount=99.99)


@pytest.fixture
def order_confirmed(order_id):
    return OrderConfirmed(order_id=order_id)


@pytest.fixture
def initiate_payment(order_id):
    return InitiatePayment(order_id=order_id, payment_id="pay-001")
```

## API Reference

[Testing DSL](https://docs.proteanhq.com/dev/api/testing/index.md) documents `given()`, `AggregateResult`, `EventLog` and the other result objects.
