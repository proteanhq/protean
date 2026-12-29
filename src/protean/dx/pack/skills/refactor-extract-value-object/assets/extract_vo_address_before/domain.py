"""Repeat the same address fields on Customer and ShippingOrder, before extraction.

Customer formats the address by hand. ShippingOrder would need its own copy of that
code. extract_vo_address_after/domain.py shows the extraction.
"""

from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()


class Customer(Aggregate):
    name: str = field(max_length=100)
    email: str = field(max_length=255)
    billing_street: str | None = field(max_length=200, default=None)
    billing_city: str | None = field(max_length=100, default=None)
    billing_state: str | None = field(max_length=50, default=None)
    billing_zip_code: str | None = field(max_length=20, default=None)
    billing_country: str = field(max_length=100, default="US")

    @property
    def billing_address_label(self) -> str:
        return (
            f"{self.billing_street}, {self.billing_city}, "
            f"{self.billing_state} {self.billing_zip_code}"
        )


class ShippingOrder(Aggregate):
    customer_id: str = field(max_length=36)
    shipping_street: str | None = field(max_length=200, default=None)
    shipping_city: str | None = field(max_length=100, default=None)
    shipping_state: str | None = field(max_length=50, default=None)
    shipping_zip_code: str | None = field(max_length=20, default=None)
    shipping_country: str = field(max_length=100, default="US")
    status: str = field(max_length=20, default="PENDING")


domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        customer = Customer(
            name="Jane Doe",
            email="jane@example.com",
            billing_street="123 Main St",
            billing_city="Springfield",
            billing_state="IL",
            billing_zip_code="62701",
        )
        print(f"Customer: {customer.name}")
        # The demo does not print the address, because it is personal data.
