from protean import Aggregate, Domain, ValueObject, invariant
from protean.fields import auto, field

domain = Domain(name="AddressValueObject")


# --8<-- [start:address]
from protean.exceptions import ValidationError


class Address(ValueObject):
    street: str
    city: str
    state: str
    postal_code: str
    country: str = field(max_length=2)

    @invariant.post
    def country_must_be_iso_code(self):
        if len(self.country) != 2 or not self.country.isalpha():
            raise ValidationError({"country": ["Country must be a 2-letter ISO code"]})


class Customer(Aggregate):
    customer_id: str = auto(identifier=True)
    name: str
    shipping_address: Address | None = None
    billing_address: Address | None = None


# --8<-- [end:address]


# --8<-- [start:usage]
def register_customer():
    customer = Customer(
        name="Jane Smith",
        shipping_address=Address(
            street="123 Main St",
            city="Springfield",
            state="IL",
            postal_code="62701",
            country="US",
        ),
        billing_address=Address(
            street="456 Oak Ave",
            city="Chicago",
            state="IL",
            postal_code="60601",
            country="US",
        ),
    )
    return customer


# --8<-- [end:usage]


domain.init()
