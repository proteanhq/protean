"""A value object names a nested value object by a string, and the domain resolves it at ``init()``.

Resolving a name rebuilds the class, so a class shared across tests would
carry the rebuilt state into the next test. Each class with a string reference
serves one test case. The cross-module tests import their classes from fixture
modules.
"""

import sys
from dataclasses import dataclass
from datetime import datetime
from typing import get_args

import pytest
from pydantic import Field, computed_field

from protean import Aggregate, Event, ValueObject
from protean.core.value_object import value_object_from_entity
from protean.exceptions import ConfigurationError, ValidationError
from protean.fields import List, String
from protean.fields import ValueObject as ValueObjectField
from protean.utils.reflection import attributes, fields

from . import vo_cross_module_address
from .vo_cross_module_address import (
    AnnotatedAddress,
    DescriptorAddress,
    RequiredAddress,
    RetryAddress,
)
from .vo_cross_module_geo import Geo as CrossModuleGeo
from .vo_unknown_geo_address import Address as AddressWithUnknownGeo
from .vo_unknown_geo_address import Outer as OuterOfAddressWithUnknownGeo


class AddressWithOptionalGeo(ValueObject):
    city = String()
    geo = ValueObjectField("GeoPoint")


class AddressWithRequiredGeo(ValueObject):
    city = String()
    geo = ValueObjectField("GeoPoint", required=True)


class AddressWithGeoAnnotation(ValueObject):
    city = String()
    geo: "GeoPoint | None" = None


class AddressNamingGeoByQualifiedName(ValueObject):
    geo = ValueObjectField("tests.value_object.vo_cross_module_geo.Geo")


class ChainOuter(ValueObject):
    address = ValueObjectField("ChainAddress")


class ChainAddress(ValueObject):
    geo = ValueObjectField("GeoPoint")


class EmbeddedAddress(ValueObject):
    city = String()
    geo = ValueObjectField("GeoPoint")


class UnregisteredAddress(ValueObject):
    city = String()
    geo = ValueObjectField("GeoPoint")


class UnregisteredListAddress(ValueObject):
    city = String()
    geo = ValueObjectField("GeoPoint")


class AddressWithAliasedGeo(ValueObject):
    geo: ValueObjectField("GeoPoint") = Field(None, alias="g")


class GeoPoint(ValueObject):
    lat = String()


class AddressWithGeoClass(ValueObject):
    city = String()
    geo = ValueObjectField(GeoPoint)


class AddressWithGeoDefault(ValueObject):
    geo: ValueObjectField("GeoPoint", required=True) = GeoPoint(lat="1")


class CustomerWithEmbeddedAddress(Aggregate):
    name = String()
    addr = ValueObjectField(EmbeddedAddress)


class CustomerWithUnregisteredAddress(Aggregate):
    addr = ValueObjectField(UnregisteredAddress)


class CustomerWithAddressList(Aggregate):
    addresses = List(content_type=ValueObjectField(UnregisteredListAddress))


class AddressWithUnknownInList(ValueObject):
    geo: "list[Unknown] | None" = None  # noqa: F821


class AddressWithModuleAndUnknownNames(ValueObject):
    geo: "CrossModuleGeo | Unknown | None" = None  # noqa: F821


class Holder(ValueObject):
    payload: ValueObject | None = None


# Each holder namespace keeps a value object named `Address`, the name the
# messages under test read, beside the other `Address` classes of the module.
class UnknownAnnotation:
    class Address(ValueObject):
        city = String()
        geo: "Unknown | None" = None  # noqa: F821


class UnknownComputedField:
    class Address(ValueObject):
        city = String()

        @computed_field
        @property
        def geo(self) -> "Unknown":  # noqa: F821
            return None


class SharedGeoName:
    class Address(ValueObject):
        city = String()
        geo = ValueObjectField("Geo")


class LaterGeoDescriptor:
    class Address(ValueObject):
        geo = ValueObjectField("LaterGeo", required=True)


class LaterGeoAnnotation:
    class Address(ValueObject):
        geo: "LaterGeo"  # noqa: F821


def test_optional_descriptor_names_a_value_object_defined_later(test_domain):
    test_domain.register(AddressWithOptionalGeo)
    test_domain.register(GeoPoint)
    test_domain.init(traverse=False)

    address = AddressWithOptionalGeo(city="x", geo=GeoPoint(lat="1"))
    assert isinstance(address.geo, GeoPoint)
    assert address.geo.lat == "1"
    assert AddressWithOptionalGeo(city="x").geo is None


