"""Log a failed shipment event from a handler's `handle_error` classmethod.

Usage:
    shipment = Shipment(shipment_id="SHP-001", order_id="ORD-001", carrier="FedEx")
    domain.repository_for(Shipment).add(shipment)
    domain.process(DispatchShipment(shipment_id="SHP-001"))
    # ShipmentNotifier processes ShipmentDispatched and issues RecordShipmentLog
"""

import logging

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Event,
    EventHandler,
    current_domain,
    handle,
)
from protean.exceptions import ObjectNotFoundError
from protean.fields import Identifier, String, Text

domain = Domain()
domain.config["event_processing"] = "sync"
domain.config["command_processing"] = "sync"

logger = logging.getLogger(__name__)


class DispatchShipment(Command, part_of="Shipment"):
    """A request to dispatch a shipment."""

    shipment_id: Identifier(required=True)


class RecordShipmentLog(Command, part_of="ShipmentLog"):
    """A request to record one log entry for a shipment."""

    log_id: Identifier(required=True)
    shipment_id: Identifier(required=True)
    message: Text(required=True)


class ShipmentDispatched(Event, part_of="Shipment"):
    """Raised when a shipment is dispatched."""

    shipment_id: Identifier(required=True)
    order_id: Identifier(required=True)
    carrier: String(required=True)


class Shipment(Aggregate):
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


class ShipmentLog(Aggregate):
    """A shipment's notification log, one entry per event that caused it."""

    log_id: Identifier(identifier=True, max_length=255)
    shipment_id: Identifier(required=True)
    message: Text(required=True)


class ShipmentCommandHandler(CommandHandler, part_of=Shipment):
    """Handles the commands that change a Shipment."""

    @handle(DispatchShipment)
    def dispatch_shipment(self, command: DispatchShipment):
        repo = current_domain.repository_for(Shipment)
        shipment = repo.get(command.shipment_id)
        shipment.dispatch()
        repo.add(shipment)


class ShipmentLogCommandHandler(CommandHandler, part_of=ShipmentLog):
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


class ShipmentNotifier(EventHandler, part_of=Shipment):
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


domain.init()


if __name__ == "__main__":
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
