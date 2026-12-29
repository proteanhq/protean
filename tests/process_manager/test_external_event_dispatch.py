"""A process manager handles external events that another domain owns.

ShopStream's OrderCheckoutSaga handles StockReserved from Inventory and
PaymentSucceeded from Payments. The domain registers both with
``register_external_event()``. ``test_sync_dispatch_integration.py`` covers
events that the test domain registers itself.
"""

from uuid import uuid4

import pytest

from protean import Aggregate, Event, ProcessManager
from protean.core.unit_of_work import UnitOfWork
from protean.testing import given
from protean.utils.eventing import Message
from protean.utils.globals import current_domain
from protean.utils.mixins import handle


class Order(Aggregate):
    customer_id: str | None = None
    total: float | None = None

    @classmethod
    def place(cls, customer_id: str, total: float):
        order = cls(customer_id=customer_id, total=total)
        order.raise_(
            OrderPlaced(order_id=str(order.id), customer_id=customer_id, total=total)
        )
        return order


class OrderPlaced(Event, part_of=Order):
    order_id: str | None = None
    customer_id: str | None = None
    total: float | None = None


class StockReserved(Event):
    """Stock was reserved for an order in the Inventory domain."""

    __version__ = 1
    inventory_item_id: str | None = None
    reservation_id: str | None = None
    order_id: str | None = None
    quantity: float | None = None


class PaymentSucceeded(Event):
    """A payment for an order succeeded in the Payments domain."""

    __version__ = 1
    payment_id: str | None = None
    order_id: str | None = None
    amount: float | None = None


class CrossDomainPM(
    ProcessManager,
    stream_categories=[
        "test::order",
        "inventory::inventory_item",
        "payments::payment",
    ],
):
    order_id: str | None = None
    reservation_id: str | None = None
    payment_id: str | None = None
    status: str = "new"

    @handle(OrderPlaced, start=True, correlate="order_id")
    def on_order_placed(self, event: OrderPlaced) -> None:
        self.order_id = event.order_id
        self.status = "awaiting_reservation"

    @handle(StockReserved, correlate="order_id")
    def on_stock_reserved(self, event: StockReserved) -> None:
        self.reservation_id = event.reservation_id
        self.status = "awaiting_payment"

    @handle(PaymentSucceeded, correlate="order_id")
    def on_payment_succeeded(self, event: PaymentSucceeded) -> None:
        self.payment_id = event.payment_id
        self.status = "completed"
        self.mark_as_complete()


class UnhandledExternalEvent(Event):
    some_field: str | None = None


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Order)
    test_domain.register(OrderPlaced)

    # The stream categories include the other domains' streams.
    test_domain.register(CrossDomainPM)

    test_domain.register_external_event(StockReserved, "Inventory.StockReserved.v1")
    test_domain.register_external_event(
        PaymentSucceeded, "Payments.PaymentSucceeded.v1"
    )

    test_domain.init(traverse=False)


class TestExternalEventHandlerWiring:
    def test_internal_event_type_in_handlers(self, test_domain):
        assert OrderPlaced.__type__ in CrossDomainPM._handlers
        assert OrderPlaced.__type__ == f"{test_domain.camel_case_name}.OrderPlaced.v1"

    def test_external_event_type_in_handlers(self, test_domain):
        assert "Inventory.StockReserved.v1" in CrossDomainPM._handlers
        assert "Payments.PaymentSucceeded.v1" in CrossDomainPM._handlers

    def test_external_event_type_attribute(self, test_domain):
        assert StockReserved.__type__ == "Inventory.StockReserved.v1"
        assert PaymentSucceeded.__type__ == "Payments.PaymentSucceeded.v1"

    def test_external_events_in_events_and_commands(self, test_domain):
        # Deserialization looks up an external event's type in ``_events_and_commands``.
        assert "Inventory.StockReserved.v1" in test_domain._events_and_commands
        assert "Payments.PaymentSucceeded.v1" in test_domain._events_and_commands


