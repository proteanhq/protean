"""Log a projector's failures with a `handle_error` classmethod.

Usage:
    shipment = Shipment(tracking_id="TRACK-001", destination="NYC")
    shipment.dispatch()
    domain.repository_for(Shipment).add(shipment)
    # ShipmentProjector creates the ShipmentStatus record.
"""

import logging

from protean import Domain
from protean.core.projector import on
from protean.fields import Identifier, String

domain = Domain()
domain.config["event_processing"] = "sync"

logger = logging.getLogger(__name__)


@domain.event(part_of="Shipment")
class ShipmentDispatched:
    """Raised when a shipment is dispatched."""

    shipment_id: Identifier(required=True)
    tracking_id: String(required=True)
    destination: String(required=True)


@domain.aggregate
class Shipment:
    """A parcel sent to an address."""

    tracking_id: String(required=True)
    destination: String(required=True)
    status: String(default="pending")

    def dispatch(self):
        if self.status == "dispatched":
            raise ValueError("Shipment already dispatched")
        self.status = "dispatched"
        self.raise_(
            ShipmentDispatched(
                shipment_id=self.id,
                tracking_id=self.tracking_id,
                destination=self.destination,
            )
        )


@domain.projection
class ShipmentStatus:
    """The dispatch status of one shipment, for queries."""

    shipment_id: Identifier(identifier=True, required=True)
    tracking_id: String(required=True)
    destination: String(required=True)
    status: String(default="dispatched")


@domain.projector(projector_for=ShipmentStatus, aggregates=[Shipment])
class ShipmentProjector:
    """Writes ShipmentStatus records from Shipment events."""

    @on(ShipmentDispatched)
    def on_shipment_dispatched(self, event: ShipmentDispatched):
        repo = domain.repository_for(ShipmentStatus)
        status = ShipmentStatus(
            shipment_id=event.shipment_id,
            tracking_id=event.tracking_id,
            destination=event.destination,
            status="dispatched",
        )
        repo.add(status)

    @classmethod
    def handle_error(cls, exc: Exception, message) -> None:
        logger.error(
            f"ShipmentProjector failed to process event: {exc}, message: {message}"
        )


if __name__ == "__main__":
    domain.init(traverse=False)

    with domain.domain_context():
        shipment = Shipment(tracking_id="TRACK-001", destination="New York")
        shipment.dispatch()
        domain.repository_for(Shipment).add(shipment)

        status = domain.repository_for(ShipmentStatus).get(shipment.id)
        print(f"Tracking: {status.tracking_id}, Destination: {status.destination}")
        print(f"Status: {status.status}")
        assert status.status == "dispatched"
        print("Error handling projector working correctly!")
