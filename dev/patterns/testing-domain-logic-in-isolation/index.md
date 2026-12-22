# Testing Domain Logic in Isolation

## The Problem

A developer writes tests for an order placement feature:

```
# fragment
from isolation_shop.domain import domain


class TestPlaceOrder:

    def test_place_order(self):
        command = PlaceOrder(
            order_id="ord-123",
            customer_id="cust-456",
            items=[{"product_id": "p-1", "quantity": 2, "unit_price": 10.0}],
            total=20.0,
        )
        domain.process(command)

        repo = domain.repository_for(Order)
        order = repo.get("ord-123")
        assert order.status == "placed"
        assert order.total == 20.0
```

This test works, but it tests the entire pipeline: command deserialization, handler dispatch, repository operations, and aggregate behavior, all in one test. When it fails, which part broke? The test doesn't tell you. It needs the application's domain initialized with every element of the flow, a domain context for each test and a repository. It's slow relative to a unit test and tests more than it intends to.

The deeper problem: when tests can only exercise business logic through the handler pipeline, developers write fewer tests. Each such test builds a command, processes it and reads the aggregate back from a repository. That overhead discourages testing edge cases, boundary conditions, and specific business rules. The domain model (the most important part of the system) ends up being the least tested.

______________________________________________________________________

## The Pattern

Test domain logic **directly on domain objects** (aggregates, value objects, entities, and domain services) without handlers, repositories, commands, or infrastructure. These are **unit tests** that exercise business rules in isolation.

```
Integration test (whole pipeline):
  Command → Handler → Repository → Aggregate → Event → Database
  (tests the plumbing)

Unit test (domain in isolation):
  Aggregate → call method → assert state
  (tests the business logic)
```

Both types of tests are valuable. But domain unit tests should be the **majority** of your test suite because they test the most important code (business rules) with the least overhead (no infrastructure).

### Test Setup

The examples below assume a `tests/conftest.py` that uses Protean's `DomainFixture` to initialize the domain and provide a per-test context. The domain and its elements are defined in an `isolation_shop` package. The tests import them from `isolation_shop.domain`:

```
# fragment
import pytest
from isolation_shop.domain import domain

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

With this setup, every test runs within an active domain context and all data is reset between tests automatically.

______________________________________________________________________

## Testing Aggregates

### Basic State Changes

Test aggregate methods by constructing an aggregate, calling a method, and asserting the resulting state:

```
# fragment
import pytest
from isolation_shop.domain import (
    Account,
    Order,
    OrderCancelled,
    OrderItem,
    OrderPlaced,
    ShipmentInterceptRequested,
)

from protean.exceptions import ValidationError


class TestOrderPlacement:
    def test_placing_a_draft_order(self):
        order = Order(
            customer_id="cust-123",
            status="draft",
            total=50.0,
        )
        order.add_items(
            OrderItem(
                product_id="prod-1",
                quantity=2,
                unit_price=25.0,
            )
        )

        order.place()

        assert order.status == "placed"
        assert order.placed_at is not None

    def test_placing_an_already_placed_order_fails(self):
        order = Order(
            customer_id="cust-123",
            status="placed",
            total=50.0,
            items=[OrderItem(product_id="prod-1", quantity=2, unit_price=25.0)],
        )

        with pytest.raises(ValidationError) as exc:
            order.place()

        assert "Only draft orders can be placed" in str(exc.value)
        assert order.status == "placed"  # State unchanged
