"""A value object names a nested value object by a string, and the domain resolves it at ``init()``.

Resolving a name rebuilds the class, so a class shared across tests would
carry the rebuilt state into the next test. Each class with a string reference
serves one test case. The cross-module tests import their classes from fixture
modules.
"""

import sys
from typing import get_args

import pytest

from protean import Aggregate, Event, ValueObject
from protean.core.value_object import _value_object_from_entity
from protean.exceptions import ConfigurationError, ValidationError
from protean.fields import computed, field
from protean.utils.reflection import attributes, fields

from . import vo_cross_module_address
from .vo_cross_module_address import (
    AnnotatedAddress,
    RequiredAddress,
    RetryAddress,
)
from .vo_cross_module_geo import Geo as CrossModuleGeo
from .vo_unknown_geo_address import Address as AddressWithUnknownGeo
from .vo_unknown_geo_address import Outer as OuterOfAddressWithUnknownGeo


class AddressWithOptionalGeo(ValueObject):
    city: str | None = None
    geo: "GeoPoint | None" = None


class AddressWithRequiredGeo(ValueObject):
    city: str | None = None
    geo: "GeoPoint"


class ChainOuter(ValueObject):
    address: "ChainAddress | None" = None


class ChainAddress(ValueObject):
    geo: "GeoPoint | None" = None


class EmbeddedAddress(ValueObject):
    city: str | None = None
    geo: "GeoPoint | None" = None


class UnregisteredAddress(ValueObject):
    city: str | None = None
    geo: "GeoPoint | None" = None


class UnregisteredListAddress(ValueObject):
    city: str | None = None
    geo: "GeoPoint | None" = None


class GeoPoint(ValueObject):
    lat: str | None = None


class AddressWithGeoClass(ValueObject):
    city: str | None = None
    geo: GeoPoint | None = None


class AddressWithGeoDefault(ValueObject):
    geo: "GeoPoint" = GeoPoint(lat="1")


class CustomerWithEmbeddedAddress(Aggregate):
    name: str | None = None
    addr: EmbeddedAddress | None = None


class CustomerWithUnregisteredAddress(Aggregate):
    addr: UnregisteredAddress | None = None


class CustomerWithAddressList(Aggregate):
    addresses: list[UnregisteredListAddress] = field(default_factory=list)


class AddressWithUnknownInList(ValueObject):
    geo: "list[Unknown] | None" = None  # noqa: F821


class AddressWithModuleAndUnknownNames(ValueObject):
    geo: "CrossModuleGeo | Unknown | None" = None  # noqa: F821


class Holder(ValueObject):
    payload: ValueObject | None = None


class UnknownComputedField:
    class Address(ValueObject):
        city: str | None = None

        @computed
        def geo(self) -> "Unknown":  # noqa: F821
            return None


class SharedGeoName:
    class Address(ValueObject):
        city: str | None = None
        geo: "Geo | None" = None  # noqa: F821


class LaterGeoAnnotation:
    class Address(ValueObject):
        geo: "LaterGeo"  # noqa: F821


def test_optional_field_names_a_value_object_defined_later(test_domain):
    test_domain.register(AddressWithOptionalGeo)
    test_domain.register(GeoPoint)
    test_domain.init(traverse=False)

    address = AddressWithOptionalGeo(city="x", geo=GeoPoint(lat="1"))
    assert isinstance(address.geo, GeoPoint)
    assert address.geo.lat == "1"
    assert AddressWithOptionalGeo(city="x").geo is None


def test_required_field_names_a_value_object_defined_later(test_domain):
    test_domain.register(AddressWithRequiredGeo)
    test_domain.register(GeoPoint)
    test_domain.init(traverse=False)

    assert isinstance(
        AddressWithRequiredGeo(city="x", geo=GeoPoint(lat="1")).geo, GeoPoint
    )

    with pytest.raises(ValidationError) as exc:
        AddressWithRequiredGeo(city="x")
    assert "geo" in exc.value.messages


