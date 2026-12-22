# Domain Model Tests

DDD CQRS ES

Domain model tests are **unit tests** that validate your aggregates, entities, value objects, invariants, and domain services. They are the foundation of your test suite: fast, isolated, and focused on business rules.

These tests require no infrastructure and run entirely in-memory, making them the fastest tests in your suite. Every business rule you encode in your domain model should have a corresponding test.

Don't Test What Protean Guarantees

Protean already guarantees that fields work correctly, `required=True` raises validation errors, `max_length` is enforced, `default` values are applied, value objects are immutable and compared by value, and events are dispatched in order. You do not need to write tests for these behaviors. Focus your tests on logic **you** wrote: custom methods, state transitions, invariants, and domain rules.

## Test Setup

Domain model tests use Protean's `DomainFixture` to initialize the domain with in-memory adapters (the default) and manage per-test cleanup. Set processing to `"sync"` so that events and commands are handled immediately within tests. In your project these fixtures go in `tests/conftest.py`, and they import `domain` from your application's package (`bookstore` here):

```
# fragment
import pytest
from bookstore import domain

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

The tests on this page exercise this domain:

The domain under test

```
# fragment
from protean import (
    Aggregate,
    Domain,
    DomainService,
    Entity,
    Event,
    ValueObject,
    atomic_change,
    invariant,
)
from protean.exceptions import ValidationError
from protean.fields import Float, HasMany, Identifier, Integer, String, Text

domain = Domain(name="Bookstore")


class BookPublished(Event, part_of="Book"):
    book_id: Identifier(required=True)


class Book(Aggregate):
    title: String(max_length=200, required=True)
    author: String(max_length=100, required=True)
    body: Text()
    status: String(max_length=20, default="DRAFT")

    def publish(self):
        self.status = "PUBLISHED"
        self.raise_(BookPublished(book_id=self.id))


class Money(ValueObject):
    amount: Float(required=True)
    currency: String(max_length=3, default="USD")

    def add(self, other):
        if other.currency != self.currency:
            raise ValidationError({"currency": ["Cannot add different currencies"]})
        return Money(
            amount=round(self.amount + other.amount, 2), currency=self.currency
        )


class OrderItem(Entity, part_of="Order"):
    product_id: String(max_length=50, required=True)
    quantity: Integer(min_value=1, required=True)
    price: Float(default=0.0)
    subtotal: Float(default=0.0)


class Order(Aggregate):
    customer_name: String(max_length=100, required=True)
    total_amount: Float(default=0.0)
    status: String(max_length=20, default="PENDING")
    items = HasMany(OrderItem)

    @invariant.post
    def total_should_be_sum_of_item_prices(self):
        if self.total_amount != sum(i.subtotal for i in self.items):
            raise ValidationError({"_entity": ["Total should be sum of item prices"]})

    @invariant.pre
    def shipped_orders_cannot_change(self):
        if self.status == "SHIPPED":
            raise ValidationError({"_entity": ["A shipped order cannot be changed"]})

    def add_item(self, product_id, quantity, price):
        with atomic_change(self):
            self.add_items(
                OrderItem(
                    product_id=product_id,
                    quantity=quantity,
                    price=price,
                    subtotal=quantity * price,
                )
            )
            self.total_amount = sum(i.subtotal for i in self.items)

    def cancel_item(self, product_id):
        item = next(i for i in self.items if i.product_id == product_id)
        with atomic_change(self):
            self.remove_items(item)
            self.total_amount = sum(i.subtotal for i in self.items)


class Inventory(Aggregate):
    product_id: String(max_length=50, required=True)
    title: String(max_length=200, required=True)
    quantity: Integer(default=0)


class OrderFulfillmentService(DomainService, part_of=[Order, Inventory]):
    def __init__(self, order, inventories):
        super().__init__(order, *inventories)
        self.order = order
        self.inventories = {inv.product_id: inv for inv in inventories}

    @invariant.pre
    def every_item_should_be_in_stock(self):
        for item in self.order.items:
            stock = self.inventories.get(item.product_id)
            if stock is None or stock.quantity < item.quantity:
                raise ValidationError(
                    {"_service": [f"Insufficient stock for {item.product_id}"]}
                )

    def confirm_order(self):
        self.order.status = "CONFIRMED"
```

`DomainFixture.setup()` calls `domain.init()` to register and wire each element class in the domain's folder, and creates database schema if needed. `domain_context()` activates the domain for each test and resets all data (providers, brokers, event store) on exit.

Note

You do not need Docker, databases, or message brokers for domain model tests. Protean's in-memory adapters are used by default.

## Testing Aggregates

Aggregates are the core of your domain model. Test that your custom methods correctly transition state and raise events.

### State Transitions

Test that aggregate methods correctly mutate state. These are methods **you** wrote, your business logic:

```
# fragment
def test_publish_changes_status():
    book = Book(
        title="Dune",
        author="Frank Herbert",
        body="A lengthy description...",
    )
    book.publish()

    assert book.status == "PUBLISHED"
