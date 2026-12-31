"""A projection field annotated with a value object, by its class and by its name in quotes."""

import pytest

from protean import Projection, ValueObject
from protean.fields import auto
from protean.fields.embedded import embedded_value_object_cls
from protean.utils.reflection import attributes, declared_fields


class Address(ValueObject):
    street: str | None = None
    city: str | None = None


class AddressView(Projection):
    customer_id: str = auto(identifier=True)
    address: Address | None = None


class QuotedAddressView(Projection):
    customer_id: str = auto(identifier=True)
    address: "Address | None" = None


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Address)
    test_domain.register(AddressView)
    test_domain.register(QuotedAddressView)
    test_domain.init(traverse=False)


@pytest.mark.parametrize("view_cls", [AddressView, QuotedAddressView])
class TestTypedAnnotationValueObject:
    def test_the_field_embeds_the_value_object(self, view_cls) -> None:
        address = declared_fields(view_cls)["address"]
        assert embedded_value_object_cls(address) is Address

    def test_attributes_are_flattened(self, view_cls) -> None:
        assert sorted(attributes(view_cls)) == [
            "address_city",
            "address_street",
            "customer_id",
        ]

    def test_construct_and_round_trip(self, test_domain, view_cls) -> None:
        view = view_cls(
            customer_id="c-1", address=Address(street="1 Main", city="Town")
        )
        assert view.address.city == "Town"

        test_domain.repository_for(view_cls).add(view)
        loaded = test_domain.repository_for(view_cls).get("c-1")
        assert loaded.address == Address(street="1 Main", city="Town")

    def test_value_object_is_optional(self, view_cls) -> None:
        assert view_cls(customer_id="c-2").address is None
