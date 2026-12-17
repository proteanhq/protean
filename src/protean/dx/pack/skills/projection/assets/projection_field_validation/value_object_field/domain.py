"""Hold a value object field in a projection, which flattens it into shadow fields.

The sibling folders show the fields a projection rejects.

Usage:
    python domain.py
"""

from protean import Domain, Projection, ValueObject
from protean.fields import Decimal, Identifier, Integer, String
from protean.fields import ValueObject as ValueObjectField

domain = Domain()


class Email(ValueObject):
    """An email address."""

    address: String(required=True)


class UserView(Projection):
    """A read model of a user."""

    user_id: Identifier(identifier=True, required=True)
    name: String(max_length=100, required=True)
    email = ValueObjectField(Email)
    role_name: String(max_length=50)
    age: Integer(default=0)


class OrderView(Projection):
    """A read model of an order."""

    order_id: Identifier(identifier=True, required=True)
    customer_name: String(max_length=100)
    customer_email: String(max_length=200)
    item_count: Integer(default=0)
    total_amount: Decimal(precision=19, scale=4, default=0)
    shipping_city: String(max_length=100)
    shipping_zip: String(max_length=20)


domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        view = UserView(
            user_id="U-1",
            name="Ada",
            email=Email(address="ada@example.com"),
        )
        print(f"ValueObject allowed in projections: {view.email.address}")