```

### Event Raising

Verify that your aggregate methods raise the expected domain events:

```
# fragment
def test_publish_raises_event():
    book = Book(
        title="Dune",
        author="Frank Herbert",
        body="A lengthy description...",
    )
    book.publish()

    assert len(book._events) == 1
    assert isinstance(book._events[0], BookPublished)
    assert book._events[0].book_id == book.id
```

## Testing Entities

Each entity is part of an aggregate and has its own identity. Test the business logic in entity methods, especially when they change the parent aggregate's state:

```
# fragment
def test_cancel_item_recalculates_order_total():
    order = Order(
        customer_name="Alice",
        total_amount=30.0,
        items=[
            OrderItem(product_id="prod-1", quantity=2, price=10.0, subtotal=20.0),
            OrderItem(product_id="prod-2", quantity=1, price=10.0, subtotal=10.0),
        ],
    )
    order.cancel_item("prod-2")

    assert len(order.items) == 1
    assert order.total_amount == 20.0
```

## Testing Value Objects

Protean guarantees that value objects are immutable and compared by value. You do not need to test these properties. Instead, test any **custom logic** you define on your value objects:

```
# fragment
def test_money_addition():
    m1 = Money(amount=12.99, currency="USD")
    m2 = Money(amount=7.01, currency="USD")

    total = m1.add(m2)

    assert total.amount == 20.00
    assert total.currency == "USD"


def test_money_rejects_different_currencies():
    usd = Money(amount=10.0, currency="USD")
    eur = Money(amount=10.0, currency="EUR")

    with pytest.raises(ValidationError) as exc:
        usd.add(eur)
    assert "Cannot add different currencies" in str(exc.value.messages)
```

## Testing Invariants

Invariants are **your** business rules. They represent domain constraints that you define. Protean guarantees that invariants are *enforced* (triggered on initialization and mutation). You should still test that **your invariant logic is correct** and catches the violations you intend.

### Testing That Invalid State Is Rejected

```
# fragment
def test_order_total_must_match_items():
    with pytest.raises(ValidationError) as exc:
        Order(
            customer_name="Alice",
            total_amount=100.0,  # Does not match items
            items=[
                OrderItem(product_id="1", quantity=2, price=10.0, subtotal=20.0),
            ],
        )
    assert "Total should be sum of item prices" in str(exc.value.messages)
```

### Testing That Valid State Is Accepted

Don't just test the negative case, verify that correctly constructed aggregates pass your invariant:

```
# fragment
def test_order_with_matching_total_is_valid():
    order = Order(
        customer_name="Alice",
        total_amount=20.0,
        items=[
            OrderItem(product_id="1", quantity=2, price=10.0, subtotal=20.0),
        ],
    )
    assert order is not None
    assert order.total_amount == 20.0
```

### Pre-Invariants

Pre-invariants validate state *before* a mutation occurs. They are useful for guard conditions. Test that your guard logic correctly rejects invalid operations:

```
# fragment
def test_cannot_modify_shipped_order():
    order = Order(customer_name="Alice", status="SHIPPED")

    with pytest.raises(ValidationError) as exc:
        order.add_item("prod-3", 1, 9.99)
    assert "shipped" in str(exc.value.messages)
```

## Testing Domain Services

Domain services hold business rules that span multiple aggregates. Test them by passing in the aggregates and checking the outcome.

```
# fragment
def test_order_fulfillment():
    order = Order(
        customer_name="Alice",
        total_amount=20.0,
        items=[OrderItem(product_id="dune", quantity=2, price=10.0, subtotal=20.0)],
    )
    inventory = Inventory(product_id="dune", title="Dune", quantity=10)

    service = OrderFulfillmentService(order, [inventory])
    service.confirm_order()

    assert order.status == "CONFIRMED"
    assert inventory.quantity == 10  # the service checks stock; it does not reserve
```

The service confirms the order and leaves the inventory as it was. The example does not reserve stock. If your domain reserves it in a later step, test that step on its own.

### Domain Service Invariants

Domain services can also have pre-invariants. Test that they reject invalid input:

```
# fragment
def test_fulfillment_rejects_out_of_stock():
    order = Order(
        customer_name="Alice",
        total_amount=200.0,
        items=[OrderItem(product_id="dune", quantity=20, price=10.0, subtotal=200.0)],
    )
    inventory = Inventory(product_id="dune", title="Dune", quantity=5)

    service = OrderFulfillmentService(order, [inventory])
    with pytest.raises(ValidationError) as exc:
        service.confirm_order()
    assert "Insufficient stock" in str(exc.value.messages)
    assert order.status == "PENDING"
```

## Organizing Domain Model Tests

A recommended directory structure:

```
tests/
├── conftest.py              # Domain fixture
├── test_book.py             # Aggregate tests
├── test_order.py            # Aggregate + entity tests
├── test_money.py            # Value object tests
├── test_fulfillment.py      # Domain service tests
└── ...
```

Group tests by the aggregate or concept they exercise. Each test file imports the elements it needs from your application code.