def test_required_descriptor_names_a_value_object_defined_later(test_domain):
    test_domain.register(AddressWithRequiredGeo)
    test_domain.register(GeoPoint)
    test_domain.init(traverse=False)

    assert isinstance(
        AddressWithRequiredGeo(city="x", geo=GeoPoint(lat="1")).geo, GeoPoint
    )

    with pytest.raises(ValidationError) as exc:
        AddressWithRequiredGeo(city="x")
    assert "geo" in exc.value.messages


def test_same_module_string_annotation_names_a_value_object(test_domain):
    test_domain.register(AddressWithGeoAnnotation)
    test_domain.register(GeoPoint)
    test_domain.init(traverse=False)

    assert isinstance(
        AddressWithGeoAnnotation(city="x", geo=GeoPoint(lat="1")).geo, GeoPoint
    )
    assert AddressWithGeoAnnotation(city="x").geo is None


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


def test_required_descriptor_names_a_value_object_from_another_module(test_domain):
    test_domain.register(RequiredAddress)
    test_domain.register(CrossModuleGeo)
    test_domain.init(traverse=False)

    address = RequiredAddress(city="x", geo=CrossModuleGeo(lat="1"))
    assert isinstance(address.geo, CrossModuleGeo)

    with pytest.raises(ValidationError):
        RequiredAddress(city="x")


def test_descriptor_names_a_value_object_by_fully_qualified_name(test_domain):
    test_domain.register(AddressNamingGeoByQualifiedName)
    test_domain.register(CrossModuleGeo)
    test_domain.init(traverse=False)

    address = AddressNamingGeoByQualifiedName(geo=CrossModuleGeo(lat="1"))
    assert isinstance(address.geo, CrossModuleGeo)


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


def test_unknown_name_in_descriptor_fails_init(test_domain):
    test_domain.register(AddressWithUnknownGeo)

    with pytest.raises(ConfigurationError) as exc:
        test_domain.init(traverse=False)

    assert "`Address.geo` references `Unknown` via ValueObject" in str(exc.value)


def test_unknown_name_in_string_annotation_fails_init(test_domain):
    test_domain.register(UnknownAnnotation.Address)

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
        lat = String()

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

    assert "`Address.geo` references `Unknown` via ValueObject" in str(exc.value)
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
        lat = String()

    return Geo


def _other_geo_class() -> type[ValueObject]:
    class Geo(ValueObject):
        lng = String()

    return Geo


def test_name_shared_by_two_value_objects_fails_init(test_domain):
    test_domain.register(SharedGeoName.Address)
    test_domain.register(_geo_class())
    test_domain.register(_other_geo_class())

    with pytest.raises(ConfigurationError) as exc:
        test_domain.init(traverse=False)

    assert "`Address.geo` references `Geo` via ValueObject" in str(exc.value)


def test_registered_value_object_wins_over_a_local_class_with_the_same_name(
    test_domain,
):
    @dataclass
    class Geo:
        lat: str

    class Address(ValueObject):
        geo = ValueObjectField("Geo")

    registered_geo = _geo_class()
    test_domain.register(Address)
    test_domain.register(registered_geo)
    test_domain.init(traverse=False)

    assert isinstance(Address(geo=registered_geo(lat="1")).geo, registered_geo)
    # The shadow fields of an aggregate that embeds ``Address`` read this type.
    assert get_args(fields(Address)["geo"]._python_type) == (
        registered_geo,
        type(None),
    )
    with pytest.raises(ValidationError):
        Address(geo=Geo(lat="1"))


@pytest.mark.parametrize("target", ["aggregate", "datetime"])
def test_descriptor_naming_a_class_that_is_not_a_value_object_fails_init(
    test_domain, target
):
    class Owner(Aggregate):
        name = String()

    DT = datetime  # noqa: F841

    class Address(ValueObject):
        held_by = ValueObjectField("Owner" if target == "aggregate" else "DT")

    test_domain.register(Owner)
    test_domain.register(Address)

    with pytest.raises(ConfigurationError) as exc:
        test_domain.init(traverse=False)

    name = "Owner" if target == "aggregate" else "DT"
    assert f"`Address.held_by` references `{name}` via ValueObject" in str(exc.value)