def test_value_object_names_a_value_object_from_another_module(test_domain):
    test_domain.register(AnnotatedAddress)
    test_domain.register(CrossModuleGeo)
    test_domain.init(traverse=False)

    address = AnnotatedAddress(city="x", geo=CrossModuleGeo(lat="1"))
    assert isinstance(address.geo, CrossModuleGeo)
    assert AnnotatedAddress(city="x").geo is None


def test_required_field_names_a_value_object_from_another_module(test_domain):
    test_domain.register(RequiredAddress)
    test_domain.register(CrossModuleGeo)
    test_domain.init(traverse=False)

    address = RequiredAddress(city="x", geo=CrossModuleGeo(lat="1"))
    assert isinstance(address.geo, CrossModuleGeo)

    with pytest.raises(ValidationError):
        RequiredAddress(city="x")


def test_chain_of_names_resolves_in_any_order(test_domain):
    test_domain.register(ChainOuter)
    test_domain.register(ChainAddress)
    test_domain.register(GeoPoint)
    test_domain.init(traverse=False)

    outer = ChainOuter(address=ChainAddress(geo=GeoPoint(lat="1")))
    assert outer.address.geo.lat == "1"


def test_embedding_aggregate_builds_shadow_fields_from_resolved_class(test_domain):
    test_domain.register(EmbeddedAddress)
    test_domain.register(GeoPoint)
    test_domain.register(CustomerWithEmbeddedAddress)
    test_domain.init(traverse=False)

    # The memory repository round trip below passes with a stale shadow
    # field. The SQL and Elasticsearch adapters pick a column type from this
    # attribute, and no public accessor exposes it.
    shadow = attributes(CustomerWithEmbeddedAddress)["addr_geo"]
    assert get_args(shadow.field_obj._python_type) == (GeoPoint, type(None))

    customer = CustomerWithEmbeddedAddress(
        name="Jo", addr=EmbeddedAddress(city="x", geo=GeoPoint(lat="1"))
    )
    repository = test_domain.repository_for(CustomerWithEmbeddedAddress)
    repository.add(customer)

    reloaded = repository.get(customer.id)
    assert reloaded.addr == EmbeddedAddress(city="x", geo=GeoPoint(lat="1"))


def test_value_object_without_string_reference_keeps_its_fields(test_domain):
    container_fields = fields(AddressWithGeoClass)
    geo_field = container_fields["geo"]
    schema = AddressWithGeoClass.__pydantic_core_schema__

    test_domain.register(AddressWithGeoClass)
    test_domain.register(GeoPoint)
    test_domain.init(traverse=False)

    assert fields(AddressWithGeoClass) is container_fields
    assert fields(AddressWithGeoClass)["geo"] is geo_field
    assert AddressWithGeoClass.__pydantic_core_schema__ is schema


def test_unknown_name_fails_init(test_domain):
    test_domain.register(AddressWithUnknownGeo)

    with pytest.raises(ConfigurationError) as exc:
        test_domain.init(traverse=False)

    assert "`Address.geo` has a type annotation that names undefined `Unknown`" in str(
        exc.value
    )


def test_unknown_name_report_leaves_out_builtin_names(test_domain):
    test_domain.register(AddressWithUnknownInList)

    with pytest.raises(ConfigurationError) as exc:
        test_domain.init(traverse=False)

    assert "undefined `Unknown`" in str(exc.value)
    assert "`list`" not in str(exc.value)


def test_unknown_name_report_leaves_out_module_names(test_domain):
    test_domain.register(AddressWithModuleAndUnknownNames)

    with pytest.raises(ConfigurationError) as exc:
        test_domain.init(traverse=False)

    assert "undefined `Unknown`" in str(exc.value)
    assert "CrossModuleGeo" not in str(exc.value)


def test_unknown_name_report_leaves_out_names_local_to_the_function(test_domain):
    class Local(ValueObject):
        lat: str | None = None

    class Address(ValueObject):
        geo: "Local | Unknown | None" = None  # noqa: F821

    test_domain.register(Address)

    with pytest.raises(ConfigurationError) as exc:
        test_domain.init(traverse=False)

    assert "undefined `Unknown`" in str(exc.value)
    assert "`Local`" not in str(exc.value)


