import pytest

from protean import ValueObject
from protean.fields import field
from protean.utils.reflection import fields


class Address(ValueObject):
    street: str | None = field(max_length=50, default=None)
    city: str | None = field(max_length=25, default=None)
    state: str | None = field(max_length=25, default=None)
    zip_code: str | None = field(max_length=10, default=None)


class Contact(ValueObject):
    email: str | None = field(max_length=255, default=None)
    phone_number: str | None = field(max_length=255, default=None)
    address: Address | None = None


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
