"""Compose value objects inside other value objects.

Usage:
    python value_object_nested/domain.py
"""

from decimal import Decimal as D

from protean import Aggregate, Domain, ValueObject, invariant
from protean.exceptions import ValidationError
from protean.fields import Decimal, Float, String
from protean.fields import ValueObject as ValueObjectField

domain = Domain()


class Coordinates(ValueObject):
    """A point on Earth."""

    latitude: Float(required=True, min_value=-90.0, max_value=90.0)
    longitude: Float(required=True, min_value=-180.0, max_value=180.0)

    @property
    def as_text(self) -> str:
        return f"{self.latitude}, {self.longitude}"


class Address(ValueObject):
    """Where a customer or a store is located."""

    street: String(required=True, max_length=100)
    city: String(required=True, max_length=50)
    state: String(required=True, max_length=50)
    postal_code: String(required=True, max_length=20)
    country: String(required=True, max_length=50)
    coordinates = ValueObjectField(Coordinates)

    @property
    def full_address(self) -> str:
        return f"{self.street}, {self.city}, {self.state} {self.postal_code}, {self.country}"


class ContactInfo(ValueObject):
    """Contact information containing nested Email and Phone."""

    email: String(required=True, max_length=254)
    phone: String(required=True, max_length=20)
    address = ValueObjectField(Address)


class Money(ValueObject):
    """An amount of money in one currency."""

    currency: String(max_length=3, required=True)
    amount: Decimal(precision=19, scale=4, required=True)

    def add(self, other: "Money") -> "Money":
        if self.currency != other.currency:
            raise ValueError(
                f"Cannot add different currencies: {self.currency} and {other.currency}"
            )
        return Money(currency=self.currency, amount=self.amount + other.amount)


class PriceWithTax(ValueObject):
    """A price split into its base amount and its tax."""

    base_price = ValueObjectField(Money, required=True)
    tax_amount = ValueObjectField(Money, required=True)

    @property
    def total(self) -> "Money":
        return self.base_price.add(self.tax_amount)

    @invariant.post
    def same_currency(self):
        if self.base_price.currency != self.tax_amount.currency:
            raise ValidationError(
                {"price": ["Base price and tax must be in same currency"]}
            )


class Customer(Aggregate):
    """A person who buys from the store."""

    name: String(required=True, max_length=100)
    email: String(required=True, max_length=254)
    shipping_address = ValueObjectField(Address)


class Store(Aggregate):
    """A shop at a physical location."""

    store_name: String(required=True, max_length=100)
    address = ValueObjectField(Address, required=True)


domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        coords = Coordinates(latitude=40.7128, longitude=-74.0060)
        print(f"Coordinates: {coords.as_text}")

        address = Address(
            street="123 Broadway",
            city="New York",
            state="NY",
            postal_code="10012",
            country="USA",
            coordinates=coords,
        )
        print(f"\nAddress: {address.full_address}")
        print(f"Location: {address.coordinates.as_text}")

        try:
            Address(
                street="456 Market Street",
                city="San Francisco",
                state="CA",
                postal_code="94102",
                country="USA",
                coordinates_latitude=37.7749,
                coordinates_longitude=-122.4194,
            )
            print("Should have failed!")
        except ValidationError as e:
            print(f"\nFlattened attributes rejected: {sorted(e.messages)}")

        address2 = Address(
            street="456 Market Street",
            city="San Francisco",
            state="CA",
            postal_code="94102",
            country="USA",
            coordinates=Coordinates(latitude=37.7749, longitude=-122.4194),
        )
        print(f"Address 2: {address2.full_address}")
        print(f"Location 2: {address2.coordinates.as_text}")

        contact = ContactInfo(
            email="john@example.com", phone="+1-555-0123", address=address
        )
        print(f"\nContact: {contact.email}, {contact.phone}")
        print(f"Contact address: {contact.address.full_address}")

        usd_base = Money(currency="USD", amount=D("100.00"))
        usd_tax = Money(currency="USD", amount=D("8.75"))

        price_breakdown = PriceWithTax(base_price=usd_base, tax_amount=usd_tax)
        print("\nPrice breakdown:")
        print(
            f"  Base: {price_breakdown.base_price.currency} {price_breakdown.base_price.amount}"
        )
        print(
            f"  Tax: {price_breakdown.tax_amount.currency} {price_breakdown.tax_amount.amount}"
        )
        print(
            f"  Total: {price_breakdown.total.currency} {price_breakdown.total.amount}"
        )

        store = Store(
            store_name="Downtown Electronics",
            address=Address(
                street="789 Main St",
                city="Boston",
                state="MA",
                postal_code="02101",
                country="USA",
                coordinates=Coordinates(latitude=42.3601, longitude=-71.0589),
            ),
        )
        print(f"\nStore: {store.store_name}")
        print(f"Address: {store.address.full_address}")
        print(f"Coordinates: {store.address.coordinates.as_text}")

        print("\n--- Testing immutability ---")
        try:
            address.coordinates.latitude = 50.0
        except Exception as e:
            print(f"Nested value object is also immutable: {type(e).__name__}")

        store.address = Address(
            street="999 New Street",
            city="Boston",
            state="MA",
            postal_code="02102",
            country="USA",
            coordinates=Coordinates(latitude=42.3601, longitude=-71.0589),
        )
        print(f"Updated store address: {store.address.street}")
