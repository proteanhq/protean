"""Define an order domain with design problems for a domain audit to find.

Planted problems:

- business logic and validation in the handler
- amount and currency as plain fields, with no Money value object
- a handler that changes a second aggregate and raises no event

audit_sample_refactored/domain.py holds the fixed version.
"""

from decimal import Decimal

from protean import Aggregate, Command, CommandHandler, Domain, Entity, handle
from protean.fields import field

domain = Domain()


class LineItem(Entity, part_of="Order"):
    product_id: str = field(max_length=36)
    quantity: int = field(min_value=1)
    unit_price_amount: Decimal = field(precision=19, scale=4)
    unit_price_currency: str = field(max_length=3, default="USD")


class Order(Aggregate):
    customer_id: str = field(max_length=36)
    items: list[LineItem] = field(default_factory=list)
    total_amount: Decimal = field(precision=19, scale=4, default=Decimal(0))
    total_currency: str = field(max_length=3, default="USD")
    status: str = field(max_length=20, default="DRAFT")


class Inventory(Aggregate):
    product_id: str = field(identifier=True, max_length=36)
    quantity_available: int = 0


class PlaceOrder(Command, part_of="Order"):
    customer_id: str = field(max_length=36)
    product_id: str = field(max_length=36)
    quantity: int
    unit_price: Decimal = field(precision=19, scale=4)


class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place_order(self, command: PlaceOrder) -> None:
        if command.quantity <= 0:
            raise ValueError("Quantity must be positive")

        total = command.unit_price * command.quantity
        if total > 50000:
            raise ValueError("Order exceeds maximum allowed amount")

        order = Order(
            customer_id=command.customer_id,
            total_amount=total,
            total_currency="USD",
            status="PLACED",
        )
        order.items.append(
            LineItem(
                product_id=command.product_id,
                quantity=command.quantity,
                unit_price_amount=command.unit_price,
                unit_price_currency="USD",
            )
        )
        domain.repository_for(Order).add(order)

        inventory = domain.repository_for(Inventory).get(command.product_id)
        inventory.quantity_available -= command.quantity
        domain.repository_for(Inventory).add(inventory)


domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        domain.repository_for(Inventory).add(
            Inventory(product_id="PROD-001", quantity_available=10)
        )
        domain.process(
            PlaceOrder(
                customer_id="CUST-001",
                product_id="PROD-001",
                quantity=2,
                unit_price=29.99,
            ),
            asynchronous=False,
        )
