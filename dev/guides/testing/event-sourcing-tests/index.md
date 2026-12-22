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

Both patterns coexist. Event-based `given()` gives you precise control over the aggregate's history. Command chaining gives lifecycle-level testing.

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

## Test Setup

### conftest.py for Event-Sourced Tests

Event-sourced tests use the same `DomainFixture` setup as other Protean tests. The domain must have `event_processing` and `command_processing` set to `"sync"`. In your project these fixtures go in `tests/conftest.py`, and they import `domain` from your application's package (`ordering_es` here):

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

## Design Notes

### Why Integration Tests, Not Unit Tests

`.process(command)` calls `domain.process()`. The same entry point as production code. Nothing is mocked. This gives you confidence that the full pipeline works correctly: command handler routing, aggregate loading from the event store, business method execution, event raising, and persistence.

### Why `__getattr__` Proxy

`order.status` works because `AggregateResult.__getattr__` delegates to the underlying aggregate. This keeps tests reading like domain language rather than test infrastructure.

### Why EventLog Uses Python Operators

`in` for presence, `[]` for access, `len` for count, `bool` for truthiness, `for` for iteration. No `.has_event()`, no `.event_count()`, no custom assertion methods. Python's built-in operators carry the meaning.

### Why Multi-Command Chaining

Event-based `given(Order, e1, e2)` requires hand-crafting events that encode knowledge of the aggregate's internal event structure. If the aggregate changes which events a command produces, all fixtures break.

Multi-command chaining uses the real pipeline to build up state, so tests describe the user journey in terms of commands (the public API). If aggregate internals change, chained tests survive untouched.

### Location at `protean.testing`

Following the convention of `django.test`, `flask.testing`, and `unittest.mock`, a top-level testing module for test utilities. Separate from the pytest plugin in `protean.integrations.pytest`, which handles fixture lifecycle (`DomainFixture`), not domain-level test DSL.

## API Reference

### `given(aggregate_cls, *events) -> AggregateResult`

Start an event-sourcing test sentence.

### `AggregateResult`

| Property/Method       | Description                                                                              |
| --------------------- | ---------------------------------------------------------------------------------------- |
| `.after(*events)`     | Accumulate more history events. Returns self.                                            |
| `.process(command)`   | Dispatch command through `domain.process()`. Can be called multiple times. Returns self. |
| `.events`             | `EventLog` of new events raised by the last command.                                     |
| `.all_events`         | `EventLog` of all events raised across all `.process()` calls.                           |
| `.rejection`          | The exception if rejected, or `None`.                                                    |
| `.accepted`           | `True` if the last command succeeded.                                                    |
| `.rejected`           | `True` if the last command raised an exception.                                          |
| `.rejection_messages` | Flat list of error strings from the rejection, or `[]`.                                  |
| `.aggregate`          | The raw aggregate instance.                                                              |
| `.<attr>`             | Proxied to the underlying aggregate.                                                     |

### `EventLog`

| Operation               | Description                                         |
| ----------------------- | --------------------------------------------------- |
| `EventCls in log`       | Check if an event of this type exists.              |
| `log[EventCls]`         | First event of type (raises `KeyError` if missing). |
| `log[index]`            | Event by position.                                  |
| `log.get(EventCls)`     | Safe access, returns `None` if not found.           |
| `log.of_type(EventCls)` | All events of the given type.                       |
| `log.types`             | Ordered list of event classes.                      |
| `log.first`             | First event, or `None` if empty.                    |
| `log.last`              | Last event, or `None` if empty.                     |
| `len(log)`              | Number of events.                                   |
| `bool(log)`             | `True` if non-empty, `False` if empty.              |
| `for e in log`          | Iterate over events.                                |
