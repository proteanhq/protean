"""A sync event handler runs with its event as ``g.message_in_context``.

The async engine does the same, so both modes store one causation chain
(ADR-0053).
"""

from uuid import uuid4

import pytest

from protean import Aggregate, Command, CommandHandler, Event, EventHandler
from protean.fields import Identifier, String
from protean.server import Engine
from protean.utils.globals import current_domain, g
from protean.utils.mixins import handle


class Order(Aggregate):
    order_id = Identifier(identifier=True)
    customer_name = String()
    status = String(default="pending")

    def place(self) -> None:
        self.raise_(
            OrderPlaced(order_id=self.order_id, customer_name=self.customer_name)
        )

    def confirm(self) -> None:
        self.status = "confirmed"
        self.raise_(OrderConfirmed(order_id=self.order_id))


class OrderPlaced(Event, part_of=Order):
    order_id = Identifier()
    customer_name = String()


class OrderConfirmed(Event, part_of=Order):
    order_id = Identifier()


class Shipment(Aggregate):
    shipment_id = Identifier(identifier=True)
    order_id = Identifier()


class ShipmentRequested(Event, part_of=Shipment):
    shipment_id = Identifier()
    order_id = Identifier()


class PlaceOrder(Command, part_of=Order):
    order_id = Identifier(identifier=True)
    customer_name = String()


class RequestShipment(Command, part_of=Shipment):
    shipment_id = Identifier(identifier=True)
    order_id = Identifier()


class PlaceOrderHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place_order(self, command: PlaceOrder) -> None:
        order = Order(order_id=command.order_id, customer_name=command.customer_name)
        order.place()
        current_domain.repository_for(Order).add(order)


class RequestShipmentHandler(CommandHandler, part_of=Shipment):
    @handle(RequestShipment)
    def request_shipment(self, command: RequestShipment) -> None:
        shipment = Shipment(shipment_id=command.shipment_id, order_id=command.order_id)
        shipment.raise_(
            ShipmentRequested(
                shipment_id=command.shipment_id, order_id=command.order_id
            )
        )
        current_domain.repository_for(Shipment).add(shipment)


seen_messages: list = []


class OrderConfirmationHandler(EventHandler, part_of=Order):
    @handle(OrderPlaced)
    def confirm_order(self, event: OrderPlaced) -> None:
        seen_messages.append(g.get("message_in_context"))
        repo = current_domain.repository_for(Order)
        order = repo.get(event.order_id)
        order.confirm()
        repo.add(order)


class ShippingHandler(EventHandler, part_of=Order):
    @handle(OrderPlaced)
    def request_shipment(self, event: OrderPlaced) -> None:
        current_domain.process(
            RequestShipment(
                shipment_id=f"ship-{event.order_id}", order_id=event.order_id
            ),
            asynchronous=False,
        )


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    seen_messages.clear()
    for element in (
        Order,
        OrderPlaced,
        OrderConfirmed,
        Shipment,
        ShipmentRequested,
        PlaceOrder,
        RequestShipment,
        PlaceOrderHandler,
        RequestShipmentHandler,
        OrderConfirmationHandler,
        ShippingHandler,
    ):
        test_domain.register(element)
    test_domain.init(traverse=False)


def _process_order(test_domain, processing: str) -> str:
    """Process one ``PlaceOrder`` and return its correlation ID."""
    test_domain.config["event_processing"] = processing
    correlation_id = f"{processing}-{uuid4()}"
    test_domain.process(
        PlaceOrder(order_id=str(uuid4()), customer_name="Ada"),
        asynchronous=False,
        correlation_id=correlation_id,
    )
    if processing == "async":
        Engine(domain=test_domain, test_mode=True).run()
    return correlation_id


def _chain(test_domain, correlation_id: str) -> dict:
    """Return the stored messages of one chain, keyed by message type."""
    messages = [
        m
        for m in test_domain.event_store.read("$all")
        if m.metadata.domain.correlation_id == correlation_id
    ]
    by_type = {m.metadata.headers.type: m for m in messages}
    assert len(by_type) == len(messages)
    return by_type


def _shape(chain: dict) -> set[tuple[str, str | None]]:
    """Return each message type with the type of the message that caused it."""
    type_by_id = {m.metadata.headers.id: t for t, m in chain.items()}
    return {
        (t, type_by_id.get(m.metadata.domain.causation_id)) for t, m in chain.items()
    }


@pytest.mark.eventstore
def test_an_event_raised_by_a_sync_event_handler_names_the_event_as_its_cause(
    test_domain,
):
    chain = _chain(test_domain, _process_order(test_domain, "sync"))

    placed = chain[OrderPlaced.__type__]
    confirmed = chain[OrderConfirmed.__type__]
    assert placed.metadata.headers.id
    assert confirmed.metadata.domain.causation_id == placed.metadata.headers.id


@pytest.mark.eventstore
def test_a_command_sent_by_a_sync_event_handler_names_the_event_as_its_cause(
    test_domain,
):
    chain = _chain(test_domain, _process_order(test_domain, "sync"))

    placed = chain[OrderPlaced.__type__]
    request = chain[RequestShipment.__type__]
    assert placed.metadata.headers.id
    assert request.metadata.domain.causation_id == placed.metadata.headers.id
    assert (
        chain[ShipmentRequested.__type__].metadata.domain.causation_id
        == request.metadata.headers.id
    )


@pytest.mark.eventstore
def test_sync_and_async_processing_store_the_same_causation_chain(test_domain):
    sync_chain = _chain(test_domain, _process_order(test_domain, "sync"))
    async_chain = _chain(test_domain, _process_order(test_domain, "async"))

    expected = {
        (PlaceOrder.__type__, None),
        (OrderPlaced.__type__, PlaceOrder.__type__),
        (OrderConfirmed.__type__, OrderPlaced.__type__),
        (RequestShipment.__type__, OrderPlaced.__type__),
        (ShipmentRequested.__type__, RequestShipment.__type__),
    }
    assert _shape(sync_chain) == expected
    assert _shape(async_chain) == expected


@pytest.mark.eventstore
def test_a_sync_event_handler_sees_its_event_as_the_message_in_context(
    test_domain,
):
    chain = _chain(test_domain, _process_order(test_domain, "sync"))

    placed = chain[OrderPlaced.__type__]
    assert len(seen_messages) == 1
    [message] = seen_messages
    assert message.metadata.headers.type == OrderPlaced.__type__
    assert message.metadata.headers.id == placed.metadata.headers.id
    assert message.metadata.domain.causation_id == placed.metadata.domain.causation_id


def test_the_message_in_context_is_absent_again_after_a_top_level_process(
    test_domain,
):
    test_domain.config["event_processing"] = "sync"
    with test_domain.domain_context():
        test_domain.process(
            PlaceOrder(order_id=str(uuid4()), customer_name="Ada"),
            asynchronous=False,
        )

        assert len(seen_messages) == 1
        assert "message_in_context" not in g
