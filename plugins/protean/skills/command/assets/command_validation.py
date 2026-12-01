"""Reject invalid command data with field constraints.

Usage:
    command = RegisterUser(
        user_id="USER-001",
        email="alice@example.com",
        username="alice_smith",
        password="secureP@ss1",
    )
"""

from protean import Domain
from protean.exceptions import ValidationError
from protean.fields import Decimal, Float, Identifier, Integer, String

domain = Domain()


@domain.aggregate
class User:
    """A registered user."""

    user_id: Identifier(required=True)
    email: String(required=True)


@domain.aggregate
class Product:
    """A product for sale."""

    product_id: Identifier(required=True)


@domain.command(part_of="User")
class RegisterUser:
    """A request to register a new user."""

    user_id: Identifier(required=True)
    email: String(required=True, max_length=250)
    username: String(required=True, max_length=50)
    password: String(required=True, max_length=255)
    age: Integer(default=21)


@domain.command(part_of="Product")
class UpdateProductPricing:
    """A request to change a product's price and discount."""

    product_id: Identifier(required=True)
    new_price: Decimal(precision=19, scale=4, required=True, min_value=0.01)
    discount_percentage: Float(min_value=0.0, max_value=100.0)
    reason: String(max_length=500)


@domain.command(part_of="User")
class UpdateUserProfile:
    """A request to change a user's profile."""

    user_id: Identifier(required=True)
    display_name: String(max_length=100)
    bio: String(max_length=1000)
    age: Integer(min_value=0, max_value=150)


if __name__ == "__main__":
    domain.init(traverse=False)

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
