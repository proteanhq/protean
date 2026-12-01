"""Coordinate Order, Inventory and CustomerNotification through an event and commands.

Placing an order raises EcommerceOrderPlaced. Two event handlers in Order's cluster turn
the event into a ReserveStock and a NotifyCustomer command. Each command handler
changes only its own aggregate. The version before events is in
introduce_events_ecommerce_before.py.
"""

from protean import Domain, current_domain, handle
from protean.fields import Identifier, Integer, List, String

domain = Domain()

# Both run in-process, as in a test. EcommerceOrderPlaced reaches its handlers when
# the order's unit of work commits. Each command reaches its handler as soon as it is
# issued.
domain.config["event_processing"] = "sync"
domain.config["command_processing"] = "sync"


@domain.event(part_of="Order")
class EcommerceOrderPlaced:
    order_id = Identifier(required=True)
    customer_id = String(required=True)
    product_id = String(required=True)
    quantity = Integer(required=True)


@domain.aggregate
class Order:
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


@domain.aggregate
class Inventory:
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


@domain.aggregate
class CustomerNotification:
    """The latest message sent to one customer.

    `notified_order_ids` holds the orders the customer was already told about.
    """

    customer_id = String(required=True, identifier=True)
    last_message = String()
    notified_order_ids = List(content_type=String)

    def notify(self, order_id: str, message: str) -> None:
        self.last_message = message
        self.notified_order_ids = [*self.notified_order_ids, order_id]


@domain.command(part_of="Order")
class PlaceEcommerceOrder:
    customer_id = String(required=True)
    product_id = String(required=True)
    quantity = Integer(required=True)


@domain.command(part_of="Inventory")
class ReserveStock:
    """A request to reserve stock for one placed order."""

    order_id = Identifier(required=True)
    product_id = String(required=True)
    quantity = Integer(required=True)


@domain.command(part_of="CustomerNotification")
class NotifyCustomer:
    order_id = Identifier(required=True)
    customer_id = String(required=True)
    message = String(required=True)


@domain.command_handler(part_of=Order)
class EcommerceOrderHandler:
    @handle(PlaceEcommerceOrder)
    def place_order(self, command: PlaceEcommerceOrder) -> None:
        order = Order(
            customer_id=command.customer_id,
            product_id=command.product_id,
            quantity=command.quantity,
        )
        order.place()
        current_domain.repository_for(Order).add(order)


@domain.command_handler(part_of=Inventory)
class InventoryCommandHandler:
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


@domain.command_handler(part_of=CustomerNotification)
class NotificationCommandHandler:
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


@domain.event_handler(part_of=Order)
class InventoryOnOrderHandler:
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


@domain.event_handler(part_of=Order)
class NotificationOnOrderHandler:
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


if __name__ == "__main__":
    domain.init(traverse=False)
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