def test_unregistered_value_object_embedded_in_an_aggregate_resolves(test_domain):
    test_domain.register(GeoPoint)
    test_domain.register(CustomerWithUnregisteredAddress)
    test_domain.init(traverse=False)

    customer = CustomerWithUnregisteredAddress(
        addr=UnregisteredAddress(city="x", geo=GeoPoint(lat="1"))
    )
    assert isinstance(customer.addr.geo, GeoPoint)


@pytest.mark.parametrize("alias", ["list", "union"])
def test_descriptor_naming_an_alias_over_value_objects_fails_init(test_domain, alias):
    geo_cls = _geo_class()
    other_geo_cls = _other_geo_class()
    GeoAlias = list[geo_cls] if alias == "list" else geo_cls | other_geo_cls  # noqa: F841

    class Address(ValueObject):
        geo = ValueObjectField("GeoAlias", required=True)

    test_domain.register(Address)

    with pytest.raises(ConfigurationError) as exc:
        test_domain.init(traverse=False)

    assert "`Address.geo` references `GeoAlias` via ValueObject" in str(exc.value)


def test_descriptor_annotation_keeps_its_default_after_init(test_domain):
    test_domain.register(GeoPoint)
    test_domain.register(AddressWithGeoDefault)
    test_domain.init(traverse=False)

    assert AddressWithGeoDefault().geo == GeoPoint(lat="1")


def test_descriptor_annotation_keeps_its_alias_after_init(test_domain):
    test_domain.register(GeoPoint)
    test_domain.register(AddressWithAliasedGeo)
    test_domain.init(traverse=False)

    assert AddressWithAliasedGeo(g=GeoPoint(lat="1")).geo == GeoPoint(lat="1")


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


def test_complete_value_object_rebuilds_after_the_value_object_it_embeds(
    test_domain,
):
    class Geo(ValueObject):
        lat = String()

    class Address(ValueObject):
        geo = ValueObjectField("Geo")

    class Outer(ValueObject):
        address: Address | None = None

    class Geo(ValueObject):  # noqa: F811
        lng = String()

    test_domain.register(Geo)
    test_domain.register(Outer)
    test_domain.init(traverse=False)

    assert "lng" in str(Outer.model_json_schema())
    outer = Outer(address=Address(geo=Geo(lng="2")))
    assert outer.address.geo == Geo(lng="2")


def test_value_object_naming_a_rebuilt_value_object_rebuilds_after_it(test_domain):
    class Geo(ValueObject):
        lat = String()

    class Outer(ValueObject):
        address = ValueObjectField("Address")

    class Address(ValueObject):
        geo = ValueObjectField("Geo")

    class Geo(ValueObject):  # noqa: F811
        lng = String()

    test_domain.register(Outer)
    test_domain.register(Address)
    test_domain.register(Geo)
    test_domain.init(traverse=False)

    assert "lng" in str(Outer.model_json_schema())
    assert Outer(address={"geo": {"lng": "2"}}).address.geo == Geo(lng="2")


def test_elements_embedding_a_rebuilt_value_object_rebuild(test_domain):
    class Geo(ValueObject):
        lat = String()

    class Address(ValueObject):
        geo = ValueObjectField("Geo")

    class Geo(ValueObject):  # noqa: F811
        lng = String()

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
        assert cls(address={"geo": {"lng": "2"}}).address.geo == Geo(lng="2")


def test_value_object_projected_from_an_entity_rebuilds(test_domain):
    class Geo(ValueObject):
        lat = String()

    class Address(ValueObject):
        geo = ValueObjectField("Geo")

    class Geo(ValueObject):  # noqa: F811
        lng = String()

    class Customer(Aggregate):
        name = String()
        address = ValueObjectField(Address)

    CustomerValueObject = value_object_from_entity(Customer)

    class Registered(Event, part_of=Customer):
        customer = ValueObjectField(CustomerValueObject)

    test_domain.register(Geo)
    test_domain.register(Customer)
    test_domain.register(Registered)
    test_domain.init(traverse=False)

    projected = CustomerValueObject(name="a", address={"geo": {"lng": "2"}})
    assert projected.address.geo == Geo(lng="2")


def test_descriptor_name_found_later_in_the_module_as_a_plain_class_fails_init(
    test_domain, monkeypatch
):
    class LaterGeo:
        pass

    monkeypatch.setattr(sys.modules[__name__], "LaterGeo", LaterGeo, raising=False)
    test_domain.register(LaterGeoDescriptor.Address)

    with pytest.raises(ConfigurationError) as exc:
        test_domain.init(traverse=False)

    assert "`Address.geo` references `LaterGeo` via ValueObject" in str(exc.value)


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
