from typing import Any

from protean import Aggregate, Command, CommandHandler, Domain, Subscriber, handle
from protean.fields import auto, field
from protean.utils.globals import current_domain

domain = Domain(name="Fulfillment")
domain.config["command_processing"] = "sync"
domain.config["message_processing"] = "sync"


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


class ShipmentCommandHandler(CommandHandler, part_of=Shipment):
    @handle(CreateShipment)
    def create(self, command: CreateShipment):
        current_domain.repository_for(Shipment).add(Shipment(**command.payload))


# --8<-- [start:both_versions]
def __call__(self, payload: dict) -> None:
    if payload.get("type") != "OrderPlaced":
        return

    # Handle both v1 and v2 field names
    items = payload.get("line_items") or payload.get("items", [])

    current_domain.process(
        CreateShipment(
            order_id=payload["order_id"],
            items=items,
        )
    )


# --8<-- [end:both_versions]


class OrderEventsSubscriber(Subscriber, stream="orders"):
    __call__ = __call__


domain.init()
