"""Share one Address value object between Customer and ShippingOrder.

Customer and ShippingOrder each hold one Address in place of five address fields.
The version before extraction is in extract_vo_address_before/domain.py.
"""

from protean import Aggregate, Domain, ValueObject, invariant
from protean.fields import field

domain = Domain()


class Address(ValueObject):
    """A physical mailing address."""

    street: str = field(max_length=200)
    city: str = field(max_length=100)
    state: str = field(max_length=50)
    zip_code: str = field(max_length=20)
    country: str = field(max_length=100, default="US")

    @invariant.post
    def zip_code_must_not_be_empty(self):
        if self.zip_code is not None and len(self.zip_code.strip()) == 0:
            from protean.exceptions import ValidationError

            raise ValidationError({"zip_code": ["Zip code cannot be empty"]})

    def format_oneline(self) -> str:
        return (
            f"{self.street}, {self.city}, {self.state} {self.zip_code}, {self.country}"
        )


class Customer(Aggregate):
    name: str = field(max_length=100)
    email: str = field(max_length=255)
    billing_address: Address | None = None


class ShippingOrder(Aggregate):
    customer_id: str = field(max_length=36)
    shipping_address: Address | None = None
    status: str = field(max_length=20, default="PENDING")


domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        address = Address(
            street="123 Main St",
            city="Springfield",
            state="IL",
            zip_code="62701",
        )
        customer = Customer(
            name="Jane Doe",
            email="jane@example.com",
            billing_address=address,
        )
        print(f"Customer: {customer.name}")
        print(f"Address: {customer.billing_address.format_oneline()}")