class TestHandlersForWithExternalEvents:
    def test_handlers_for_internal_event(self, test_domain):
        event = OrderPlaced(order_id=str(uuid4()), customer_id="CUST-1", total=100.0)
        handlers = current_domain.handlers_for(event)
        assert CrossDomainPM in handlers

    def test_handlers_for_external_event_stock_reserved(self, test_domain):
        # An external event has no ``meta_.part_of``. ``handlers_for()`` then scans
        # every registered stream category for a handler of the event's ``__type__``.
        event = StockReserved(
            inventory_item_id="INV-1",
            reservation_id="RES-1",
            order_id="ORD-1",
            quantity=2,
        )
        handlers = current_domain.handlers_for(event)
        assert CrossDomainPM in handlers

    def test_handlers_for_external_event_payment_succeeded(self, test_domain):
        event = PaymentSucceeded(
            payment_id="PAY-1",
            order_id="ORD-1",
            amount=100.0,
        )
        handlers = current_domain.handlers_for(event)
        assert CrossDomainPM in handlers

    def test_handlers_for_unregistered_external_event(self, test_domain):
        test_domain.register_external_event(
            UnhandledExternalEvent, "OtherDomain.UnhandledEvent.v1"
        )

        event = UnhandledExternalEvent(some_field="val-1")
        handlers = current_domain.handlers_for(event)
        assert CrossDomainPM not in handlers


class TestSyncDispatchWithExternalEvents:
    def test_sync_dispatch_internal_event_starts_pm(self, test_domain):
        order = Order.place(customer_id="CUST-1", total=100.0)
        with UnitOfWork():
            current_domain.repository_for(Order).add(order)

        stream_name = f"{CrossDomainPM.meta_.stream_category}-{order.id}"
        messages = test_domain.event_store.read(stream_name)
        assert len(messages) == 1

        transition = messages[0].to_domain_object()
        assert transition.state["order_id"] == str(order.id)
        assert transition.state["status"] == "awaiting_reservation"

    def test_given_feeds_an_external_event_through_the_sync_drain(self, test_domain):
        # An external event has no ``part_of``. The drain builds its current
        # message from the event's own metadata, so the process manager still runs.
        order_id = str(uuid4())
        result = given(
            CrossDomainPM,
            OrderPlaced(order_id=order_id, customer_id="CUST-1", total=100.0),
            StockReserved(
                inventory_item_id=str(uuid4()),
                reservation_id="RES-1",
                order_id=order_id,
                quantity=1.0,
            ),
        )

        assert result.transition_count == 2
        assert result.reservation_id == "RES-1"
        assert result.status == "awaiting_payment"