def test_unknown_name_in_a_class_from_an_unloaded_module_fails_init(test_domain):
    address_cls = type(
        "Address",
        (ValueObject,),
        {
            "__module__": "not_a_loaded_module",
            "__annotations__": {"geo": "Unknown | None"},
            "geo": None,
        },
    )
    test_domain.register(address_cls)

    with pytest.raises(ConfigurationError) as exc:
        test_domain.init(traverse=False)

    assert "`Address.geo` has a type annotation" in str(exc.value)


def test_unknown_name_in_an_embedded_value_object_is_reported_on_it(test_domain):
    test_domain.register(OuterOfAddressWithUnknownGeo)
    test_domain.register(AddressWithUnknownGeo)

    with pytest.raises(ConfigurationError) as exc:
        test_domain.init(traverse=False)

    assert "`Address.geo` has a type annotation that names undefined `Unknown`" in str(
        exc.value
    )
    assert "Outer" not in str(exc.value)


def test_second_init_reports_an_unknown_name_once(test_domain):
    test_domain.register(AddressWithUnknownGeo)

    with pytest.raises(ConfigurationError):
        test_domain.init(traverse=False)
    with pytest.raises(ConfigurationError) as exc:
        test_domain.init(traverse=False)

    assert str(exc.value).count("`Address.geo`") == 1


def test_init_after_the_module_supplies_an_unknown_name_succeeds(
    test_domain, monkeypatch
):
    test_domain.register(RetryAddress)

    with pytest.raises(ConfigurationError):
        test_domain.init(traverse=False)

    monkeypatch.setattr(
        vo_cross_module_address, "RetryGeo", CrossModuleGeo, raising=False
    )
    test_domain.init(traverse=False)

    assert isinstance(RetryAddress(geo=CrossModuleGeo(lat="1")).geo, CrossModuleGeo)


def test_computed_field_naming_an_unknown_type_fails_init(test_domain):
    test_domain.register(UnknownComputedField.Address)

    with pytest.raises(ConfigurationError) as exc:
        test_domain.init(traverse=False)

    assert "`Address` names an undefined type" in str(exc.value)


def _geo_class() -> type[ValueObject]:
    class Geo(ValueObject):
        lat: str | None = None

    return Geo


def _other_geo_class() -> type[ValueObject]:
    class Geo(ValueObject):
        lng: str | None = None

    return Geo


def test_name_shared_by_two_value_objects_fails_init(test_domain):
    test_domain.register(SharedGeoName.Address)
    test_domain.register(_geo_class())
    test_domain.register(_other_geo_class())

    with pytest.raises(ConfigurationError) as exc:
        test_domain.init(traverse=False)

    assert "`Address.geo` has a type annotation that names undefined `Geo`" in str(
        exc.value
    )


def test_unregistered_value_object_embedded_in_an_aggregate_resolves(test_domain):
    test_domain.register(GeoPoint)
    test_domain.register(CustomerWithUnregisteredAddress)
    test_domain.init(traverse=False)

    customer = CustomerWithUnregisteredAddress(
        addr=UnregisteredAddress(city="x", geo=GeoPoint(lat="1"))
    )
    assert isinstance(customer.addr.geo, GeoPoint)


def test_string_annotation_keeps_its_default_after_init(test_domain):
    test_domain.register(GeoPoint)
    test_domain.register(AddressWithGeoDefault)
    test_domain.init(traverse=False)

    assert AddressWithGeoDefault().geo == GeoPoint(lat="1")


def test_field_typed_as_the_value_object_base_class_passes_init(test_domain):
    test_domain.register(Holder)
    test_domain.init(traverse=False)

    assert Holder().payload is None


