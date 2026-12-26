from protean import Aggregate, ValueObject
from protean.fields import String, ValueObjectList
from protean.fields import ValueObject as ValueObjectField
from protean.utils.reflection import declared_fields


class Customer(Aggregate):
    name = String()
    addresses = ValueObjectList(content_type=ValueObjectField("Address"))


class Address(ValueObject, part_of=Customer):
    street = String()


def test_string_value_object_name_resolves_to_the_registered_class(test_domain):
    test_domain.register(Customer)
    test_domain.register(Address)
    test_domain.init(traverse=False)

    content_type = declared_fields(Customer)["addresses"].content_type
    assert content_type.value_object_cls is Address

    customer = Customer.from_dict(
        {"name": "John", "addresses": [{"street": "1 Main St"}]}
    )
    assert customer.addresses == [Address(street="1 Main St")]
