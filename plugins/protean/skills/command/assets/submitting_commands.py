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
from decimal import Decimal as D

from protean import Domain, handle
from protean.fields import DateTime, Decimal, Identifier, String

domain = Domain()


@domain.aggregate
class Order:
    """A customer's order."""

    order_id: Identifier(identifier=True)
    customer_id: String(required=True)
    total_amount: Decimal(precision=19, scale=4)
    status: String(default="draft")
    placed_at: DateTime()

    def place(self, total_amount: D):
        self.total_amount = total_amount
        self.status = "placed"
        self.placed_at = datetime.now(UTC)


@domain.aggregate
class Shipment:
    """A shipment for an order."""

    shipment_id: Identifier(identifier=True)
    order_id: String(required=True)
    status: String(default="pending")


@domain.command(part_of="Order")
class PlaceOrder:
    """A request to place an order."""

    order_id: Identifier(required=True)
    customer_id: String(required=True)
    total_amount: Decimal(precision=19, scale=4, required=True)


@domain.command(part_of="Shipment")
class CreateShipment:
    """A request to create a shipment for an order."""

    shipment_id: Identifier(required=True)
    order_id: String(required=True)


@domain.command_handler(part_of=Order)
class OrderCommandHandler:
    """Handles the commands that change an Order."""

    @handle(PlaceOrder)
    def handle_place_order(self, command: PlaceOrder):
        order = Order(
            order_id=command.order_id,
            customer_id=command.customer_id,
        )
        order.place(total_amount=command.total_amount)
        domain.repository_for(Order).add(order)


@domain.command_handler(part_of=Shipment)
class ShipmentCommandHandler:
    """Handles the commands that change a Shipment."""

    @handle(CreateShipment)
    def handle_create_shipment(self, command: CreateShipment):
        shipment = Shipment(
            shipment_id=command.shipment_id,
            order_id=command.order_id,
        )
        domain.repository_for(Shipment).add(shipment)


if __name__ == "__main__":
    domain.init(traverse=False)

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
