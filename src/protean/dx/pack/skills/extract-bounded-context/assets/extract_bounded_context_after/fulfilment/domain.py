"""The fulfilment domain after the split. It opens a shipment for each sales order."""

from protean import Aggregate, Command, CommandHandler, Domain, Subscriber, handle
from protean.fields import Identifier, String

fulfilment = Domain(name="Fulfilment")
fulfilment.config["command_processing"] = "sync"
fulfilment.config["message_processing"] = "sync"
fulfilment.config["brokers"]["events"] = {"provider": "inline"}


class Shipment(Aggregate):
    order_id = Identifier(required=True)
    address = String(required=True, max_length=200)
    status = String(default="pending", max_length=20)


class CreateShipment(Command, part_of="Shipment"):
    order_id = Identifier(required=True)
    address = String(required=True)


class ShipmentCommandHandler(CommandHandler, part_of=Shipment):
    @handle(CreateShipment)
    def create_shipment(self, command: CreateShipment) -> None:
        shipment = Shipment(order_id=command.order_id, address=command.address)
        fulfilment.repository_for(Shipment).add(shipment)


# Fulfilment names the sales event by its type string and imports no sales class.
SALES_ORDER_PLACED = "Sales.OrderPlaced.v1"


class OrderPlacedSubscriber(Subscriber, stream="sales::order", broker="events"):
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


fulfilment.init()
