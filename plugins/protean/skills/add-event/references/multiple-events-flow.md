# Multiple Events Flow

An aggregate that raises different events from different lifecycle methods, with multiple handlers reacting to different events. Examples: a shipment (dispatched, delivered), an order (placed, paid, shipped), an account (registered, activated, suspended).

## Walkthrough

### Multiple Events on One Aggregate

```python
from datetime import datetime


class ShipmentDispatched(Event, part_of="Shipment"):
    shipment_id: str
    order_id: str
    carrier: str = field(max_length=50)

class ShipmentDelivered(Event, part_of="Shipment"):
    shipment_id: str
    order_id: str
    delivered_at: datetime
```

The `Shipment` aggregate raises these events from its lifecycle methods:

```python
class Shipment(Aggregate):
    shipment_id: str = auto(identifier=True)
    order_id: str
    carrier: str = field(max_length=50)
    status: str = field(max_length=20, default="created")
    tracking_info: str | None = field(max_length=200, default=None)
    delivered_at: datetime | None = None

    def dispatch(self):
        if self.status != "created":
            raise ValueError(f"Cannot dispatch shipment in '{self.status}' status")
        self.status = "dispatched"
        self.raise_(ShipmentDispatched(
            shipment_id=self.shipment_id,
            order_id=self.order_id,
            carrier=self.carrier,
        ))

    def deliver(self, delivered_at):
        if self.status != "dispatched":
            raise ValueError(f"Cannot deliver shipment in '{self.status}' status")
        self.status = "delivered"
        self.delivered_at = delivered_at
        self.raise_(ShipmentDelivered(
            shipment_id=self.shipment_id,
            order_id=self.order_id,
            delivered_at=delivered_at,
        ))
```

### Same-Aggregate Handler with Multiple @handle Methods

```python
class ShipmentEventHandler(EventHandler, part_of=Shipment):
    @handle(ShipmentDispatched)
    def on_dispatched(self, event):
        # Generate tracking info
        ...

    @handle(ShipmentDelivered)
    def on_delivered(self, event):
        # Update tracking to delivered
        ...
```

### Multiple Handlers for the Same Event

The notification handler belongs to a separate `Notification` aggregate:

```python
class Notification(Aggregate):
    notification_id: str = auto(identifier=True, max_length=255)
    recipient: str = field(max_length=100)
    message: str = field(max_length=500)
    notification_type: str = field(max_length=50)
```

```python
# Handler 1: Same-aggregate (tracking)
class ShipmentEventHandler(EventHandler, part_of=Shipment):
    @handle(ShipmentDispatched)
    def on_dispatched(self, event): ...

# Handler 2: Cross-aggregate (notifications), still in Shipment's cluster
class ShipmentNotifier(EventHandler, part_of=Shipment):
    @handle(ShipmentDispatched)
    def on_dispatched(self, event):
        current_domain.process(
            SendNotification(
                notification_id=f"{event.shipment_id}:dispatch",
                recipient=event.order_id,
                message=f"Shipment {event.shipment_id} dispatched",
                notification_type="dispatch",
            )
        )
```

- Both `ShipmentEventHandler` and `ShipmentNotifier` process `ShipmentDispatched`
- Each handler runs independently in its own UnitOfWork
- `ShipmentNotifier` sits in Shipment's cluster because it reacts to Shipment's events. `SendNotification` is `part_of="Notification"`, and Notification's command handler does the write
- Events are delivered at least once, so `notification_id` is built from the shipment id and the event type. Notification's command handler adds the alert only when `repository.get` raises `ObjectNotFoundError`

## File organization

```
src/myapp/shipment/
├── shipment.py                  # Aggregate with dispatch(), deliver()
├── shipment_dispatched.py       # ShipmentDispatched event + ShipmentEventHandler
├── shipment_delivered.py        # ShipmentDelivered event (handler in dispatched file)
├── handle_shipment_events.py    # ShipmentNotifier (issues SendNotification)
└── ...

src/myapp/notification/
├── notification.py              # Notification aggregate
└── send_notification.py         # SendNotification command + its command handler
```

## Testing

When testing multiple events:
1. Test each aggregate method independently (verify event is raised)
2. Test each handler method independently
3. Test the full lifecycle (create → dispatch → deliver) end-to-end
4. Verify both handlers fire: tracking info changes and one notification exists per event

## Related
- [Same-aggregate event flow](./same-aggregate-flow.md): Single event, same-aggregate handler
- [Cross-aggregate event flow](./cross-aggregate-flow.md): Event triggers side effect in another aggregate
- [event skill](../../event/SKILL.md): Event definition reference
- [event-handler skill](../../event-handler/SKILL.md): Handler reference
