# --8<-- [start:after]
from protean import Aggregate, Domain, ValueObject
from protean.fields import field

domain = Domain(name="Shop")


class Address(ValueObject):
    street: str = field(max_length=100)
    city: str = field(max_length=50)


class Order(Aggregate):
    billing_address: Address
    shipping_address: Address | None = None
    stops: list[Address] = field(default_factory=list)
    depots: list[Address] = field(default_factory=list)
    address_book: dict[str, Address] = field(default_factory=dict)


# --8<-- [end:after]

domain.init()