```

No repository, no handler, no command. Just the aggregate and its behavior.

### Preconditions and Business Rules

Each business rule gets its own test:

```
# fragment
class TestAccountWithdrawal:
    def test_successful_withdrawal(self):
        account = Account(balance=1000.0, overdraft_limit=50.0)

        account.withdraw(200.0)

        assert account.balance == 800.0

    def test_withdrawal_respects_overdraft_limit(self):
        account = Account(balance=100.0, overdraft_limit=50.0)

        # Can withdraw up to balance + overdraft
        account.withdraw(150.0)
        assert account.balance == -50.0

    def test_withdrawal_exceeding_overdraft_fails(self):
        account = Account(balance=100.0, overdraft_limit=50.0)

        with pytest.raises(ValidationError) as exc:
            account.withdraw(200.0)

        assert "Insufficient funds" in str(exc.value)
        assert account.balance == 100.0  # State unchanged

    def test_negative_withdrawal_fails(self):
        account = Account(balance=1000.0)

        with pytest.raises(ValidationError) as exc:
            account.withdraw(-50.0)

        assert "must be positive" in str(exc.value)

    def test_withdrawal_from_frozen_account_fails(self):
        account = Account(balance=1000.0, status="frozen")

        with pytest.raises(ValidationError) as exc:
            account.withdraw(100.0)

        assert "non-active account" in str(exc.value)
```

Five tests, each targeting a specific business rule. Each runs in milliseconds. Together, they comprehensively test the withdrawal behavior.

### Domain Events

Verify that aggregate methods raise the correct events:

```
# fragment
class TestOrderEvents:
    def test_placing_order_raises_order_placed(self):
        order = Order(
            customer_id="cust-123",
            total=100.0,
        )
        order.add_items(
            OrderItem(
                product_id="prod-1",
                quantity=1,
                unit_price=100.0,
            )
        )

        order.place()

        assert len(order._events) == 1
        event = order._events[0]
        assert isinstance(event, OrderPlaced)
        assert event.order_id == order.order_id
        assert event.customer_id == "cust-123"
        assert event.total == 100.0

    def test_cancelling_shipped_order_raises_shipment_intercept(self):
        order = Order(
            customer_id="cust-123",
            status="shipped",
            tracking_number="TRK-789",
        )

        order.cancel("Customer changed mind")

        events = order._events
        assert len(events) == 2
        assert isinstance(events[0], OrderCancelled)
        assert isinstance(events[1], ShipmentInterceptRequested)
        assert events[1].tracking_number == "TRK-789"

    def test_no_event_raised_when_operation_fails(self):
        order = Order(customer_id="cust-123", status="draft")

        with pytest.raises(ValidationError):
            order.ship("TRK-123")

        assert len(order._events) == 0  # No events on failure
```

The `_events` list on the aggregate collects events raised via `raise_()`. This allows direct inspection without infrastructure.

______________________________________________________________________

## Testing Value Objects

### Construction and Validation

```
# fragment
from datetime import date

import pytest
from isolation_shop.domain import DateRange, Email, Money

from protean.exceptions import IncorrectUsageError, ValidationError


class TestMoney:
    def test_valid_money(self):
        money = Money(amount=100.0, currency="USD")

        assert money.amount == 100.0
        assert money.currency == "USD"

    def test_negative_amount_rejected(self):
        with pytest.raises(ValidationError) as exc:
            Money(amount=-10.0, currency="USD")

        assert "cannot be negative" in str(exc.value)

    def test_invalid_currency_rejected(self):
        with pytest.raises(ValidationError) as exc:
            Money(amount=10.0, currency="XYZ")

        assert "Invalid currency" in str(exc.value)

    def test_zero_amount_allowed(self):
        money = Money(amount=0.0, currency="USD")
        assert money.amount == 0.0
```

### Equality

```
# fragment
class TestMoneyEquality:
    def test_same_values_are_equal(self):
        money1 = Money(amount=100.0, currency="USD")
        money2 = Money(amount=100.0, currency="USD")
        assert money1 == money2

    def test_different_amounts_are_not_equal(self):
        money1 = Money(amount=100.0, currency="USD")
        money2 = Money(amount=200.0, currency="USD")
        assert money1 != money2

    def test_different_currencies_are_not_equal(self):
        money1 = Money(amount=100.0, currency="USD")
        money2 = Money(amount=100.0, currency="EUR")
        assert money1 != money2
