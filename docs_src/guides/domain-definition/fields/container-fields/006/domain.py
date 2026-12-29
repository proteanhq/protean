from protean import Aggregate, Domain, ValueObject

domain = Domain(name="Customers")


# --8<-- [start:dict_of_value_objects]
from protean.fields import field


class Address(ValueObject):
    street: str | None = field(max_length=100, default=None)
    city: str | None = field(max_length=25, default=None)


class Customer(Aggregate):
    name: str | None = field(max_length=50, default=None)
    # {"home": Address(...), ...}
    addresses: dict[str, Address] = field(default_factory=dict)


# --8<-- [end:dict_of_value_objects]

domain.init()
