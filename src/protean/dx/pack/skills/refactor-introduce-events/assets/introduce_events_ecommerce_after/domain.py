"""Coordinate Order, Inventory and CustomerNotification through an event and commands.

Placing an order raises EcommerceOrderPlaced. Two event handlers in Order's cluster turn
the event into a ReserveStock and a NotifyCustomer command. Each command handler
changes only its own aggregate. The version before events is in
introduce_events_ecommerce_before/domain.py.
"""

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
from protean.fields import Identifier, Integer, List, String

domain = Domain()

# Both run in-process, as in a test. EcommerceOrderPlaced reaches its handlers when
# the order's unit of work commits. Each command reaches its handler as soon as it is
# issued.
domain.config["event_processing"] = "sync"
domain.config["command_processing"] = "sync"


class EcommerceOrderPlaced(Event, part_of="Order"):
    order_id = Identifier(required=True)
    customer_id = String(required=True)
    product_id = String(required=True)
    quantity = Integer(required=True)


class Order(Aggregate):
    customer_id = String(required=True)
    product_id = String(required=True)
    quantity = Integer(required=True, min_value=1)
    status = String(default="DRAFT")

    def place(self) -> None:
        self.status = "PLACED"
        self.raise_(
            EcommerceOrderPlaced(
                order_id=self.id,
                customer_id=self.customer_id,
                product_id=self.product_id,
                quantity=self.quantity,
            )
        )


class Inventory(Aggregate):
    """The stock of one product.

    `reserved_order_ids` holds the orders whose stock is already reserved. The
    stock level alone cannot show whether an order was applied.
    """

    product_id = String(required=True, identifier=True)
    available = Integer(default=0)
    reserved_order_ids = List(content_type=String)

    def reserve(self, order_id: str, quantity: int) -> None:
        if self.available < quantity:
            raise ValueError("Insufficient stock")
        self.available -= quantity
        self.reserved_order_ids = [*self.reserved_order_ids, order_id]


class CustomerNotification(Aggregate):
    """The latest message sent to one customer.

    `notified_order_ids` holds the orders the customer was already told about.
    """

    customer_id = String(required=True, identifier=True)
    last_message = String()
    notified_order_ids = List(content_type=String)

    def notify(self, order_id: str, message: str) -> None:
        self.last_message = message
        self.notified_order_ids = [*self.notified_order_ids, order_id]


class PlaceEcommerceOrder(Command, part_of="Order"):
    customer_id = String(required=True)
    product_id = String(required=True)
    quantity = Integer(required=True)


class ReserveStock(Command, part_of="Inventory"):
    """A request to reserve stock for one placed order."""

    order_id = Identifier(required=True)
    product_id = String(required=True)
    quantity = Integer(required=True)


class NotifyCustomer(Command, part_of="CustomerNotification"):
    order_id = Identifier(required=True)
    customer_id = String(required=True)
    message = String(required=True)


class EcommerceOrderHandler(CommandHandler, part_of=Order):
    @handle(PlaceEcommerceOrder)
    def place_order(self, command: PlaceEcommerceOrder) -> None:
        order = Order(
            customer_id=command.customer_id,
            product_id=command.product_id,
            quantity=command.quantity,
        )
        order.place()
        current_domain.repository_for(Order).add(order)


class InventoryCommandHandler(CommandHandler, part_of=Inventory):
    @handle(ReserveStock)
    def reserve_stock(self, command: ReserveStock) -> None:
        repo = current_domain.repository_for(Inventory)
        inventory = repo.get(command.product_id)
        if command.order_id in inventory.reserved_order_ids:
            # Already applied. A redelivered event reissues ReserveStock, and
            # reserving again would take the stock down twice.
            return
        inventory.reserve(command.order_id, command.quantity)
        repo.add(inventory)


class NotificationCommandHandler(CommandHandler, part_of=CustomerNotification):
    @handle(NotifyCustomer)
    def notify_customer(self, command: NotifyCustomer) -> None:
        repo = current_domain.repository_for(CustomerNotification)
        notification = repo.get(command.customer_id)
        if command.order_id in notification.notified_order_ids:
            # Already applied. A late repeat of an older order's event would
            # otherwise overwrite the newer message.
            return
        notification.notify(command.order_id, command.message)
        repo.add(notification)


class InventoryOnOrderHandler(EventHandler, part_of=Order):
    """Asks Inventory to reserve stock for each placed order."""

    @handle(EcommerceOrderPlaced)
    def reserve_stock(self, event: EcommerceOrderPlaced) -> None:
        current_domain.process(
            ReserveStock(
                order_id=event.order_id,
                product_id=event.product_id,
                quantity=event.quantity,
            )
        )


class NotificationOnOrderHandler(EventHandler, part_of=Order):
    """Asks CustomerNotification to tell the customer about each placed order."""

    @handle(EcommerceOrderPlaced)
    def notify_customer(self, event: EcommerceOrderPlaced) -> None:
        current_domain.process(
            NotifyCustomer(
                order_id=event.order_id,
                customer_id=event.customer_id,
                message=f"Order for {event.quantity}x {event.product_id} placed!",
            )
        )


domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        domain.repository_for(Inventory).add(
            Inventory(product_id="WIDGET-01", available=100)
        )
        domain.repository_for(CustomerNotification).add(
            CustomerNotification(customer_id="CUST-001")
        )
        domain.process(
            PlaceEcommerceOrder(
                customer_id="CUST-001",
                product_id="WIDGET-01",
                quantity=5,
            ),
        )
