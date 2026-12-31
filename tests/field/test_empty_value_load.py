from protean import Aggregate, ValueObject
from protean.fields import field


class Address(ValueObject, part_of="Customer"):
    street: str | None = None


class Customer(Aggregate):
    address: Address | None = None
    addresses: list[Address] = field(default_factory=list)


def test_from_dict_builds_a_value_object_from_an_empty_dict(test_domain):
    test_domain.register(Customer)
    test_domain.register(Address)
    test_domain.init(traverse=False)

    customer = Customer.from_dict({"address": {}})

    assert customer.address == Address(street=None)
