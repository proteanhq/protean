"""Share fields between commands through abstract base commands.

Usage:
    command = CreateProduct(
        entity_id="PROD-001",
        name="Widget",
        price=9.99,
        category="electronics"
    )
    # entity_id is inherited from AbstractEntityCommand
"""

from decimal import Decimal

from protean import Aggregate, Command, Domain
from protean.fields import field

domain = Domain()


class Product(Aggregate):
    """A product for sale."""

    product_id: str


class Customer(Aggregate):
    """A customer."""

    customer_id: str


class AbstractEntityCommand(Command, abstract=True):
    """A request about one entity."""

    entity_id: str
    reason: str | None = field(max_length=500, default=None)


class CreateProduct(AbstractEntityCommand, Command, part_of="Product"):
    """A request to create a new product."""

    name: str = field(max_length=200)
    price: Decimal = field(precision=19, scale=4)
    category: str | None = field(max_length=100, default=None)


class UpdateProduct(AbstractEntityCommand, Command, part_of="Product"):
    """A request to change a product's name or price."""

    name: str | None = field(max_length=200, default=None)
    price: Decimal | None = field(precision=19, scale=4, default=None)


class AbstractAuditedCommand(Command, abstract=True):
    """A request that records who made it."""

    performed_by: str = field(max_length=100)


class AbstractCustomerCommand(AbstractAuditedCommand, Command, abstract=True):
    """A recorded request about one customer."""

    customer_id: str


class DeactivateCustomer(AbstractCustomerCommand, Command, part_of="Customer"):
    """A request to deactivate a customer."""

    deactivation_reason: str = field(max_length=500)


domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        create = CreateProduct(
            entity_id="PROD-001",
            name="Wireless Mouse",
            price=29.99,
            category="electronics",
            reason="New product launch",
        )

        print(f"Command: {create.__class__.__name__}")
        print(f"Entity ID (inherited): {create.entity_id}")
        print(f"Reason (inherited): {create.reason}")
        print(f"Name (own): {create.name}")
        print(f"Price (own): {create.price}")
        print(f"Category (own): {create.category}")

        update = UpdateProduct(
            entity_id="PROD-001",
            name="Wireless Mouse Pro",
            price=39.99,
            reason="Product upgrade",
        )

        print(f"\nCommand: {update.__class__.__name__}")
        print(f"Entity ID (inherited): {update.entity_id}")
        print(f"Name: {update.name}")

        deactivate = DeactivateCustomer(
            performed_by="admin@example.com",
            customer_id="CUST-999",
            deactivation_reason="Account inactive for 2 years",
        )

        print(f"\nCommand: {deactivate.__class__.__name__}")
        print(
            f"Performed By (inherited from AbstractAuditedCommand): {deactivate.performed_by}"
        )
        print(
            f"Customer ID (inherited from AbstractCustomerCommand): {deactivate.customer_id}"
        )
        print(f"Deactivation Reason (own): {deactivate.deactivation_reason}")
