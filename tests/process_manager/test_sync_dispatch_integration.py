"""A process manager receives events through the unit of work and through the Engine's Message path.

The synchronous path starts when an aggregate raises an event. It runs through
the unit of work commit, ``handlers_for()`` and ``PM._handle()``, and ends with
the transition in the event store. On the Message path, ``PM._handle(message)``
turns the Message into the event with ``to_domain_object()`` and calls the
handler. The other process manager tests call ``_handle()`` directly with raw
events.
"""

from uuid import uuid4

import pytest

from protean.core.unit_of_work import UnitOfWork
from protean.utils.eventing import Message
from protean.utils.globals import current_domain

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


class TestSyncDispatchStartEvent:
    def test_aggregate_save_triggers_pm_via_uow(self, test_domain):
        order = Order.place(customer_id="CUST-1", total=100.0)

        with UnitOfWork():
            repo = current_domain.repository_for(Order)
            repo.add(order)

        stream_name = f"{OrderFulfillmentPM.meta_.stream_category}-{order.id}"
        messages = test_domain.event_store.read(stream_name)
        assert len(messages) == 1

        transition = messages[0].to_domain_object()
        assert transition.state["order_id"] == str(order.id)
        assert transition.state["status"] == "awaiting_payment"

    def test_handlers_for_returns_pm_for_start_event(self, test_domain):
        event = OrderPlaced(order_id=str(uuid4()), customer_id="CUST-1", total=100.0)
        handlers = current_domain.handlers_for(event)
        assert OrderFulfillmentPM in handlers


class TestSyncDispatchMultiStep:
    """Each step comes from saving a different aggregate."""

    def test_two_step_lifecycle_via_sync_dispatch(self, test_domain):
        order = Order.place(customer_id="CUST-1", total=100.0)
        with UnitOfWork():
            current_domain.repository_for(Order).add(order)

        payment = Payment.confirm(order_id=str(order.id), amount=100.0)
        with UnitOfWork():
            current_domain.repository_for(Payment).add(payment)

        stream_name = f"{OrderFulfillmentPM.meta_.stream_category}-{order.id}"
        messages = test_domain.event_store.read(stream_name)
        assert len(messages) == 2

        transition = messages[-1].to_domain_object()
        assert transition.state["status"] == "awaiting_shipment"
        assert transition.state["payment_id"] == str(payment.id)

    def test_full_lifecycle_via_sync_dispatch(self, test_domain):
        order = Order.place(customer_id="CUST-1", total=100.0)
        with UnitOfWork():
            current_domain.repository_for(Order).add(order)

        payment = Payment.confirm(order_id=str(order.id), amount=100.0)
        with UnitOfWork():
            current_domain.repository_for(Payment).add(payment)

        shipping = Shipping.deliver(order_id=str(order.id))
        with UnitOfWork():
            current_domain.repository_for(Shipping).add(shipping)

        stream_name = f"{OrderFulfillmentPM.meta_.stream_category}-{order.id}"
        messages = test_domain.event_store.read(stream_name)
        assert len(messages) == 3

        final = messages[-1].to_domain_object()
        assert final.state["status"] == "completed"
        assert final.is_complete is True

    def test_failure_path_via_sync_dispatch(self, test_domain):
        order = Order.place(customer_id="CUST-1", total=50.0)
        with UnitOfWork():
            current_domain.repository_for(Order).add(order)

        payment = Payment.fail(order_id=str(order.id), reason="insufficient_funds")
        with UnitOfWork():
            current_domain.repository_for(Payment).add(payment)

        stream_name = f"{OrderFulfillmentPM.meta_.stream_category}-{order.id}"
        messages = test_domain.event_store.read(stream_name)
        assert len(messages) == 2

        final = messages[-1].to_domain_object()
        assert final.state["status"] == "cancelled"
        assert final.is_complete is True


