from protean import Aggregate, Command, CommandHandler, Domain, Subscriber, handle
from protean.fields import Auto, Identifier, String
from protean.utils.globals import current_domain

# --8<-- [start:subscriber]
# In the Fulfillment domain
fulfillment = Domain(name="Fulfillment")


class OrderEventSubscriber(Subscriber, broker="default", stream="myapp::order"):
    def __call__(self, payload: dict) -> None:
        event_type = payload.get("metadata", {}).get("headers", {}).get("type", "")
        if event_type == "MyApp.OrderShipped.v1":
            data = payload.get("data", {})
            fulfillment.process(
                CreateShipment(
                    order_id=data["order_id"],
                    tracking_number=data["tracking_number"],
                )
            )


# --8<-- [end:subscriber]

fulfillment.config["command_processing"] = "sync"
fulfillment.config["message_processing"] = "sync"


class Shipment(Aggregate):
    shipment_id: Auto(identifier=True)
    order_id: Identifier(required=True)
    tracking_number: String(max_length=50)


class CreateShipment(Command, part_of=Shipment):
    order_id: Identifier(required=True)
    tracking_number: String(max_length=50)


class ShipmentCommandHandler(CommandHandler, part_of=Shipment):
    @handle(CreateShipment)
    def create(self, command: CreateShipment):
        current_domain.repository_for(Shipment).add(Shipment(**command.payload))


fulfillment.init()
