"""Hold a value object field in a projection, passed and read as one object.

The sibling folders show the fields a projection rejects.

Usage:
    python domain.py
"""

from decimal import Decimal

from protean import Domain, Projection, ValueObject
from protean.fields import field

domain = Domain()


class Email(ValueObject):
    """An email address."""

    address: str = field(max_length=500)


class UserView(Projection):
    """A read model of a user."""

    user_id: str = field(identifier=True, max_length=36)
    name: str = field(max_length=100)
    email: Email | None = None
    role_name: str | None = field(max_length=50, default=None)
    age: int = 0


class OrderView(Projection):
    """A read model of an order."""

    order_id: str = field(identifier=True, max_length=36)
    customer_name: str | None = field(max_length=100, default=None)
    customer_email: str | None = field(max_length=200, default=None)
    item_count: int = 0
    total_amount: Decimal = field(precision=19, scale=4, default=Decimal(0))
    shipping_city: str | None = field(max_length=100, default=None)
    shipping_zip: str | None = field(max_length=20, default=None)


domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        view = UserView(
            user_id="U-1",
            name="Ada",
            email=Email(address="ada@example.com"),
        )
        print(f"ValueObject allowed in projections: {view.email.address}")
