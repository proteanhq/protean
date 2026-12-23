# Test Event-Driven Flows End-to-End

## The Problem

Unit testing individual domain elements is straightforward. You construct an aggregate, call a method, assert the resulting state. The [Testing Domain Logic in Isolation](https://docs.proteanhq.com/dev/patterns/testing-domain-logic-in-isolation/index.md) pattern covers this well. But real event-driven systems are not made of isolated pieces. They are made of *chains*:

```
PlaceOrder (command)
  -> OrderCommandHandler (processes command)
    -> Order.place() (mutates aggregate, raises OrderPlaced)
      -> InventoryEventHandler (reserves stock, raises InventoryReserved)
        -> OrderDashboardProjector (updates read model)
```

Testing the full chain is harder. The command fires a handler, which persists an aggregate, which raises an event, which triggers another handler, which updates a projection. Each link depends on the previous one completing correctly. Without guidance, teams fall into predictable traps:

**Trap 1: Skipping E2E tests entirely.** "Our unit tests pass, so the chain works." It doesn't. A misconfigured stream category or missing handler registration only shows up when the full chain runs.

**Trap 2: Testing handlers in isolation with fabricated events.** A developer constructs an `OrderPlaced` event manually and calls the handler directly. The handler works, but in production the event has different metadata or is routed to a different stream.

**Trap 3: Fragile async test setups.** The team reaches for the Engine but wrestles with timing:

```
# fragment
# FRAGILE: How long do we sleep? Too short and the test is flaky.
# Too long and the suite is slow.
def test_order_flow(self):
    domain.process(PlaceOrder(...))
    time.sleep(2)  # Hope the engine processes everything...
    time.sleep(3)  # ...maybe add more time for slow CI...
    projection = domain.repository_for(OrderDashboard).get("ord-123")
    assert projection.status == "placed"  # Fails intermittently
```

The result: teams either avoid testing event chains entirely or build unreliable tests that erode trust in the suite.

______________________________________________________________________

## The Pattern

Test event-driven flows at three levels. Each level trades speed for realism. Most teams need all three, but the middle level covers most event chains.

### Level 1: Domain model tests

Test aggregates, value objects, and domain services directly. No handlers, no repositories, no event processing infrastructure.

```
Aggregate -> call method -> assert state + assert _events
```

This is the [Testing Domain Logic in Isolation](https://docs.proteanhq.com/dev/patterns/testing-domain-logic-in-isolation/index.md) pattern. It verifies that business logic produces the correct state and raises the correct events. It does **not** verify that events reach their handlers or that projections update.

**Use for:** Business rules, invariants, state transitions, event payloads.

### Level 2: Application tests

Set `event_processing = "sync"` in the domain configuration. With sync processing, event handlers and projectors fire **inline** during the Unit of Work commit, in the same thread, in the same process, with no async machinery.

```
domain.process(command)
  -> handler fires synchronously
    -> aggregate persisted
      -> events dispatched inline
        -> event handlers fire inline
          -> projections updated
```

After `domain.process()` returns, the full chain has already executed. You can assert on projection state immediately:

```
# fragment
domain.process(PlaceOrder(...))

# No sleep, no engine, no async -- everything already ran
view = domain.view_for(OrderDashboard)
dashboard = view.get("ord-123")
assert dashboard.status == "placed"
```

**Use for:** Verifying the full command-to-projection chain, handler wiring, event routing, projection correctness. Most tests of event chains belong at this level.

### Level 3: Integration tests

Set `event_processing = "async"` for tests that exercise the actual async processing infrastructure, and drive the flow with `process_and_wait` from `protean.testing`. It processes the command, runs the engine until no work is left, and returns the events that the command's chain raised:

```
# fragment
outcome = process_and_wait(PlaceOrder(...), domain)

assert OrderPlaced in outcome.events
dashboard = domain.view_for(OrderDashboard).get("ord-123")
assert dashboard.status == "placed"
```

When the test sends the command itself, or waits for a later step of the chain, use `drain(domain, until=...)`. It runs the engine until the condition holds or `max_cycles` passes have run. [Driving flows with `process_and_wait`](https://docs.proteanhq.com/dev/guides/testing/integration-tests/#driving-flows-with-process_and_wait) covers both helpers.

Both helpers run `Engine(domain, test_mode=True)`. Use the engine directly only when a test needs one engine pass and nothing around it. In test mode, `run()` starts every subscription, lets them process messages until none of them finds more work, and then shuts down. It also processes the messages that handlers raise along the way.

Test mode stops waiting after about a second if some subscription keeps finding work, for example while it retries a failing handler. A partitioned stream subscription cannot report that it is idle, so when one is present, test mode always waits the full second.

Test mode does not wait for a broker to redeliver a failed message. A broker subscription waits `retry_delay_seconds` before it nacks the message, and the inline broker then holds it back for its own `retry_delay`. Test mode stops before the redelivery. To test a handler that fails and then succeeds on retry, set both delays to 0:

```
[server.broker_subscription]
retry_delay_seconds = 0

[brokers.default]
provider = "inline"
retry_delay = 0
```

**Use for:** Subscription configuration, priority lane routing, error handling paths (`handle_error` overrides), broker integration, outbox processing. Reserve Level 3 for tests that **cannot** be verified with sync processing.

### When to use which level

| Concern                      | Level 1 | Level 2 | Level 3 |
| ---------------------------- | ------- | ------- | ------- |
| Business logic correctness   | Yes     | —       | —       |
| Event payloads and structure | Yes     | —       | —       |
| Command-to-handler wiring    | —       | Yes     | —       |
| Event-to-handler routing     | —       | Yes     | —       |
| Projection updates           | —       | Yes     | —       |
| Multi-step event chains      | —       | Yes     | Yes     |
| Subscription configuration   | —       | —       | Yes     |
| Priority lane routing        | —       | —       | Yes     |
| Error handling paths         | —       | —       | Yes     |
| Outbox processing            | —       | —       | Yes     |

Level 2 covers most event chains. It runs at unit-test speed because there is no event loop, no network, and no async coordination. Reserve Level 3 for the small number of tests that truly need the async Engine.

______________________________________________________________________

## Applying the Pattern

The examples below use a consistent e-commerce domain: an `Order` aggregate that raises `OrderPlaced`, an `InventoryEventHandler` that reserves stock, and an `OrderDashboard` projection that tracks order status.

### Domain setup

The domain is in `ecommerce/domain.py`. `InventoryEventHandler` belongs to `Inventory` but listens to the order stream, so it names that stream with `stream_category`. Without it, the handler would listen to the inventory stream and never receive `OrderPlaced`.

```
from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Event,
    EventHandler,
    Projection,
    Projector,
    handle,
)
from protean.fields import Auto, Float, Identifier, Integer, String
from protean.utils.globals import current_domain

domain = Domain(name="ecommerce")


class Order(Aggregate):
    order_id = Auto(identifier=True)
    customer_id = Identifier(required=True)
    product_id = Identifier(required=True)
    quantity = Integer(default=1)
    status = String(default="draft")
    total = Float(default=0.0)

    def place(self):
        self.status = "placed"
        self.raise_(
            OrderPlaced(
                order_id=self.order_id,
                customer_id=self.customer_id,
                product_id=self.product_id,
                quantity=self.quantity,
                total=self.total,
            )
        )


class OrderPlaced(Event, part_of=Order):
    order_id = Identifier(required=True)
    customer_id = Identifier(required=True)
    product_id = Identifier(required=True)
    quantity = Integer(required=True)
    total = Float(required=True)


class PlaceOrder(Command, part_of=Order):
    order_id = Identifier(required=True)
    customer_id = Identifier(required=True)
    product_id = Identifier(required=True)
    quantity = Integer(default=1)
    total = Float(required=True)


class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place_order(self, command: PlaceOrder):
        repo = current_domain.repository_for(Order)
        order = Order(
            order_id=command.order_id,
            customer_id=command.customer_id,
            product_id=command.product_id,
            quantity=command.quantity,
            total=command.total,
        )
        order.place()
        repo.add(order)


class Inventory(Aggregate):
    product_id = Identifier(identifier=True)
    available_quantity = Integer(default=0)
    reserved_quantity = Integer(default=0)

    def reserve(self, order_id, quantity):
        self.available_quantity -= quantity
        self.reserved_quantity += quantity
        self.raise_(
            InventoryReserved(
                product_id=self.product_id, order_id=order_id, quantity=quantity
            )
        )


class InventoryReserved(Event, part_of=Inventory):
    product_id = Identifier(required=True)
    order_id = Identifier(required=True)
    quantity = Integer(required=True)


class InventoryEventHandler(
    EventHandler,
    part_of=Inventory,
    stream_category="ecommerce::order",
):
    @handle(OrderPlaced)
    def on_order_placed(self, event: OrderPlaced):
        repo = current_domain.repository_for(Inventory)
        inventory = repo.get(event.product_id)
        inventory.reserve(order_id=event.order_id, quantity=event.quantity)
        repo.add(inventory)


class OrderDashboard(Projection):
    order_id = Identifier(identifier=True)
    customer_id = Identifier()
    status = String()
    total = Float()


class OrderDashboardProjector(
    Projector,
    projector_for=OrderDashboard,
    aggregates=[Order],
):
    @handle(OrderPlaced)
    def on_order_placed(self, event: OrderPlaced):
        repo = current_domain.repository_for(OrderDashboard)
        repo.add(
            OrderDashboard(
                order_id=event.order_id,
                customer_id=event.customer_id,
                status="placed",
                total=event.total,
            )
        )
```

### Test fixtures

A `tests/conftest.py` that initializes the domain with sync processing and provides a per-test context. `DomainFixture` resets the data after each test:

```
# fragment
import pytest
from ecommerce.domain import domain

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

### Test the aggregate

Test the aggregate's business logic and event raising directly:

```
# fragment
from ecommerce.domain import Order, OrderPlaced


class TestOrderPlacement:
    """Level 1: Test aggregate behavior in isolation."""

    def test_placing_order_transitions_status(self):
        order = Order(
            customer_id="cust-123",
            product_id="prod-1",
            total=99.95,
        )

        order.place()

        assert order.status == "placed"

    def test_placing_order_raises_order_placed_event(self):
        order = Order(
            customer_id="cust-123",
            product_id="prod-1",
            total=99.95,
        )

        order.place()

        assert len(order._events) == 1
        event = order._events[0]
        assert isinstance(event, OrderPlaced)
        assert event.order_id == order.order_id
        assert event.customer_id == "cust-123"
        assert event.total == 99.95
```

These tests run in microseconds. They verify that `Order.place()` produces the correct state and the correct event payload.

### Test the synchronous flow

Test the full command-to-projection chain with sync processing:

```
# fragment
from ecommerce.domain import Inventory, OrderDashboard, PlaceOrder, domain


class TestOrderFlowSync:
    """Level 2: Test the full chain with sync event processing."""

    def test_place_order_updates_projection(self):
        """Command -> handler -> aggregate -> event -> projector -> projection."""
        domain.repository_for(Inventory).add(
            Inventory(product_id="prod-1", available_quantity=100)
        )

        domain.process(
            PlaceOrder(
                order_id="ord-001",
                customer_id="cust-123",
                product_id="prod-1",
                total=99.95,
            )
        )

        # Projection is updated synchronously -- no sleep, no engine
        view = domain.view_for(OrderDashboard)
        dashboard = view.get("ord-001")

        assert dashboard.status == "placed"
        assert dashboard.customer_id == "cust-123"
        assert dashboard.total == 99.95

    def test_event_chain_fires_downstream_handlers(self):
        """Verify that OrderPlaced triggers InventoryEventHandler."""
        repo = domain.repository_for(Inventory)
        repo.add(Inventory(product_id="prod-1", available_quantity=100))

        domain.process(
            PlaceOrder(
                order_id="ord-003",
                customer_id="cust-123",
                product_id="prod-1",
                quantity=2,
                total=50.0,
            )
        )

        # In sync mode, the InventoryEventHandler fires inline
        # during the same UoW commit that persists the Order
        inventory = repo.get("prod-1")
        assert inventory.available_quantity == 98
        assert inventory.reserved_quantity == 2
```

These tests verify the **wiring**: commands reach handlers, events reach projectors, and projections reflect the correct state. They run at near unit-test speed because sync processing has no async overhead.

### Test the asynchronous flow

Test the async engine for scenarios that require the full infrastructure. The `async_events` fixture switches event processing to async for one test and back to sync afterwards:

```
# fragment
import pytest
from ecommerce.domain import (
    Inventory,
    OrderDashboard,
    OrderPlaced,
    PlaceOrder,
    domain,
)

from protean.testing import drain, process_and_wait


@pytest.fixture
def async_events():
    """Process events asynchronously for the length of one test."""
    domain.config["event_processing"] = "async"
    yield
    domain.config["event_processing"] = "sync"


@pytest.mark.usefixtures("async_events")
class TestOrderFlowAsync:
    """Level 3: Run the async engine through the testing helpers."""

    def test_process_and_wait_runs_the_whole_chain(self):
        domain.repository_for(Inventory).add(
            Inventory(product_id="prod-1", available_quantity=10)
        )

        outcome = process_and_wait(
            PlaceOrder(
                order_id="ord-async-001",
                customer_id="cust-123",
                product_id="prod-1",
                total=75.00,
            ),
            domain,
        )

        assert outcome.succeeded
        assert OrderPlaced in outcome.events

        dashboard = domain.view_for(OrderDashboard).get("ord-async-001")
        assert dashboard.status == "placed"
        assert dashboard.total == 75.00

    def test_drain_waits_for_a_condition(self):
        inventories = domain.repository_for(Inventory)
        inventories.add(Inventory(product_id="prod-1", available_quantity=10))

        domain.process(
            PlaceOrder(
                order_id="ord-async-002",
                customer_id="cust-123",
                product_id="prod-1",
                total=75.00,
            )
        )
        # Nothing has processed the event yet.
        assert inventories.get("prod-1").available_quantity == 10

        drain(domain, until=lambda: inventories.get("prod-1").available_quantity < 10)

        assert inventories.get("prod-1").available_quantity == 9
```

### Testing error handling paths

Level 3 is essential for testing `handle_error()` overrides. A handler that fails on purpose stays out of the application's domain. Its test module declares the handler and the classes it needs at module level, outside the application's folder. A fixture registers them in a small domain of its own with `register(cls)`, and initialises that domain with `init(traverse=False)`, so the domain claims no folder. The fixture closes the domain after each test:

```
# fragment
from typing import ClassVar

import pytest

from protean import Aggregate, Domain, Event, EventHandler, handle
from protean.fields import Identifier
from protean.integrations.pytest import DomainFixture
from protean.server.engine import Engine

failures = Domain(name="failures", config={"event_processing": "async"})


class Shipment(Aggregate):
    order_id = Identifier(required=True)

    def dispatch(self):
        self.raise_(ShipmentDispatched(order_id=self.order_id))


class ShipmentDispatched(Event, part_of=Shipment):
    order_id = Identifier(required=True)


class FailingShipmentHandler(EventHandler, part_of=Shipment):
    """A handler that deliberately fails, for testing error classification."""

    errors_captured: ClassVar[list[dict]] = []

    @handle(ShipmentDispatched)
    def on_dispatched(self, event: ShipmentDispatched):
        raise ConnectionError("Database temporarily unavailable")

    @classmethod
    def handle_error(cls, exc: Exception, message) -> None:
        cls.errors_captured.append(
            {
                "exception": exc,
                "message_type": message.metadata.headers.type,
            }
        )


@pytest.fixture
def failures_ctx():
    for cls in (Shipment, ShipmentDispatched, FailingShipmentHandler):
        failures.register(cls)
    try:
        # The domain claims no folder, so it leaves the application's domain alone.
        failures.init(traverse=False)
        FailingShipmentHandler.errors_captured.clear()
        with DomainFixture(failures).domain_context():
            yield
    finally:
        failures.close()


@pytest.mark.usefixtures("failures_ctx")
class TestErrorHandling:
    """Level 3: Verify error classification and handle_error behavior."""

    def test_handle_error_receives_exception(self):
        """Verify that handle_error is called when a handler raises."""
        shipment = Shipment(order_id="ord-err-001")
        shipment.dispatch()
        failures.repository_for(Shipment).add(shipment)

        engine = Engine(failures, test_mode=True)
        engine.run()

        # The handler failed, but handle_error captured the exception
        assert len(FailingShipmentHandler.errors_captured) > 0
        captured = FailingShipmentHandler.errors_captured[0]
        assert isinstance(captured["exception"], ConnectionError)
        assert "temporarily unavailable" in str(captured["exception"])
        assert captured["message_type"] == "Failures.ShipmentDispatched.v1"
```

### Testing priority lane routing

Priority lanes route events through the outbox to broker streams, so the `priority_lanes` fixture switches the server to stream subscriptions and turns lanes on. The test processes the command with `Priority.LOW` and checks that the event went to the backfill stream and not the primary one:

```
# fragment
from protean.server.engine import Engine
from protean.utils.processing import Priority


@pytest.fixture
def priority_lanes(async_events):
    """Route events through the outbox to broker streams, with priority lanes."""
    server = domain.config["server"]
    saved = dict(server)
    server["default_subscription_type"] = "stream"
    server["priority_lanes"] = {"enabled": True, "threshold": Priority.NORMAL}
    yield
    server.clear()
    server.update(saved)


@pytest.mark.usefixtures("priority_lanes")
class TestPriorityLanes:
    """Level 3: Verify priority-based event routing."""

    def test_low_priority_events_route_to_backfill_lane(self):
        """Events below the threshold are routed to the backfill stream."""
        domain.repository_for(Inventory).add(
            Inventory(product_id="prod-1", available_quantity=10)
        )

        domain.process(
            PlaceOrder(
                order_id="ord-pri-001",
                customer_id="cust-456",
                product_id="prod-1",
                total=50.0,
            ),
            priority=Priority.LOW,
        )

        # In test mode, backfill events are still processed (the primary
        # stream is empty, so the backfill stream is polled).
        engine = Engine(domain, test_mode=True)
        engine.run()

        broker = domain.brokers["default"]
        backfill = broker.read("ecommerce::order:backfill", "check", 10)
        primary = broker.read("ecommerce::order", "check", 10)
        assert [message["data"]["order_id"] for _, message in backfill] == [
            "ord-pri-001"
        ]
        assert primary == []

        dashboard = domain.view_for(OrderDashboard).get("ord-pri-001")
        assert dashboard.status == "placed"
```

______________________________________________________________________

## Anti-Patterns

### Using `time.sleep()` for synchronization

```
# fragment
# WRONG: Arbitrary sleep durations are fragile.
def test_order_flow(self):
    domain.process(PlaceOrder(...))
    time.sleep(5)  # "Works on my machine" -- fails in CI
    dashboard = domain.repository_for(OrderDashboard).get("ord-123")
    assert dashboard.status == "placed"
```

**Why it's wrong:** The sleep duration is a guess. Too short and tests are flaky. Too long and the suite is slow.

**Fix:** Use Level 2 (sync processing), or `process_and_wait` and `drain` in Level 3.

### Testing handlers without the full chain

```
# fragment
# WRONG: Testing a handler with a manually constructed event.
def test_inventory_handler(self):
    event = OrderPlaced(
        order_id="ord-123",
        customer_id="cust-456",
        total=100.0,
    )
    handler = InventoryEventHandler()
    handler.on_order_placed(event)

    # Passes, but in production the event might have different
    # metadata, come from a different stream, or not arrive at all.
```

**Why it's wrong:** The test misses the wiring. A misconfigured `part_of` or stream category means the handler is never invoked in production, but this test would still pass.

**Fix:** Use Level 2 application tests to verify the full chain.

### Skipping Levels 2 and 3 entirely

```
# fragment
# WRONG: "Our unit tests cover everything."
# No Level 2 or Level 3 tests exist. The team discovers in production
# that the OrderDashboardProjector was never registered, or that
# events are routed to the wrong stream category.
```

**Why it's wrong:** Unit tests cannot verify that components are wired together correctly. Registration, stream routing, and projection mapping only surface when the full chain runs.

**Fix:** Add Level 2 application tests for every command-to-projection path.

### Mixing async and sync in the same test

```
# fragment
# WRONG: Sending a command synchronously but expecting async event processing.
def test_confused_flow(self):
    domain.config["event_processing"] = "async"
    domain.process(PlaceOrder(...))

    # Events were dispatched to the event store, but no engine is running.
    # This assertion will fail because no one is processing events.
    dashboard = domain.view_for(OrderDashboard).get("ord-123")
    assert dashboard is not None  # Fails!
```

**Why it's wrong:** With async event processing, events are written to the event store but not processed until an engine reads them. Without starting the engine, the events sit unprocessed.

**Fix:** Either use sync processing (Level 2) or start the engine in test mode (Level 3) after dispatching the command.

______________________________________________________________________

## Summary

| Aspect                | Level 1: Domain model           | Level 2: Application         | Level 3: Integration                                                      |
| --------------------- | ------------------------------- | ---------------------------- | ------------------------------------------------------------------------- |
| **What it tests**     | Business logic, events          | Full chain wiring            | Async infrastructure                                                      |
| **Processing mode**   | None (direct calls)             | `event_processing = "sync"`  | `event_processing = "async"`                                              |
| **Speed**             | Microseconds                    | Milliseconds                 | Seconds                                                                   |
| **Infrastructure**    | None                            | None                         | Event store, broker                                                       |
| **Deterministic**     | Yes                             | Yes                          | Yes (runs until every subscription is idle, for about one second at most) |
| **Catches**           | Logic bugs, wrong events        | Wiring, routing, projections | Subscription config, priority lanes, error paths                          |
| **Test count**        | Many (majority)                 | Some (key flows)             | Few (infra-specific)                                                      |
| **Typical assertion** | `order.status`, `order._events` | `domain.view_for(P).get(id)` | `domain.view_for(P).get(id)` after `process_and_wait()`                   |

Most event-driven flow testing belongs at Level 2. Set `event_processing = "sync"`, call `domain.process()`, and assert on projection state immediately. The sync pipeline exercises the same handlers and projectors as production, without async complexity. Reserve Level 3 for subscription configuration, priority lanes, and error handling paths.

______________________________________________________________________

Related reading

**Patterns:**

- [Testing Domain Logic in Isolation](https://docs.proteanhq.com/dev/patterns/testing-domain-logic-in-isolation/index.md): Level 1: unit testing domain elements.
- [Idempotent Event Handlers](https://docs.proteanhq.com/dev/patterns/idempotent-event-handlers/index.md): Handlers safe for replay and re-testing.
- [Dual-Mode Testing](https://docs.proteanhq.com/dev/patterns/dual-mode-testing/index.md): Run tests against in-memory and real adapters.

**Guides:**

- [Application Tests](https://docs.proteanhq.com/dev/guides/testing/application-tests/index.md): Testing command handlers and services.
- [Integration Tests](https://docs.proteanhq.com/dev/guides/testing/integration-tests/index.md): Full integration testing.
- [Event Sourcing Tests](https://docs.proteanhq.com/dev/guides/testing/event-sourcing-tests/index.md): Fluent test DSL for ES aggregates.
