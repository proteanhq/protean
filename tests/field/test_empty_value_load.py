import pytest

from protean import Aggregate, ValueObject
from protean.exceptions import ValidationError
from protean.fields import String, ValueObjectList
from protean.fields import ValueObject as ValueObjectField


class Address(ValueObject, part_of="Customer"):
    street = String()


class Customer(Aggregate):
    address = ValueObjectField(Address)
    addresses = ValueObjectList(content_type=ValueObjectField(Address))


def test_from_dict_builds_a_value_object_from_an_empty_dict(test_domain):
    test_domain.register(Customer)
    test_domain.register(Address)
    test_domain.init(traverse=False)

    customer = Customer.from_dict({"address": {}})

    assert customer.address == Address(street=None)


def test_empty_tuple_on_value_object_list_field_is_rejected_by_the_cast(
    test_domain,
):
    test_domain.register(Customer)
    test_domain.register(Address)
    test_domain.init(traverse=False)

    with pytest.raises(ValidationError) as exc:
        Customer(addresses=())

    assert exc.value.messages == {"addresses": ['"()" value must be of list type.']}
