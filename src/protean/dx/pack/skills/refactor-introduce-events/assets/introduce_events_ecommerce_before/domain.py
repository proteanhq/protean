"""Change Order, Inventory and CustomerNotification in one command handler.

EcommerceOrderHandler breaks the transaction boundary: it changes three aggregates in
one unit of work, and it sends the notification itself.
"""

from protean import Aggregate, Command, CommandHandler, Domain, handle
from protean.fields import field

domain = Domain()


class Order(Aggregate):
    customer_id: str = field(max_length=36)
    product_id: str = field(max_length=36)
    quantity: int = field(min_value=1)
    status: str = field(max_length=20, default="DRAFT")

    def place(self) -> None:
        self.status = "PLACED"


class Inventory(Aggregate):
    product_id: str = field(identifier=True, max_length=36)
    available: int = 0

    def reduce(self, quantity: int) -> None:
        if self.available < quantity:
            raise ValueError("Insufficient stock")
        self.available -= quantity


class CustomerNotification(Aggregate):
    customer_id: str = field(identifier=True, max_length=36)
    last_message: str | None = field(max_length=500, default=None)

    def notify(self, message: str) -> None:
        self.last_message = message


class PlaceEcommerceOrder(Command, part_of="Order"):
    customer_id: str = field(max_length=36)
    product_id: str = field(max_length=36)
    quantity: int


class EcommerceOrderHandler(CommandHandler, part_of=Order):
    @handle(PlaceEcommerceOrder)
    def place_order(self, command: PlaceEcommerceOrder) -> None:
        order = Order(
            customer_id=command.customer_id,
            product_id=command.product_id,
            quantity=command.quantity,
        )
        order.place()
        domain.repository_for(Order).add(order)

        inventory = domain.repository_for(Inventory).get(command.product_id)
        inventory.reduce(command.quantity)
        domain.repository_for(Inventory).add(inventory)

        notification = domain.repository_for(CustomerNotification).get(
            command.customer_id
        )
        notification.notify(
            f"Order for {command.quantity}x {command.product_id} placed!"
        )
        domain.repository_for(CustomerNotification).add(notification)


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
            asynchronous=False,
        )