```

### Operations

```
# fragment
class TestMoneyOperations:
    def test_adding_same_currency(self):
        result = Money(amount=30.0, currency="USD").add(
            Money(amount=20.0, currency="USD")
        )
        assert result == Money(amount=50.0, currency="USD")

    def test_adding_different_currencies_fails(self):
        with pytest.raises(ValidationError) as exc:
            Money(amount=30.0, currency="USD").add(Money(amount=20.0, currency="EUR"))
        assert "Cannot add different currencies" in str(exc.value)


class TestDateRange:
    def test_contains_date(self):
        range_ = DateRange(
            start_date=date(2024, 1, 1),
            end_date=date(2024, 12, 31),
        )
        assert range_.contains(date(2024, 6, 15)) is True
        assert range_.contains(date(2025, 1, 1)) is False

    def test_overlapping_ranges(self):
        range1 = DateRange(start_date=date(2024, 1, 1), end_date=date(2024, 6, 30))
        range2 = DateRange(start_date=date(2024, 4, 1), end_date=date(2024, 12, 31))
        assert range1.overlaps(range2) is True

    def test_non_overlapping_ranges(self):
        range1 = DateRange(start_date=date(2024, 1, 1), end_date=date(2024, 3, 31))
        range2 = DateRange(start_date=date(2024, 7, 1), end_date=date(2024, 12, 31))
        assert range1.overlaps(range2) is False
```

### Immutability

```
# fragment
class TestValueObjectImmutability:
    def test_value_object_is_immutable(self):
        email = Email(address="user@example.com")

        with pytest.raises(IncorrectUsageError):
            email.address = "other@example.com"
```

______________________________________________________________________

## Testing Invariants

### Post-Invariants

Protean runs post-invariants when an aggregate is created and after every change to it. When a change breaks one, Protean undoes the change:

```
# fragment
import pytest
from isolation_shop.domain import Account, Order

from protean.exceptions import ValidationError


class TestOrderInvariants:
    def test_order_must_have_items_when_placed(self):
        order = Order(customer_id="cust-123", total=50.0)
        # No items added -- invariant should fire

        with pytest.raises(ValidationError) as exc:
            # Trigger invariant check by modifying the aggregate
            order.status = "placed"

        assert "must have at least one item" in str(exc.value)
        assert order.status == "draft"  # The assignment is undone

    def test_discount_cannot_exceed_total(self):
        with pytest.raises(ValidationError) as exc:
            Order(
                customer_id="cust-123",
                total=50.0,
                discount=75.0,
            )
        assert "Discount cannot exceed" in str(exc.value)


class TestAccountInvariants:
    def test_balance_must_be_above_overdraft_limit(self):
        account = Account(balance=100.0, overdraft_limit=50.0)

        # This should fail the invariant
        with pytest.raises(ValidationError) as exc:
            account.balance = -100.0  # Below -50 overdraft limit

        assert "below overdraft limit" in str(exc.value)
        assert account.balance == 100.0
```

### Pre-Invariants

Protean runs pre-invariants before every change, against the state the aggregate is in at that moment. Here a closed account rejects any change:

```
# fragment
class TestAccountPreInvariants:
    def test_closed_account_cannot_change(self):
        account = Account(balance=100.0, status="closed")

        with pytest.raises(ValidationError) as exc:
            account.balance = 50.0

        assert "Closed accounts cannot be changed" in str(exc.value)
        assert account.balance == 100.0
```

______________________________________________________________________

## Testing Domain Services

Domain services coordinate logic across aggregates. Test them by building the service with aggregate instances directly:

```
# fragment
import pytest
from isolation_shop.domain import Account, CreditPolicy, TransferService

from protean.exceptions import ValidationError


