"""Define projections for product stock and user profiles.

Usage:
    inventory = ProductInventory(
        product_id="PROD-001", name="Laptop",
        price=999.99, stock_quantity=50,
    )
"""

from protean import Domain
from protean.fields import DateTime, Decimal, Float, Identifier, Integer, String, Text

domain = Domain()


@domain.projection
class ProductInventory:
    """A read model of a product's stock."""

    product_id: Identifier(identifier=True, required=True)
    name: String(max_length=100, required=True)
    description: Text()
    price: Decimal(precision=19, scale=4, required=True)
    stock_quantity: Integer(default=0)
    last_updated: DateTime()


@domain.projection
class UserProfile:
    """A user's public profile."""

    user_id: Identifier(identifier=True, required=True)
    first_name: String(max_length=50, required=True)
    last_name: String(max_length=50)
    email: String(required=True)
    age: Integer(default=0)


if __name__ == "__main__":
    domain.init(traverse=False)

    with domain.domain_context():
        inventory = ProductInventory(
            product_id="PROD-001",
            name="Laptop",
            description="High-performance laptop",
            price=999.99,
            stock_quantity=50,
        )

        print(f"Product: {inventory.name}")
        print(f"ID: {inventory.product_id}")
        print(f"Dict: {inventory.to_dict()}")
        print(f"State is new: {inventory.state_.is_new}")

        inventory2 = ProductInventory(
            product_id="PROD-001",
            name="Different Name",
            price=0.0,
        )
        print(f"Same identity: {inventory == inventory2}")  # Prints True.

        inventory3 = ProductInventory(
            product_id="PROD-002",
            name="Laptop",
            price=999.99,
        )
        print(f"Different identity: {inventory == inventory3}")  # Prints False.
        print("Simple projection working correctly!")