# In production, only the Engine's Message path dispatches external events.
class TestMessageDispatchWithExternalEvents:
    def _make_message(self, event_cls, event_data, stream_category, stream_id):
        from protean.utils.eventing import (
            DomainMeta,
            MessageEnvelope,
            MessageHeaders,
            Metadata,
        )

        event = event_cls(**event_data)
        headers = MessageHeaders(
            id=f"{stream_category}-{stream_id}-0",
            type=event_cls.__type__,
            stream=f"{stream_category}-{stream_id}",
        )
        envelope = MessageEnvelope.build(event.payload)
        domain_meta = DomainMeta(
            fqn=f"tests.process_manager.test_external_event_dispatch.{event_cls.__name__}",
            kind="EVENT",
            stream_category=stream_category,
            version=1,
        )
        metadata = Metadata(headers=headers, envelope=envelope, domain=domain_meta)
        return Message(data=event.payload, metadata=metadata)

    def test_external_event_via_message_dispatch(self, test_domain):
        order_id = str(uuid4())

        msg1 = self._make_message(
            OrderPlaced,
            {"order_id": order_id, "customer_id": "CUST-1", "total": 100.0},
            "test::order",
            order_id,
        )
        CrossDomainPM._handle(msg1)

        reservation_id = str(uuid4())
        msg2 = self._make_message(
            StockReserved,
            {
                "inventory_item_id": str(uuid4()),
                "reservation_id": reservation_id,
                "order_id": order_id,
                "quantity": 2,
            },
            "inventory::inventory_item",
            str(uuid4()),
        )
        CrossDomainPM._handle(msg2)

        pm_stream = f"{CrossDomainPM.meta_.stream_category}-{order_id}"
        transitions = test_domain.event_store.read(pm_stream)
        assert len(transitions) == 2

        final = transitions[-1].to_domain_object()
        assert final.state["status"] == "awaiting_payment"
        assert final.state["reservation_id"] == reservation_id

    def test_full_lifecycle_with_external_events(self, test_domain):
        order_id = str(uuid4())
        reservation_id = str(uuid4())
        payment_id = str(uuid4())

        msg1 = self._make_message(
            OrderPlaced,
            {"order_id": order_id, "customer_id": "CUST-1", "total": 100.0},
            "test::order",
            order_id,
        )
        CrossDomainPM._handle(msg1)

        msg2 = self._make_message(
            StockReserved,
            {
                "inventory_item_id": str(uuid4()),
                "reservation_id": reservation_id,
                "order_id": order_id,
                "quantity": 2,
            },
            "inventory::inventory_item",
            str(uuid4()),
        )
        CrossDomainPM._handle(msg2)

        msg3 = self._make_message(
            PaymentSucceeded,
            {
                "payment_id": payment_id,
                "order_id": order_id,
                "amount": 100.0,
            },
            "payments::payment",
            str(uuid4()),
        )
        CrossDomainPM._handle(msg3)

        pm_stream = f"{CrossDomainPM.meta_.stream_category}-{order_id}"
        transitions = test_domain.event_store.read(pm_stream)
        assert len(transitions) == 3

        final = transitions[-1].to_domain_object()
        assert final.state["status"] == "completed"
        assert final.state["payment_id"] == payment_id
        assert final.is_complete is True

    def test_mixed_sync_then_message(self, test_domain):
        order = Order.place(customer_id="CUST-1", total=100.0)
        with UnitOfWork():
            current_domain.repository_for(Order).add(order)

        reservation_id = str(uuid4())
        msg = self._make_message(
            StockReserved,
            {
                "inventory_item_id": str(uuid4()),
                "reservation_id": reservation_id,
                "order_id": str(order.id),
                "quantity": 2,
            },
            "inventory::inventory_item",
            str(uuid4()),
        )
        CrossDomainPM._handle(msg)

        pm_stream = f"{CrossDomainPM.meta_.stream_category}-{order.id}"
        transitions = test_domain.event_store.read(pm_stream)
        assert len(transitions) == 2

        final = transitions[-1].to_domain_object()
        assert final.state["status"] == "awaiting_payment"
        assert final.state["reservation_id"] == reservation_id

    def test_completed_pm_skips_external_events_via_message(self, test_domain):
        order_id = str(uuid4())

        msg1 = self._make_message(
            OrderPlaced,
            {"order_id": order_id, "customer_id": "CUST-1", "total": 100.0},
            "test::order",
            order_id,
        )
        CrossDomainPM._handle(msg1)

        msg2 = self._make_message(
            StockReserved,
            {
                "inventory_item_id": str(uuid4()),
                "reservation_id": str(uuid4()),
                "order_id": order_id,
                "quantity": 2,
            },
            "inventory::inventory_item",
            str(uuid4()),
        )
        CrossDomainPM._handle(msg2)

        msg3 = self._make_message(
            PaymentSucceeded,
            {
                "payment_id": str(uuid4()),
                "order_id": order_id,
                "amount": 100.0,
            },
            "payments::payment",
            str(uuid4()),
        )
        CrossDomainPM._handle(msg3)

        pm_stream = f"{CrossDomainPM.meta_.stream_category}-{order_id}"
        transitions = test_domain.event_store.read(pm_stream)
        assert len(transitions) == 3

        msg4 = self._make_message(
            PaymentSucceeded,
            {
                "payment_id": str(uuid4()),
                "order_id": order_id,
                "amount": 50.0,
            },
            "payments::payment",
            str(uuid4()),
        )
        CrossDomainPM._handle(msg4)

        # The PM is complete, so it skips the fourth event.
        transitions = test_domain.event_store.read(pm_stream)
        assert len(transitions) == 3

    def test_external_event_message_deserialization_round_trip(self, test_domain):
        event_data = {
            "inventory_item_id": "INV-1",
            "reservation_id": "RES-1",
            "order_id": "ORD-1",
            "quantity": 2.0,
        }
        msg = self._make_message(
            StockReserved,
            event_data,
            "inventory::inventory_item",
            "INV-1",
        )

        # A round-trip through a dict stands in for the Redis transport.
        msg_dict = msg.to_dict()
        reconstructed = Message.deserialize(msg_dict)

        assert reconstructed.metadata.headers.type == "Inventory.StockReserved.v1"

        domain_obj = reconstructed.to_domain_object()
        assert domain_obj.__class__.__name__ == "StockReserved"
        assert domain_obj.__class__.__type__ == "Inventory.StockReserved.v1"
        assert domain_obj.order_id == "ORD-1"
        assert domain_obj.reservation_id == "RES-1"

        assert domain_obj.__class__.__type__ in CrossDomainPM._handlers
