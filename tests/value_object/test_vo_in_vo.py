import pytest

from protean import ValueObject
from protean.fields import String
from protean.fields import ValueObject as ValueObjectField
from protean.utils.reflection import fields


class Address(ValueObject):
    street: String(max_length=50)
    city: String(max_length=25)
    state: String(max_length=25)
    zip_code: String(max_length=10)


class Contact(ValueObject):
    email: String(max_length=255)
    phone_number: String(max_length=255)
    address = ValueObjectField(Address)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Contact)
    test_domain.register(Address)
    test_domain.init(traverse=False)


def test_contact_has_address_vo():
    assert "address" in fields(Contact)


def test_outer_vo_initialization():
    contact = Contact(
        email="john.doe@example.com",
        phone_number="123-456-7890",
        address=Address(
            street="123 Main Street", city="Anytown", state="CA", zip_code="12345"
        ),
    )

    assert contact is not None
    assert contact.email == "john.doe@example.com"
    assert contact.address == Address(
        street="123 Main Street", city="Anytown", state="CA", zip_code="12345"
    )
    assert contact.address.street == "123 Main Street"


def test_from_dict_builds_the_nested_value_object():
    contact = Contact.from_dict(
        {
            "email": "john.doe@example.com",
            "phone_number": "123-456-7890",
            "address": {
                "street": "123 Main Street",
                "city": "Anytown",
                "state": "CA",
                "zip_code": "12345",
            },
        }
    )

    assert contact is not None
    assert contact.email == "john.doe@example.com"
    assert contact.address == Address(
        street="123 Main Street", city="Anytown", state="CA", zip_code="12345"
    )
