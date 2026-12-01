"""Log a failed shipment event from a handler's `handle_error` classmethod.

Usage:
    shipment = Shipment(shipment_id="SHP-001", order_id="ORD-001", carrier="FedEx")
    domain.repository_for(Shipment).add(shipment)
    domain.process(DispatchShipment(shipment_id="SHP-001"))
    # ShipmentNotifier processes ShipmentDispatched and issues RecordShipmentLog
"""

import logging

from protean import Domain, current_domain, handle
from protean.exceptions import ObjectNotFoundError
from protean.fields import Identifier, String, Text

domain = Domain()
domain.config["event_processing"] = "sync"
domain.config["command_processing"] = "sync"

logger = logging.getLogger(__name__)


@domain.command(part_of="Shipment")
class DispatchShipment:
    """A request to dispatch a shipment."""

    shipment_id: Identifier(required=True)


@domain.command(part_of="ShipmentLog")
class RecordShipmentLog:
    """A request to record one log entry for a shipment."""

    log_id: Identifier(required=True)
    shipment_id: Identifier(required=True)
    message: Text(required=True)


@domain.event(part_of="Shipment")
class ShipmentDispatched:
    """Raised when a shipment is dispatched."""

    shipment_id: Identifier(required=True)
    order_id: Identifier(required=True)
    carrier: String(required=True)


@domain.aggregate
class Shipment:
    """The delivery of one order by a carrier."""

    shipment_id: Identifier(identifier=True)
    order_id: Identifier(required=True)
    carrier: String(required=True)
    status: String(default="pending")

    def dispatch(self):
        if self.status != "pending":
            raise ValueError(f"Cannot dispatch shipment in '{self.status}' status")
        self.status = "dispatched"
        self.raise_(
            ShipmentDispatched(
                shipment_id=self.shipment_id,
                order_id=self.order_id,
                carrier=self.carrier,
            )
        )


@domain.aggregate
class ShipmentLog:
    """A shipment's notification log, one entry per event that caused it."""

    log_id: Identifier(identifier=True)
    shipment_id: Identifier(required=True)
    message: Text(required=True)


@domain.command_handler(part_of=Shipment)
class ShipmentCommandHandler:
    """Handles the commands that change a Shipment."""

    @handle(DispatchShipment)
    def dispatch_shipment(self, command: DispatchShipment):
        repo = current_domain.repository_for(Shipment)
        shipment = repo.get(command.shipment_id)
        shipment.dispatch()
        repo.add(shipment)


@domain.command_handler(part_of=ShipmentLog)
class ShipmentLogCommandHandler:
    """Handles the commands that change a ShipmentLog."""

    @handle(RecordShipmentLog)
    def record_shipment_log(self, command: RecordShipmentLog):
        repo = current_domain.repository_for(ShipmentLog)
        try:
            repo.get(command.log_id)
        except ObjectNotFoundError:
            repo.add(
                ShipmentLog(
                    log_id=command.log_id,
                    shipment_id=command.shipment_id,
                    message=command.message,
                )
            )
        else:
            return  # Already recorded. A second entry would repeat the log.


@domain.event_handler(part_of=Shipment)
class ShipmentNotifier:
    """Records each dispatched shipment in its ShipmentLog."""

    @handle(ShipmentDispatched)
    def on_shipment_dispatched(self, event: ShipmentDispatched):
        current_domain.process(
            RecordShipmentLog(
                # A shipment is dispatched once, so this id names one entry.
                log_id=f"{event.shipment_id}:dispatched",
                shipment_id=event.shipment_id,
                message=f"Shipment {event.shipment_id} dispatched via "
                f"{event.carrier} for order {event.order_id}",
            )
        )

    @classmethod
    def handle_error(cls, exc: Exception, message) -> None:
        logger.error(
            "Shipment event processing failed: %s (type: %s)",
            str(exc),
            type(exc).__name__,
        )


if __name__ == "__main__":
    domain.init(traverse=False)

    with domain.domain_context():
        shipment = Shipment(
            shipment_id="SHP-001",
            order_id="ORD-001",
            carrier="FedEx",
        )
        domain.repository_for(Shipment).add(shipment)
        domain.process(DispatchShipment(shipment_id="SHP-001"))
        log = domain.repository_for(ShipmentLog).get("SHP-001:dispatched")
        print(f"Shipment dispatched - logged: {log.message}")

        try:
            domain.process(DispatchShipment(shipment_id="SHP-001"))
        except ValueError as e:
            print(f"Expected error: {e}")
