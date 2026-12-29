"""A class statement inside a function resolves a forward reference to a local class."""

import pytest

from protean import ValueObject

pytestmark = pytest.mark.no_test_domain


def test_a_forward_reference_to_a_function_local_class_resolves():
    class Street(ValueObject):
        name: str | None = None

    class Address(ValueObject):
        street: "Street | None" = None

    address = Address(street=Street(name="Main"))

    assert address.street.name == "Main"
