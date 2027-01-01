from typing import Any

from protean import Aggregate, Command, CommandHandler, Domain, Subscriber, handle
from protean.fields import auto, field
from protean.utils.globals import current_domain

domain = Domain(name="Fulfillment")
domain.config["command_processing"] = "sync"
domain.config["message_processing"] = "sync"


# --8<-- [start:model]
class Shipment(Aggregate):
    shipment_id: str = auto(identifier=True)
    order_id: str
    customer_id: str | None = None
    items: list[Any] = field(default_factory=list)
    shipping_priority: str = "standard"
    shipping_address: str | None = None


class CreateShipment(Command, part_of=Shipment):
    order_id: str
    customer_id: str | None = None
    items: list[Any] = field(default_factory=list)
    shipping_priority: str = "standard"
    shipping_address: str | None = None


# --8<-- [end:model]


class ShipmentCommandHandler(CommandHandler, part_of=Shipment):
    @handle(CreateShipment)
    def create(self, command: CreateShipment):
        current_domain.repository_for(Shipment).add(Shipment(**command.payload))


# --8<-- [start:subscriber]
class OrderEventsSubscriber(Subscriber, stream="orders"):
    def __call__(self, payload: dict) -> None:
        event_type = payload.get("type")

        if event_type == "OrderPlaced":
            # Translate external payload into internal command
            current_domain.process(
                CreateShipment(
                    order_id=payload["order_id"],
                    customer_id=payload["customer_id"],
                    items=[
                        {"product_id": item["product_id"], "quantity": item["quantity"]}
                        for item in payload["items"]
                    ],
                    shipping_priority="standard",
                )
            )


# --8<-- [end:subscriber]

domain.init()