class TestTransferService:
    def test_valid_transfer(self):
        source = Account(balance=1000.0, risk_score=2)
        policy = CreditPolicy(max_transfer_amount=5000.0, max_risk_score=5)

        TransferService(source, policy).validate_and_debit(
            amount=500.0,
            transfer_id="txn-1",
            target_account_id="acc-2",
        )

        assert source.balance == 500.0

    def test_transfer_exceeding_policy_limit(self):
        source = Account(balance=10000.0, risk_score=2)
        policy = CreditPolicy(max_transfer_amount=5000.0, max_risk_score=5)

        with pytest.raises(ValidationError) as exc:
            TransferService(source, policy).validate_and_debit(
                amount=7000.0,
                transfer_id="txn-1",
                target_account_id="acc-2",
            )

        assert "Exceeds policy limit" in str(exc.value)
        assert source.balance == 10000.0  # Not debited

    def test_transfer_with_high_risk_score(self):
        source = Account(balance=1000.0, risk_score=8)
        policy = CreditPolicy(max_transfer_amount=5000.0, max_risk_score=5)

        with pytest.raises(ValidationError) as exc:
            TransferService(source, policy).validate_and_debit(
                amount=100.0,
                transfer_id="txn-1",
                target_account_id="acc-2",
            )

        assert "risk score exceeds" in str(exc.value)
```

No repositories, no handlers. Each test constructs the aggregates, passes them to the service, and asserts the results.

______________________________________________________________________

## Testing Entities Within Aggregates

```
# fragment
from isolation_shop.domain import Order


class TestOrderItems:
    def test_adding_items(self):
        order = Order(customer_id="cust-123")

        order.add_item(
            product_id="prod-1",
            product_name="Widget",
            quantity=2,
            unit_price=15.0,
        )

        assert len(order.items) == 1
        assert order.items[0].product_id == "prod-1"
        assert order.items[0].quantity == 2

    def test_removing_items(self):
        order = Order(customer_id="cust-123")
        order.add_item(
            product_id="prod-1",
            product_name="Widget",
            quantity=2,
            unit_price=15.0,
        )

        order.remove_item("prod-1")

        assert len(order.items) == 0

    def test_updating_item_quantity(self):
        order = Order(customer_id="cust-123")
        order.add_item(
            product_id="prod-1",
            product_name="Widget",
            quantity=2,
            unit_price=15.0,
        )

        order.update_item_quantity("prod-1", 5)

        assert order.items[0].quantity == 5
```

Entities are tested through their parent aggregate, which is how they're accessed in production.

______________________________________________________________________

## When Integration Tests Are Needed

Domain unit tests don't replace integration tests. They complement them. Integration tests verify that the pipeline works end-to-end. They use the domain that `conftest.py` already initialized, with its repositories and handlers, so they need no setup of their own:

### Repository Integration

```
# fragment
from isolation_shop.domain import (
    Inventory,
    InventoryEventHandler,
    Order,
    OrderItem,
    OrderPlaced,
    PlaceOrder,
    domain,
)


class TestOrderPersistence:
    def test_order_round_trips_through_repository(self):
        repo = domain.repository_for(Order)

        order = Order(
            customer_id="cust-123",
            total=100.0,
            status="placed",
            items=[OrderItem(product_id="prod-1", quantity=1, unit_price=100.0)],
        )
        repo.add(order)

        retrieved = repo.get(order.order_id)
        assert retrieved.customer_id == "cust-123"
        assert retrieved.total == 100.0
        assert retrieved.status == "placed"
```

### Handler Pipeline

```
# fragment
class TestOrderCommandHandlerIntegration:
    def test_place_order_through_handler(self):
        # The _ctx fixture resets the data, so each test starts empty
        assert domain.repository_for(Order).query.all().items == []

        # In sync mode, OrderPlaced reaches InventoryEventHandler too,
        # so the product must be in stock
        inventory_repo = domain.repository_for(Inventory)
        inventory_repo.add(Inventory(product_id="p-1", available_quantity=10))

        domain.process(
            PlaceOrder(
                order_id="ord-123",
                customer_id="cust-456",
                items=[{"product_id": "p-1", "quantity": 1, "unit_price": 50.0}],
                total=50.0,
            )
        )

        order = domain.repository_for(Order).get("ord-123")
        assert order.status == "placed"
        assert inventory_repo.get("p-1").available_quantity == 9
