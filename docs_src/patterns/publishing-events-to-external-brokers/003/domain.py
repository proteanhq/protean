from protean import Aggregate, Command, CommandHandler, Domain, Subscriber, handle
from protean.fields import auto, field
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
    shipment_id: str = auto(identifier=True)
    order_id: str
    tracking_number: str | None = field(max_length=50, default=None)


class CreateShipment(Command, part_of=Shipment):
    order_id: str
    tracking_number: str | None = field(max_length=50, default=None)


class ShipmentCommandHandler(CommandHandler, part_of=Shipment):
    @handle(CreateShipment)
    def create(self, command: CreateShipment):
        current_domain.repository_for(Shipment).add(Shipment(**command.payload))


fulfillment.init()