def test_unregistered_value_object_in_an_aggregate_list_resolves(test_domain):
    test_domain.register(GeoPoint)
    test_domain.register(CustomerWithAddressList)
    test_domain.init(traverse=False)

    customer = CustomerWithAddressList(
        addresses=[UnregisteredListAddress(city="x", geo=GeoPoint(lat="1"))]
    )
    assert customer.addresses[0].geo == GeoPoint(lat="1")


def test_value_object_rebuilds_after_the_value_object_it_embeds(
    test_domain,
):
    class Address(ValueObject):
        geo: "Geo | None" = None

    class Outer(ValueObject):
        address: Address | None = None

    class Geo(ValueObject):
        lng: str | None = None

    test_domain.register(Geo)
    test_domain.register(Outer)
    test_domain.init(traverse=False)

    assert "lng" in str(Outer.model_json_schema())
    outer = Outer(address=Address(geo=Geo(lng="2")))
    assert outer.address.geo == Geo(lng="2")


def test_complete_value_object_rebuilds_after_the_value_object_it_embeds(
    test_domain,
):
    class Address(ValueObject):
        geo: "Geo | None" = None

    class Geo(ValueObject):
        lat: str | None = None

    class Outer(ValueObject):
        address: Address | None = None

    assert Outer.__pydantic_complete__

    class Geo(ValueObject):  # noqa: F811
        lng: str | None = None

    test_domain.register(Geo)
    test_domain.register(Outer)
    test_domain.init(traverse=False)

    assert "lng" in str(Outer.model_json_schema())
    outer = Outer(address=Address(geo=Geo(lng="2")))
    assert outer.address.geo == Geo(lng="2")


def test_value_object_naming_a_rebuilt_value_object_rebuilds_after_it(test_domain):
    class Outer(ValueObject):
        address: "Address | None" = None

    class Address(ValueObject):
        geo: "Geo | None" = None

    class Geo(ValueObject):
        lng: str | None = None

    test_domain.register(Outer)
    test_domain.register(Address)
    test_domain.register(Geo)
    test_domain.init(traverse=False)

    assert "lng" in str(Outer.model_json_schema())
    assert Outer.from_dict({"address": {"geo": {"lng": "2"}}}).address.geo == Geo(
        lng="2"
    )


def test_elements_embedding_a_rebuilt_value_object_rebuild(test_domain):
    class Address(ValueObject):
        geo: "Geo | None" = None

    class Geo(ValueObject):
        lng: str | None = None

    class Customer(Aggregate):
        address: Address | None = None

    class Moved(Event, part_of=Customer):
        address: Address | None = None

    test_domain.register(Geo)
    test_domain.register(Customer)
    test_domain.register(Moved)
    test_domain.init(traverse=False)

    for cls in (Customer, Moved):
        assert "lng" in str(cls.model_json_schema())
        assert cls.from_dict({"address": {"geo": {"lng": "2"}}}).address.geo == Geo(
            lng="2"
        )


def test_value_object_projected_from_an_entity_rebuilds(test_domain):
    class Address(ValueObject):
        geo: "Geo | None" = None

    class Geo(ValueObject):
        lng: str | None = None

    class Customer(Aggregate):
        name: str | None = None
        address: Address | None = None

    CustomerValueObject = _value_object_from_entity(Customer)

    class Registered(Event, part_of=Customer):
        customer: CustomerValueObject | None = None

    test_domain.register(Geo)
    test_domain.register(Customer)
    test_domain.register(Registered)
    test_domain.init(traverse=False)

    projected = CustomerValueObject.from_dict(
        {"name": "a", "address": {"geo": {"lng": "2"}}}
    )
    assert projected.address.geo == Geo(lng="2")


def test_annotation_found_later_in_the_module_as_a_plain_class_fails_init(
    test_domain, monkeypatch
):
    class LaterGeo:
        pass

    monkeypatch.setattr(sys.modules[__name__], "LaterGeo", LaterGeo, raising=False)
    test_domain.register(LaterGeoAnnotation.Address)

    with pytest.raises(ConfigurationError) as exc:
        test_domain.init(traverse=False)

    assert "`Address` names an invalid type" in str(exc.value)
