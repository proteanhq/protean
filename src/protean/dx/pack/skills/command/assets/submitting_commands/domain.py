"""Submit commands to their handlers with domain.process().

Usage:
    command = PlaceOrder(
        order_id="ORD-001",
        customer_id="CUST-123",
        total_amount=99.99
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


class Shipment(Aggregate):
    """A shipment for an order."""

    shipment_id: str = auto(identifier=True)
    order_id: str = field(max_length=36)
    status: str = field(max_length=20, default="pending")


class PlaceOrder(Command, part_of="Order"):
    """A request to place an order."""

    order_id: str
    customer_id: str = field(max_length=36)
    total_amount: Decimal = field(precision=19, scale=4)


class CreateShipment(Command, part_of="Shipment"):
    """A request to create a shipment for an order."""

    shipment_id: str
    order_id: str = field(max_length=36)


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


class ShipmentCommandHandler(CommandHandler, part_of=Shipment):
    """Handles the commands that change a Shipment."""

    @handle(CreateShipment)
    def handle_create_shipment(self, command: CreateShipment):
        shipment = Shipment(
            shipment_id=command.shipment_id,
            order_id=command.order_id,
        )
        domain.repository_for(Shipment).add(shipment)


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

        domain.process(place_order_cmd, asynchronous=False)
        print("\nPlaceOrder command processed synchronously")

        create_shipment_cmd = CreateShipment(
            shipment_id="SHIP-001",
            order_id="ORD-12345",
        )

        domain.process(create_shipment_cmd, asynchronous=False)
        print("CreateShipment command processed synchronously")
