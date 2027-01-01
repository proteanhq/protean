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
    customer_id: str
    items: list[Any] = field(default_factory=list)
    shipping_priority: str = "standard"
    shipping_address: str | None = None


class ShipmentCommandHandler(CommandHandler, part_of=Shipment):
    @handle(CreateShipment)
    def create(self, command: CreateShipment):
        current_domain.repository_for(Shipment).add(Shipment(**command.payload))


# --8<-- [start:subscriber]
import logging

from protean.exceptions import ValidationError

logger = logging.getLogger(__name__)


class OrderEventsSubscriber(Subscriber, stream="orders"):
    def __call__(self, payload: dict) -> None:
        if payload.get("type") != "OrderPlaced":
            return

        # Validate the external data before trusting it
        if not payload.get("order_id"):
            logger.warning("Received OrderPlaced without order_id, skipping")
            return

        if not payload.get("customer_id"):
            logger.warning(
                f"Received OrderPlaced without customer_id for {payload['order_id']}"
            )
            return

        if not payload.get("items"):
            logger.warning(
                f"Received OrderPlaced with no items for {payload['order_id']}"
            )
            return

        try:
            current_domain.process(
                CreateShipment(
                    order_id=payload["order_id"],
                    customer_id=payload["customer_id"],
                    items=payload["items"],
                )
            )
        except ValidationError as e:
            logger.error(f"Failed to process OrderPlaced {payload['order_id']}: {e}")
            # Don't re-raise -- the external event was received,
            # the error is in our translation or domain rules.
            # Log for investigation rather than blocking the subscription.


# --8<-- [end:subscriber]

domain.init()
