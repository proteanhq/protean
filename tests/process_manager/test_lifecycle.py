from uuid import uuid4

import pytest

from .elements import (
    Order,
    OrderFulfillmentPM,
    OrderPlaced,
    Payment,
    PaymentConfirmed,
    PaymentFailed,
    ShipmentDelivered,
    Shipping,
)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Order)
    test_domain.register(OrderPlaced, part_of=Order)
    test_domain.register(Payment)
    test_domain.register(PaymentConfirmed, part_of=Payment)
    test_domain.register(PaymentFailed, part_of=Payment)
    test_domain.register(Shipping)
    test_domain.register(ShipmentDelivered, part_of=Shipping)
    test_domain.register(
        OrderFulfillmentPM,
        stream_categories=["test::order", "test::payment", "test::shipping"],
    )
    test_domain.init(traverse=False)


class TestMarkAsComplete:
    def test_mark_as_complete_via_method(self, test_domain):
        """The ShipmentDelivered handler calls ``self.mark_as_complete()``."""
        order_id = str(uuid4())

        OrderFulfillmentPM._handle(
            OrderPlaced(order_id=order_id, customer_id="CUST-1", total=100.0)
        )
        OrderFulfillmentPM._handle(
            PaymentConfirmed(payment_id=str(uuid4()), order_id=order_id, amount=100.0)
        )
        OrderFulfillmentPM._handle(ShipmentDelivered(order_id=order_id))

        stream_name = f"{OrderFulfillmentPM.meta_.stream_category}-{order_id}"
        messages = test_domain.event_store.read(stream_name)

        final_transition = messages[-1].to_domain_object()
        assert final_transition.is_complete is True
        assert final_transition.state["status"] == "completed"


class TestEndParameter:
    def test_end_parameter_auto_completes_pm(self, test_domain):
        """The PaymentFailed handler carries ``end=True``."""
        order_id = str(uuid4())

        OrderFulfillmentPM._handle(
            OrderPlaced(order_id=order_id, customer_id="CUST-1", total=100.0)
        )
        OrderFulfillmentPM._handle(
            PaymentFailed(
                payment_id=str(uuid4()), order_id=order_id, reason="Insufficient funds"
            )
        )

        stream_name = f"{OrderFulfillmentPM.meta_.stream_category}-{order_id}"
        messages = test_domain.event_store.read(stream_name)

        assert len(messages) == 2
        final_transition = messages[-1].to_domain_object()
        assert final_transition.is_complete is True
        assert final_transition.state["status"] == "cancelled"


class TestCompletedPMSkipsEvents:
    def test_completed_pm_skips_subsequent_events(self, test_domain):
        order_id = str(uuid4())

        OrderFulfillmentPM._handle(
            OrderPlaced(order_id=order_id, customer_id="CUST-1", total=100.0)
        )
        OrderFulfillmentPM._handle(
            PaymentConfirmed(payment_id=str(uuid4()), order_id=order_id, amount=100.0)
        )
        OrderFulfillmentPM._handle(ShipmentDelivered(order_id=order_id))

        OrderFulfillmentPM._handle(
            PaymentConfirmed(payment_id=str(uuid4()), order_id=order_id, amount=50.0)
        )

        stream_name = f"{OrderFulfillmentPM.meta_.stream_category}-{order_id}"
        messages = test_domain.event_store.read(stream_name)

        # The PM is complete, so it skips the fourth event.
        assert len(messages) == 3

    def test_end_parameter_completed_pm_skips_events(self, test_domain):
        order_id = str(uuid4())

        OrderFulfillmentPM._handle(
            OrderPlaced(order_id=order_id, customer_id="CUST-1", total=100.0)
        )
        OrderFulfillmentPM._handle(
            PaymentFailed(payment_id=str(uuid4()), order_id=order_id, reason="Declined")
        )

        # The PaymentFailed handler carries ``end=True``, so the PM is complete.
        OrderFulfillmentPM._handle(ShipmentDelivered(order_id=order_id))

        stream_name = f"{OrderFulfillmentPM.meta_.stream_category}-{order_id}"
        messages = test_domain.event_store.read(stream_name)

        assert len(messages) == 2

    def test_completed_pm_skips_a_repeated_start_event(self, test_domain):
        """A start event reaches ``_load_or_create`` with ``is_start=True``.

        That call creates an instance when it finds none. It finds the completed
        instance here, so the PM skips the event.
        """
        order_id = str(uuid4())

        OrderFulfillmentPM._handle(
            OrderPlaced(order_id=order_id, customer_id="CUST-1", total=100.0)
        )
        OrderFulfillmentPM._handle(
            PaymentFailed(payment_id=str(uuid4()), order_id=order_id, reason="Declined")
        )

        OrderFulfillmentPM._handle(
            OrderPlaced(order_id=order_id, customer_id="CUST-1", total=100.0)
        )

        stream_name = f"{OrderFulfillmentPM.meta_.stream_category}-{order_id}"
        messages = test_domain.event_store.read(stream_name)

        assert len(messages) == 2
        assert messages[-1].to_domain_object().is_complete is True


class TestMultipleInstances:
    def test_multiple_pm_instances_tracked_independently(self, test_domain):
        order_id_1 = str(uuid4())
        order_id_2 = str(uuid4())

        OrderFulfillmentPM._handle(
            OrderPlaced(order_id=order_id_1, customer_id="CUST-1", total=100.0)
        )
        OrderFulfillmentPM._handle(
            OrderPlaced(order_id=order_id_2, customer_id="CUST-2", total=200.0)
        )

        OrderFulfillmentPM._handle(
            PaymentConfirmed(payment_id=str(uuid4()), order_id=order_id_1, amount=100.0)
        )

        stream_1 = f"{OrderFulfillmentPM.meta_.stream_category}-{order_id_1}"
        stream_2 = f"{OrderFulfillmentPM.meta_.stream_category}-{order_id_2}"

        messages_1 = test_domain.event_store.read(stream_1)
        messages_2 = test_domain.event_store.read(stream_2)

        assert len(messages_1) == 2
        assert len(messages_2) == 1

        transition_1 = messages_1[-1].to_domain_object()
        assert transition_1.state["status"] == "awaiting_shipment"

        transition_2 = messages_2[-1].to_domain_object()
        assert transition_2.state["status"] == "awaiting_payment"
