"""A value object names a nested value object by a string, and the domain resolves it at ``init()``.

Each test defines its classes inside the test function. Resolving a name
rebuilds the class, so a class shared across tests would carry the rebuilt
state into the next test.
"""

from typing import get_args

import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.value_object import BaseValueObject
from protean.exceptions import ConfigurationError, ValidationError
from protean.fields import String, ValueObject
from protean.utils.reflection import attributes, fields

from .vo_cross_module_address import AnnotatedAddress, DescriptorAddress
from .vo_cross_module_geo import Geo as CrossModuleGeo


def test_optional_descriptor_names_a_value_object_defined_later(test_domain):
    class Address(BaseValueObject):
        city = String()
        geo = ValueObject("Geo")

    class Geo(BaseValueObject):
        lat = String()

    test_domain.register(Address)
    test_domain.register(Geo)
    test_domain.init(traverse=False)

    address = Address(city="x", geo=Geo(lat="1"))
    assert isinstance(address.geo, Geo)
    assert address.geo.lat == "1"
    assert Address(city="x").geo is None


def test_required_descriptor_names_a_value_object_defined_later(test_domain):
    class Address(BaseValueObject):
        city = String()
        geo = ValueObject("Geo", required=True)

    class Geo(BaseValueObject):
        lat = String()

    test_domain.register(Address)
    test_domain.register(Geo)
    test_domain.init(traverse=False)

    assert isinstance(Address(city="x", geo=Geo(lat="1")).geo, Geo)

    with pytest.raises(ValidationError) as exc:
        Address(city="x")
    assert "geo" in exc.value.messages


def test_same_module_string_annotation_names_a_value_object(test_domain):
    class Address(BaseValueObject):
        city = String()
        geo: "Geo | None" = None

    class Geo(BaseValueObject):
        lat = String()

    test_domain.register(Address)
    test_domain.register(Geo)
    test_domain.init(traverse=False)

    assert isinstance(Address(city="x", geo=Geo(lat="1")).geo, Geo)
    assert Address(city="x").geo is None


@pytest.mark.parametrize(
    "address_cls",
    [DescriptorAddress, AnnotatedAddress],
    ids=["descriptor", "annotation"],
)
def test_value_object_names_a_value_object_from_another_module(
    test_domain, address_cls
):
    test_domain.register(address_cls)
    test_domain.register(CrossModuleGeo)
    test_domain.init(traverse=False)

    address = address_cls(city="x", geo=CrossModuleGeo(lat="1"))
    assert isinstance(address.geo, CrossModuleGeo)
    assert address_cls(city="x").geo is None


def test_chain_of_names_resolves_in_any_order(test_domain):
    class Outer(BaseValueObject):
        address = ValueObject("Address")

    class Address(BaseValueObject):
        geo = ValueObject("Geo")

    class Geo(BaseValueObject):
        lat = String()

    # The outermost class registers first, so one rebuild pass cannot complete it.
    test_domain.register(Outer)
    test_domain.register(Address)
    test_domain.register(Geo)
    test_domain.init(traverse=False)

    outer = Outer(address=Address(geo=Geo(lat="1")))
    assert outer.address.geo.lat == "1"


def test_embedding_aggregate_builds_shadow_fields_from_resolved_class(test_domain):
    class Address(BaseValueObject):
        city = String()
        geo = ValueObject("Geo")

    class Geo(BaseValueObject):
        lat = String()

    class Customer(BaseAggregate):
        name = String()
        addr = ValueObject(Address)

    test_domain.register(Address)
    test_domain.register(Geo)
    test_domain.register(Customer)
    test_domain.init(traverse=False)

    shadow = attributes(Customer)["addr_geo"]
    assert get_args(shadow.field_obj._python_type) == (Geo, type(None))

    customer = Customer(name="Jo", addr=Address(city="x", geo=Geo(lat="1")))
    test_domain.repository_for(Customer).add(customer)

    reloaded = test_domain.repository_for(Customer).get(customer.id)
    assert reloaded.addr == Address(city="x", geo=Geo(lat="1"))


def test_value_object_without_string_reference_keeps_its_fields(test_domain):
    class Geo(BaseValueObject):
        lat = String()

    class Address(BaseValueObject):
        city = String()
        geo = ValueObject(Geo)

    container_fields = fields(Address)
    geo_field = container_fields["geo"]

    test_domain.register(Address)
    test_domain.register(Geo)
    test_domain.init(traverse=False)

    assert fields(Address) is container_fields
    assert fields(Address)["geo"] is geo_field


def test_unknown_name_in_descriptor_fails_init(test_domain):
    class Address(BaseValueObject):
        city = String()
        geo = ValueObject("Unknown")

    test_domain.register(Address)

    with pytest.raises(ConfigurationError) as exc:
        test_domain.init(traverse=False)

    assert "`Address.geo` references `Unknown` via ValueObject" in str(exc.value)


def test_unknown_name_in_string_annotation_fails_init(test_domain):
    class Address(BaseValueObject):
        city = String()
        geo: "Unknown | None" = None  # noqa: F821

    test_domain.register(Address)

    with pytest.raises(ConfigurationError) as exc:
        test_domain.init(traverse=False)

    assert "`Address.geo` references `Unknown` via ValueObject" in str(exc.value)


def _geo_class() -> type[BaseValueObject]:
    class Geo(BaseValueObject):
        lat = String()

    return Geo


def _other_geo_class() -> type[BaseValueObject]:
    class Geo(BaseValueObject):
        lng = String()

    return Geo


def test_name_shared_by_two_value_objects_fails_init(test_domain):
    class Address(BaseValueObject):
        city = String()
        geo = ValueObject("Geo")

    test_domain.register(Address)
    test_domain.register(_geo_class())
    test_domain.register(_other_geo_class())

    with pytest.raises(ConfigurationError) as exc:
        test_domain.init(traverse=False)

    assert "`Address.geo` references `Geo` via ValueObject" in str(exc.value)
