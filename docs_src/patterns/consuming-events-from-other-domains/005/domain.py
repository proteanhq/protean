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


# --8<-- [start:customer]
class CustomerProfile(Aggregate):
    customer_id: str = auto(identifier=True)
    default_shipping_address: str | None = None
    shipping_tier: str = "standard"


# --8<-- [end:customer]


# --8<-- [start:subscriber]
class OrderEventsSubscriber(Subscriber, stream="orders"):
    def __call__(self, payload: dict) -> None:
        if payload.get("type") != "OrderPlaced":
            return

        # Enrich with data from our domain
        customer_repo = current_domain.repository_for(CustomerProfile)
        customer = customer_repo.get(payload["customer_id"])

        current_domain.process(
            CreateShipment(
                order_id=payload["order_id"],
                customer_id=payload["customer_id"],
                shipping_address=customer.default_shipping_address,
                shipping_priority=customer.shipping_tier,
                items=payload["items"],
            )
        )


# --8<-- [end:subscriber]

domain.init()
