"""Track and announce a Shipment's dispatch and delivery events with two handlers."""

from datetime import UTC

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
from protean.fields import DateTime, Identifier, String

domain = Domain()

# Sync processing runs the events and the command in this process. The shipment's
# unit of work delivers each event on commit. ``current_domain.process`` runs the
# SendNotification handler immediately.
domain.config["event_processing"] = "sync"
domain.config["command_processing"] = "sync"


class ShipmentDispatched(Event, part_of="Shipment"):
    """A shipment was dispatched for delivery."""

    shipment_id: Identifier(required=True)
    order_id: Identifier(required=True)
    carrier: String(required=True)


class ShipmentDelivered(Event, part_of="Shipment"):
    """A shipment was delivered."""

    shipment_id: Identifier(required=True)
    order_id: Identifier(required=True)
    delivered_at: DateTime(required=True)


class Shipment(Aggregate):
    """A package on its way to the customer."""

    shipment_id: Identifier(identifier=True)
    order_id: Identifier(required=True)
    carrier: String(required=True)
    status: String(default="created")
    tracking_info: String()
    delivered_at: DateTime()

    def dispatch(self):
        if self.status != "created":
            raise ValueError(f"Cannot dispatch shipment in '{self.status}' status")
        self.status = "dispatched"

        self.raise_(
            ShipmentDispatched(
                shipment_id=self.shipment_id,
                order_id=self.order_id,
                carrier=self.carrier,
            )
        )

    def deliver(self, delivered_at):
        if self.status != "dispatched":
            raise ValueError(f"Cannot deliver shipment in '{self.status}' status")
        self.status = "delivered"
        self.delivered_at = delivered_at

        self.raise_(
            ShipmentDelivered(
                shipment_id=self.shipment_id,
                order_id=self.order_id,
                delivered_at=delivered_at,
            )
        )


class ShipmentEventHandler(EventHandler, part_of=Shipment):
    """Updates the tracking info when a shipment is dispatched or delivered."""

    @handle(ShipmentDispatched)
    def on_dispatched(self, event: ShipmentDispatched):
        repo = domain.repository_for(Shipment)
        shipment = repo.get(event.shipment_id)
        if shipment.status != "dispatched":
            # A repeat of ShipmentDispatched can arrive after delivery. This method
            # would then reset the tracking info.
            return
        shipment.tracking_info = f"TRACK-{event.carrier}-{event.shipment_id}"
        repo.add(shipment)

    @handle(ShipmentDelivered)
    def on_delivered(self, event: ShipmentDelivered):
        repo = domain.repository_for(Shipment)
        shipment = repo.get(event.shipment_id)
        tracking_info = f"DELIVERED-{event.shipment_id}"
        if shipment.tracking_info == tracking_info:
            # Already applied, so a repeat does not save the shipment again.
            return
        shipment.tracking_info = tracking_info
        repo.add(shipment)


class Notification(Aggregate):
    """An alert shown to a user."""

    notification_id: Identifier(identifier=True, max_length=255)
    recipient: String(required=True)
    message: String(required=True)
    notification_type: String(required=True)


class SendNotification(Command, part_of="Notification"):
    """Send one alert about a shipment."""

    notification_id: Identifier(required=True)
    recipient: String(required=True)
    message: String(required=True)
    notification_type: String(required=True)


class NotificationCommandHandler(CommandHandler, part_of=Notification):
    """Handles the commands that create a Notification."""

    @handle(SendNotification)
    def send_notification(self, command: SendNotification):
        repo = current_domain.repository_for(Notification)
        try:
            repo.get(command.notification_id)
        except ObjectNotFoundError:
            repo.add(
                Notification(
                    notification_id=command.notification_id,
                    recipient=command.recipient,
                    message=command.message,
                    notification_type=command.notification_type,
                )
            )
        else:
            # Already sent. The handler skips a redelivered event, so the user gets
            # one alert.
            return


class ShipmentNotifier(EventHandler, part_of=Shipment):
    """Sends an alert for each shipment event."""

    @handle(ShipmentDispatched)
    def on_dispatched(self, event: ShipmentDispatched):
        current_domain.process(
            SendNotification(
                notification_id=f"{event.shipment_id}:dispatch",
                recipient=event.order_id,
                message=f"Shipment {event.shipment_id} dispatched via {event.carrier}",
                notification_type="dispatch",
            )
        )

    @handle(ShipmentDelivered)
    def on_delivered(self, event: ShipmentDelivered):
        current_domain.process(
            SendNotification(
                notification_id=f"{event.shipment_id}:delivery",
                recipient=event.order_id,
                message=f"Shipment {event.shipment_id} delivered",
                notification_type="delivery",
            )
        )


domain.init()


if __name__ == "__main__":
    from datetime import datetime

    with domain.domain_context():
        shipment = Shipment(
            shipment_id="SHIP-001",
            order_id="ORD-001",
            carrier="FedEx",
        )
        shipment.dispatch()
        domain.repository_for(Shipment).add(shipment)

        updated = domain.repository_for(Shipment).get("SHIP-001")
        print(f"After dispatch: {updated.tracking_info}")

        now = datetime.now(UTC)
        updated.deliver(delivered_at=now)
        domain.repository_for(Shipment).add(updated)

        final = domain.repository_for(Shipment).get("SHIP-001")
        print(f"After delivery: {final.tracking_info}")
