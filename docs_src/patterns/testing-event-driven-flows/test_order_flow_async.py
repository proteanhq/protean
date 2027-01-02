# --8<-- [start:level3]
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


# --8<-- [end:level3]


# --8<-- [start:priority]
from protean.server.engine import Engine
from protean.utils.processing import Priority


@pytest.fixture
def priority_lanes(async_events):
    """Route events through the outbox to broker streams, with priority lanes."""
    server = domain.config["server"]
    saved = dict(server)
    saved_outbox = dict(domain.config["outbox"])
    server["default_subscription_type"] = "stream"
    domain.config["outbox"]["enabled"] = True
    server["priority_lanes"] = {"enabled": True, "threshold": Priority.NORMAL}
    yield
    server.clear()
    server.update(saved)
    domain.config["outbox"].clear()
    domain.config["outbox"].update(saved_outbox)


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


# --8<-- [end:priority]
