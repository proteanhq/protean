"""Split sales and fulfilment into two Domain objects that share a published event."""

from protean import Domain, handle
from protean.fields import Identifier, String

sales = Domain(name="Sales")
sales.config["command_processing"] = "sync"
sales.config["event_processing"] = "sync"
sales.config["server"]["default_subscription_type"] = "stream"
sales.config["brokers"]["events"] = {"provider": "inline"}
sales.config["outbox"]["external_brokers"] = ["events"]


@sales.event(part_of="Order", published=True)
class OrderPlaced:
    order_id = Identifier(required=True)
    customer_id = String(required=True)
    address = String(required=True)


@sales.aggregate
class Order:
    customer_id = String(required=True, max_length=50)
    address = String(required=True, max_length=200)
    status = String(default="placed", max_length=20)

    def place(self) -> None:
        self.status = "placed"
        self.raise_(
            OrderPlaced(
                order_id=self.id,
                customer_id=self.customer_id,
                address=self.address,
            )
        )


@sales.command(part_of="Order")
class PlaceOrder:
    customer_id = String(required=True)
    address = String(required=True)


@sales.command_handler(part_of=Order)
class OrderCommandHandler:
    @handle(PlaceOrder)
    def place_order(self, command: PlaceOrder) -> None:
        order = Order(customer_id=command.customer_id, address=command.address)
        order.place()
        sales.repository_for(Order).add(order)


fulfilment = Domain(name="Fulfilment")
fulfilment.config["command_processing"] = "sync"
fulfilment.config["message_processing"] = "sync"
fulfilment.config["brokers"]["events"] = {"provider": "inline"}


@fulfilment.aggregate
class Shipment:
    order_id = Identifier(required=True)
    address = String(required=True, max_length=200)
    status = String(default="pending", max_length=20)


@fulfilment.command(part_of="Shipment")
class CreateShipment:
    order_id = Identifier(required=True)
    address = String(required=True)


@fulfilment.command_handler(part_of=Shipment)
class ShipmentCommandHandler:
    @handle(CreateShipment)
    def create_shipment(self, command: CreateShipment) -> None:
        shipment = Shipment(order_id=command.order_id, address=command.address)
        fulfilment.repository_for(Shipment).add(shipment)


SALES_ORDER_PLACED = "Sales.OrderPlaced.v1"


@fulfilment.subscriber(stream="sales::order", broker="events")
class OrderPlacedSubscriber:
    """Translates the sales OrderPlaced event into a CreateShipment command."""

    def __call__(self, payload: dict) -> None:
        if payload["metadata"]["headers"]["type"] != SALES_ORDER_PLACED:
            return
        data = payload["data"]
        command = CreateShipment(
            order_id=data["order_id"],
            address=data["address"],
        )
        fulfilment.process(command)


def relay_last_order_event() -> None:
    """Copy the last Order event to fulfilment's broker, as the outbox relay would."""
    with sales.domain_context():
        message = sales.event_store.read_last_message(Order.meta_.stream_category)

    with fulfilment.domain_context():
        fulfilment.brokers["events"].publish(
            message.metadata.domain.stream_category,
            message.to_external_dict(),
        )


if __name__ == "__main__":
    sales.init(traverse=False)
    fulfilment.init(traverse=False)

    with sales.domain_context():
        sales.process(PlaceOrder(customer_id="CUST-1", address="1 Market St"))

    relay_last_order_event()

    with fulfilment.domain_context():
        shipments = fulfilment.repository_for(Shipment).query.all()
        print(f"fulfilment opened {shipments.total} shipment(s) from the sales event")
