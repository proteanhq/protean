import asyncio
from datetime import UTC, datetime

import pytest

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Entity,
    Event,
    EventHandler,
    Projection,
    value_object_from_entity,
)
from protean.domain import Domain
from protean.exceptions import ObjectNotFoundError
from protean.fields import (
    Date,
    DateTime,
    Float,
    HasMany,
    Identifier,
    Integer,
    List,
    String,
    ValueObject,
)
from protean.server import Engine
from protean.utils import Processing
from protean.utils.globals import current_domain
from protean.utils.mixins import handle
from tests.shared import MESSAGE_DB_URI


class Order(Aggregate):
    customer_id: Identifier(required=True)
    items = HasMany("OrderItem")
    total: Float(required=True)
    ordered_at: DateTime(default=lambda: datetime.now(UTC))


class OrderItem(Entity, part_of=Order):
    product_id: Identifier(required=True)
    price: Float(required=True)
    quantity: Integer(required=True)


OrderItemVO = value_object_from_entity(OrderItem)


class PlaceOrder(Command, part_of=Order):
    order_id: Identifier(identifier=True)
    customer_id: Identifier(required=True)
    items: List(content_type=ValueObject(OrderItemVO))
    total: Float(required=True)
    ordered_at: DateTime(required=True)


class OrderPlaced(Event, part_of=Order):
    order_id: Identifier(identifier=True)
    customer_id: Identifier(required=True)
    items: List(content_type=ValueObject(OrderItemVO))
    total: Float(required=True)
    ordered_at: DateTime(required=True)


class OrdersCommandHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place_order(self, command: PlaceOrder):
        items = [OrderItem.from_value_object(item) for item in command.items]
        order = Order(
            id=command.order_id,
            customer_id=command.customer_id,
            items=items,
            total=command.total,
            ordered_at=command.ordered_at,
        )
        order.raise_(
            OrderPlaced(
                order_id=order.id,
                customer_id=order.customer_id,
                items=command.items,
                total=order.total,
                ordered_at=order.ordered_at,
            )
        )
        current_domain.repository_for(Order).add(order)


class DailyOrders(Projection):
    date: Date(identifier=True)
    total: Integer(required=True)


class OrdersEventHandler(EventHandler, part_of=Order):
    @handle(OrderPlaced)
    def order_placed(self, event: OrderPlaced):
        try:
            projection = current_domain.repository_for(DailyOrders).get(
                event.ordered_at.date()
            )
        except ObjectNotFoundError:
            projection = DailyOrders(date=event.ordered_at.date(), total=1)
            current_domain.repository_for(DailyOrders).add(projection)


class Customer(Aggregate):
    name: String(required=True)
    order_history = HasMany("OrderHistory")


class OrderHistory(Entity, part_of=Customer):
    order_id: Identifier(identifier=True)
    items: List(content_type=ValueObject(OrderItemVO))
    total: Float(required=True)
    ordered_at: DateTime(required=True)


class CustomerOrderEventHandler(
    EventHandler,
    part_of=Customer,
    stream_category="test::order",
):
    @handle(OrderPlaced)
    def order_placed(self, event: OrderPlaced):
        customer = current_domain.repository_for(Customer).get(event.customer_id)
        order_history = OrderHistory(
            order_id=event.order_id,
            items=event.items,
            total=event.total,
            ordered_at=event.ordered_at,
        )
        customer.add_order_history(order_history)
        current_domain.repository_for(Customer).add(customer)


class Shipment(Aggregate):
    order_id: Identifier(required=True)
    customer_id: Identifier(required=True)
    items: List(content_type=ValueObject(OrderItemVO))
    status: String(
        choices=["PENDING", "SHIPPED", "DELIVERED", "CANCELLED"], default="PENDING"
    )
    shipped_at: DateTime()


class ShipmentEventHandler(
    EventHandler,
    part_of=Shipment,
    stream_category="test::order",
):
    @handle(OrderPlaced)
    def order_placed(self, event: OrderPlaced):
        shipment = Shipment(
            order_id=event.order_id,
            customer_id=event.customer_id,
            items=event.items,
        )
        current_domain.repository_for(Shipment).add(shipment)


@pytest.fixture
def test_domain():
    test_domain = Domain(name="Test")

    test_domain.config["event_store"] = {
        "provider": "message_db",
        "database_uri": MESSAGE_DB_URI,
    }
    test_domain.config["command_processing"] = Processing.ASYNC.value
    test_domain.config["event_processing"] = Processing.ASYNC.value

    test_domain.register(Order)
    test_domain.register(OrderItem)
    test_domain.register(PlaceOrder)
    test_domain.register(OrderPlaced)
    test_domain.register(OrdersCommandHandler)
    test_domain.register(OrdersEventHandler)
    test_domain.register(DailyOrders)

    test_domain.register(Customer)
    test_domain.register(OrderHistory)
    test_domain.register(CustomerOrderEventHandler)
    test_domain.init(traverse=False)

    yield test_domain


@pytest.fixture
def shipment_domain():
    shipment_domain = Domain(name="Shipment")

    shipment_domain.config["event_store"] = {
        "provider": "message_db",
        "database_uri": MESSAGE_DB_URI,
    }
    shipment_domain.config["command_processing"] = Processing.ASYNC.value
    shipment_domain.config["event_processing"] = Processing.ASYNC.value

    shipment_domain.register(Shipment)
    shipment_domain.register(ShipmentEventHandler)

    # ``OrderPlaced`` belongs to ``test_domain``, so the shipment domain registers
    # it as an external event. Both domains are built in Protean, so the shipment
    # domain can register the event class itself.
    shipment_domain.register_external_event(OrderPlaced, "Test.OrderPlaced.v1")

    shipment_domain.init(traverse=False)

    yield shipment_domain


@pytest.mark.message_db
def test_workflow_among_protean_domains(test_domain, shipment_domain):
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

    with test_domain.domain_context():
        customer = Customer(id="1", name="John Doe")
        test_domain.repository_for(Customer).add(customer)

        command = PlaceOrder(
            order_id="1",
            customer_id="1",
            items=[OrderItemVO(product_id="1", price=100.0, quantity=1)],
            total=100.0,
            ordered_at=datetime.now(UTC),
        )
        test_domain.process(command)

        engine = Engine(domain=test_domain, test_mode=True)
        engine.run()

        # Event Handler on same aggregate updates projection.
        projection = test_domain.repository_for(DailyOrders).get(
            command.ordered_at.date()
        )
        assert projection.total == 1
        assert projection.date == command.ordered_at.date()

        # Event Handler on different aggregate updates history.
        refreshed_customer = test_domain.repository_for(Customer).get(customer.id)
        assert len(refreshed_customer.order_history) == 1

    # Close the event loop of the first domain before the shipment domain runs.
    if not loop.is_closed():
        loop.close()
    asyncio.set_event_loop(None)

    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

    # An event handler in another domain creates a new aggregate.
    with shipment_domain.domain_context():
        engine = Engine(domain=shipment_domain, test_mode=True)
        engine.run()

        shipments = (
            shipment_domain.repository_for(Shipment)
            .query.filter(order_id=command.order_id)
            .all()
            .items
        )
        assert len(shipments) == 1
        assert shipments[0].order_id == command.order_id
        assert shipments[0].customer_id == command.customer_id
        assert shipments[0].items == command.items
        assert shipments[0].status == "PENDING"
        assert shipments[0].shipped_at is None

    if not loop.is_closed():
        loop.close()
    asyncio.set_event_loop(None)
