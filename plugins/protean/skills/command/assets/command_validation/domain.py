"""Reject invalid command data with field constraints.

Usage:
    command = RegisterUser(
        user_id="USER-001",
        email="alice@example.com",
        username="alice_smith",
        password="secureP@ss1",
    )
"""

from decimal import Decimal

from protean import Aggregate, Command, Domain
from protean.exceptions import ValidationError
from protean.fields import field

domain = Domain()


class User(Aggregate):
    """A registered user."""

    user_id: str
    email: str = field(max_length=254)


class Product(Aggregate):
    """A product for sale."""

    product_id: str


class RegisterUser(Command, part_of="User"):
    """A request to register a new user."""

    user_id: str
    email: str = field(max_length=254)
    username: str = field(max_length=50)
    password: str = field(max_length=255)
    age: int = 21


class UpdateProductPricing(Command, part_of="Product"):
    """A request to change a product's price and discount."""

    product_id: str
    new_price: Decimal = field(precision=19, scale=4, min_value=Decimal("0.01"))
    discount_percentage: float | None = field(
        min_value=0.0, max_value=100.0, default=None
    )
    reason: str | None = field(max_length=500, default=None)


class UpdateUserProfile(Command, part_of="User"):
    """A request to change a user's profile."""

    user_id: str
    display_name: str | None = field(max_length=100, default=None)
    bio: str | None = field(max_length=1000, default=None)
    age: int | None = field(min_value=0, max_value=150, default=None)


domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        register = RegisterUser(
            user_id="USER-001",
            email="alice@example.com",
            username="alice_smith",
            password="secureP@ss1",
        )

        print(f"Command: {register.__class__.__name__}")
        print(f"Email: {register.email}")
        print(f"Username: {register.username}")
        print(f"Age (default): {register.age}")

        try:
            RegisterUser(user_id="USER-002")
        except ValidationError as e:
            print(f"\nrequired validation: {type(e).__name__}")
            print(f"  Messages: {e.messages}")

        try:
            RegisterUser(
                user_id="USER-002",
                email="bob@example.com",
                username="x" * 51,
                password="secret",
            )
        except ValidationError as e:
            print(f"\nmax_length validation: {type(e).__name__}")
            print(f"  Messages: {e.messages}")

        try:
            RegisterUser(
                foo="bar",
                user_id="USER-003",
                email="charlie@example.com",
                username="charlie",
                password="secret",
            )
        except ValidationError as e:
            print(f"\nUnknown field validation: {type(e).__name__}")
            print(f"  Messages: {e.messages}")

        valid_pricing = UpdateProductPricing(
            product_id="PROD-001",
            new_price=29.99,
            discount_percentage=15.0,
            reason="Seasonal sale",
        )

        print(f"\nCommand: {valid_pricing.__class__.__name__}")
        print(f"New Price: {valid_pricing.new_price}")
        print(f"Discount: {valid_pricing.discount_percentage}%")
