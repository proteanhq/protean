from protean import Aggregate, Domain, ValueObject
from protean.fields import field

domain = Domain(name="Customers")


# --8<-- [start:aggregate]
class Address(ValueObject):
    street: str | None = field(max_length=200, default=None)
    city: str | None = field(max_length=100, default=None)
    zip_code: str | None = field(max_length=10, default=None)


class Customer(Aggregate):
    name: str | None = field(max_length=100, default=None)
    billing_address: Address | None = None


# --8<-- [end:aggregate]

domain.init()