```

### Event Handler Integration

```
# fragment
class TestInventoryReservationIntegration:
    def test_order_placed_triggers_reservation(self):
        inventory_repo = domain.repository_for(Inventory)
        assert inventory_repo.query.all().items == []

        # Set up inventory
        inventory = Inventory(product_id="prod-1", available_quantity=100)
        inventory_repo.add(inventory)

        # Simulate the event
        event = OrderPlaced(
            order_id="ord-123",
            customer_id="cust-456",
            items=[{"product_id": "prod-1", "quantity": 5}],
            total=50.0,
        )

        handler = InventoryEventHandler()
        handler.on_order_placed(event)

        updated = inventory_repo.get("prod-1")
        assert updated.available_quantity == 95
```

______________________________________________________________________

## The Testing Pyramid

```
                    /\
                   /  \
                  / E2E \        Few: Full system with real databases
                 /--------\
                /Integration\    Some: Handler + repo + domain
               /--------------\
              /  Domain Unit    \ Many: Aggregates, VOs, services
             /____________________\
```

- **Domain unit tests (base):** Fast, focused, comprehensive. Test every business rule, every edge case, every state transition. These are your primary tests.
- **Integration tests (middle):** Verify that the pipeline works. Test that commands flow through handlers, aggregates are persisted correctly, and events are delivered to handlers.
- **End-to-end tests (top):** Verify the full system with real databases and brokers. Test critical paths only. These are slow and brittle.

The domain unit tests should be the **majority** of your test suite because they test the most important code with the least overhead.

______________________________________________________________________

## Summary

| Test Type      | What It Tests                             | Setup Needed          | Speed     | Coverage Goal   |
| -------------- | ----------------------------------------- | --------------------- | --------- | --------------- |
| Domain unit    | Business rules, invariants, state changes | Just the aggregate    | Very fast | Comprehensive   |
| Value object   | Concept rules, equality, operations       | Just the VO           | Very fast | All validations |
| Domain service | Cross-aggregate coordination              | Aggregates (no repos) | Very fast | All paths       |
| Integration    | Handler + repo pipeline                   | Initialized domain    | Medium    | Critical paths  |
| End-to-end     | Full system behavior                      | Real infrastructure   | Slow      | Happy paths     |

Domain logic is the most important code in your system. Test it directly, without infrastructure, in isolation. Construct aggregates, call their methods, and assert the results. Save integration tests for verifying the plumbing.

Run all test layers in both modes

Domain unit tests already use in-memory adapters. Integration tests can use them too, with Protean's [Dual-Mode Testing](https://docs.proteanhq.com/dev/patterns/dual-mode-testing/index.md). A single `pytest --protean-env memory` flag switches every adapter to its in-memory equivalent. Run fast during development, then validate against real infrastructure in CI.

______________________________________________________________________

Related reading

**Concepts:**

- [Aggregates](https://docs.proteanhq.com/dev/concepts/building-blocks/aggregates/index.md): Aggregate structure and invariants.
- [Value Objects](https://docs.proteanhq.com/dev/concepts/building-blocks/value-objects/index.md): Testing immutable domain concepts.

**Guides:**

- [Domain Model Tests](https://docs.proteanhq.com/dev/guides/testing/domain-model-tests/index.md): Unit testing aggregates, entities, and value objects.
- [Fixtures and Patterns](https://docs.proteanhq.com/dev/guides/testing/fixtures-and-patterns/index.md): Reusable pytest fixtures and test recipes.