class TestMessageBasedDispatch:
    """In the Engine's async path, events arrive as Message objects deserialized from Redis.

    The PM's ``_handle()`` calls ``to_domain_object()`` to rebuild the event
    before it dispatches to a handler.
    """

    def test_event_store_message_type_matches_handler_key(self, test_domain):
        order = Order.place(customer_id="CUST-1", total=100.0)

        with UnitOfWork():
            current_domain.repository_for(Order).add(order)

        aggregate_stream = f"test::order-{order.id}"
        event_messages = test_domain.event_store.read(aggregate_stream)
        assert len(event_messages) >= 1

        # The type string starts with the domain's camel_case_name, such as
        # "Test.OrderPlaced.v1". It never starts with the aggregate name.
        expected_type = OrderPlaced.__type__
        order_placed_msg = None
        for msg in event_messages:
            if msg.metadata.headers.type == expected_type:
                order_placed_msg = msg
                break
        assert order_placed_msg is not None, (
            f"OrderPlaced message with type '{expected_type}' not found. "
            f"Available types: {[m.metadata.headers.type for m in event_messages]}"
        )

        assert expected_type in OrderFulfillmentPM._handlers

    def test_message_round_trip_preserves_type(self, test_domain):
        order = Order.place(customer_id="CUST-1", total=100.0)

        with UnitOfWork():
            current_domain.repository_for(Order).add(order)

        aggregate_stream = f"test::order-{order.id}"
        messages = test_domain.event_store.read(aggregate_stream)

        expected_type = OrderPlaced.__type__
        order_placed_msg = None
        for msg in messages:
            if msg.metadata.headers.type == expected_type:
                order_placed_msg = msg
                break
        assert order_placed_msg is not None

        # A round-trip through a dict stands in for the Redis transport.
        msg_dict = order_placed_msg.to_dict()
        reconstructed = Message.deserialize(msg_dict)

        assert reconstructed.metadata.headers.type == expected_type

        domain_obj = reconstructed.to_domain_object()
        assert domain_obj.__class__.__name__ == "OrderPlaced"
        assert domain_obj.__class__.__type__ == expected_type

        handlers = OrderFulfillmentPM._handlers.get(domain_obj.__class__.__type__)
        assert handlers is not None and len(handlers) > 0

    def test_pm_handle_with_message_from_event_store(self, test_domain):
        # A new order_id keeps this PM stream apart from the streams that sync dispatch writes.
        order_id = str(uuid4())
        event = OrderPlaced(order_id=order_id, customer_id="CUST-1", total=100.0)

        from protean.utils.eventing import (
            DomainMeta,
            MessageEnvelope,
            MessageHeaders,
            Metadata,
        )

        headers = MessageHeaders(
            id=f"test::order-{order_id}-0",
            type=OrderPlaced.__type__,
            stream=f"test::order-{order_id}",
        )
        envelope = MessageEnvelope.build(event.payload)
        domain_meta = DomainMeta(
            fqn="tests.process_manager.elements.OrderPlaced",
            kind="EVENT",
            stream_category="test::order",
            version=1,
        )
        metadata = Metadata(headers=headers, envelope=envelope, domain=domain_meta)

        # StreamSubscription receives this Message shape from Redis.
        message = Message(data=event.payload, metadata=metadata)

        OrderFulfillmentPM._handle(message)

        pm_stream = f"{OrderFulfillmentPM.meta_.stream_category}-{order_id}"
        transitions = test_domain.event_store.read(pm_stream)
        assert len(transitions) == 1

        transition = transitions[0].to_domain_object()
        assert transition.state["order_id"] == order_id
        assert transition.state["status"] == "awaiting_payment"

    def test_pm_multi_step_with_messages(self, test_domain):
        from protean.utils.eventing import (
            DomainMeta,
            MessageEnvelope,
            MessageHeaders,
            Metadata,
        )

        order_id = str(uuid4())
        payment_id = str(uuid4())

        def make_message(event_cls, event_data, stream_category, stream_id):
            event = event_cls(**event_data)
            headers = MessageHeaders(
                id=f"{stream_category}-{stream_id}-0",
                type=event_cls.__type__,
                stream=f"{stream_category}-{stream_id}",
            )
            envelope = MessageEnvelope.build(event.payload)
            domain_meta = DomainMeta(
                fqn=f"tests.process_manager.elements.{event_cls.__name__}",
                kind="EVENT",
                stream_category=stream_category,
                version=1,
            )
            metadata = Metadata(headers=headers, envelope=envelope, domain=domain_meta)
            return Message(data=event.payload, metadata=metadata)

        msg1 = make_message(
            OrderPlaced,
            {"order_id": order_id, "customer_id": "CUST-1", "total": 100.0},
            "test::order",
            order_id,
        )
        OrderFulfillmentPM._handle(msg1)

        msg2 = make_message(
            PaymentConfirmed,
            {"payment_id": payment_id, "order_id": order_id, "amount": 100.0},
            "test::payment",
            payment_id,
        )
        OrderFulfillmentPM._handle(msg2)

        pm_stream = f"{OrderFulfillmentPM.meta_.stream_category}-{order_id}"
        transitions = test_domain.event_store.read(pm_stream)
        assert len(transitions) == 2

        final = transitions[-1].to_domain_object()
        assert final.state["status"] == "awaiting_shipment"
        assert final.state["payment_id"] == payment_id
