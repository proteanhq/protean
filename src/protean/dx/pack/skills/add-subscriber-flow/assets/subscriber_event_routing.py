"""Route each tracking event type from a logistics provider to a Shipment update."""

import logging

from protean import Domain
from protean.fields import DateTime, Identifier, String

domain = Domain(__name__)
domain.config["message_processing"] = "sync"

logger = logging.getLogger(__name__)


@domain.aggregate
class Shipment:
    """A package on its way to the customer."""

    shipment_id: Identifier(identifier=True)
    order_id: Identifier(required=True)
    carrier: String(max_length=100)
    tracking_number: String(max_length=100)
    status: String(default="pending")
    last_location: String(max_length=200)
    delivered_at: DateTime()

    def mark_picked_up(self, carrier, tracking_number):
        self.carrier = carrier
        self.tracking_number = tracking_number
        self.status = "in_transit"

    def update_location(self, location):
        self.last_location = location

    def mark_delivered(self, delivered_at):
        self.status = "delivered"
        self.delivered_at = delivered_at


@domain.subscriber(stream="logistics_tracking")
class LogisticsTrackingSubscriber:
    """Routes the logistics provider's tracking events to Shipment updates."""

    def __call__(self, payload: dict) -> None:
        event = payload.get("event", "")

        if event == "pickup":
            self._handle_pickup(payload)
        elif event == "location_update":
            self._handle_location_update(payload)
        elif event == "delivery":
            self._handle_delivery(payload)
        else:
            logger.warning("Unknown logistics event: %s", event)

    def _handle_pickup(self, payload: dict) -> None:
        repo = domain.repository_for(Shipment)
        shipment = repo.get(payload["shipmentId"])
        shipment.mark_picked_up(
            carrier=payload["carrier"],
            tracking_number=payload["trackingNo"],
        )
        repo.add(shipment)

    def _handle_location_update(self, payload: dict) -> None:
        repo = domain.repository_for(Shipment)
        shipment = repo.get(payload["shipmentId"])
        shipment.update_location(location=payload["currentLocation"])
        repo.add(shipment)

    def _handle_delivery(self, payload: dict) -> None:
        repo = domain.repository_for(Shipment)
        shipment = repo.get(payload["shipmentId"])
        shipment.mark_delivered(delivered_at=payload["deliveredAt"])
        repo.add(shipment)
