"""Place an order through a command handler with one @handle method.

Usage:
    command = PlaceOrder(
        order_id="ORD-001",
        customer_id="CUST-123",
        total_amount=99.99,
    )
    domain.process(command, asynchronous=False)
"""

from datetime import UTC, datetime
from decimal import Decimal

from protean import Aggregate, Command, CommandHandler, Domain, handle
from protean.fields import auto, field

domain = Domain()


class Order(Aggregate):
    """A customer's order."""

    order_id: str = auto(identifier=True)
    customer_id: str = field(max_length=36)
    total_amount: Decimal | None = field(precision=19, scale=4, default=None)
    status: str = field(max_length=20, default="draft")
    placed_at: datetime | None = None

    def place(self, total_amount: Decimal):
        self.total_amount = total_amount
        self.status = "placed"
        self.placed_at = datetime.now(UTC)


class PlaceOrder(Command, part_of="Order"):
    """A request to place a new order."""

    order_id: str
    customer_id: str = field(max_length=36)
    total_amount: Decimal = field(precision=19, scale=4)


class OrderCommandHandler(CommandHandler, part_of=Order):
    """Handles the commands that change an Order."""

    @handle(PlaceOrder)
    def handle_place_order(self, command: PlaceOrder):
        order = Order(
            order_id=command.order_id,
            customer_id=command.customer_id,
        )
        order.place(total_amount=command.total_amount)

        domain.repository_for(Order).add(order)

        return order.order_id


domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        place_order_cmd = PlaceOrder(
            order_id="ORD-12345",
            customer_id="CUST-67890",
            total_amount=149.99,
        )

        print(f"Command: {place_order_cmd.__class__.__name__}")
        print(f"Order ID: {place_order_cmd.order_id}")
        print(f"Payload: {place_order_cmd.payload}")

        result = domain.process(place_order_cmd, asynchronous=False)
        print(f"\nPlaceOrder command processed. Result: {result}")
