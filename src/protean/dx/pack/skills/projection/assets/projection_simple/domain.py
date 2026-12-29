"""Define projections for product stock and user profiles.

Usage:
    inventory = ProductInventory(
        product_id="PROD-001", name="Laptop",
        price=999.99, stock_quantity=50,
    )
"""

from datetime import datetime
from decimal import Decimal

from protean import Domain, Projection
from protean.fields import field

domain = Domain()


class ProductInventory(Projection):
    """A read model of a product's stock."""

    product_id: str = field(identifier=True, max_length=36)
    name: str = field(max_length=100)
    description: str | None = None
    price: Decimal = field(precision=19, scale=4)
    stock_quantity: int = 0
    last_updated: datetime | None = None


class UserProfile(Projection):
    """A user's public profile."""

    user_id: str = field(identifier=True, max_length=36)
    first_name: str = field(max_length=50)
    last_name: str | None = field(max_length=50, default=None)
    email: str = field(max_length=254)
    age: int = 0


domain.init()


if __name__ == "__main__":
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
