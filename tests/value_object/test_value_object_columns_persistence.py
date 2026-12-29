"""A value object field saves and loads through its columns on every database."""

from typing import Any

import pytest

from protean import Aggregate, ValueObject
from protean.exceptions import ValidationError
from protean.fields import String, field
from protean.fields import ValueObject as ValueObjectField
from protean.utils.reflection import attributes


class Location(ValueObject):
    latitude: float | None = None
    longitude: float | None = None


class Address(ValueObject):
    city: str | None = field(max_length=50, default=None)
    location: Location | None = None


class Postcode(ValueObject):
    code: String(max_length=10, referenced_as="pin")


class Money(ValueObject):
    amount: float | None = None


class Phone(ValueObject):
    country_code: str | None = field(max_length=4, default=None)
    number: str | None = field(max_length=15, default=None)


class Order(Aggregate):
    shipping_address: Address | None = None
    billing_address: Address | None = None
    postcode: Postcode | None = None


class Invoice(Aggregate):
    total = ValueObjectField(Money, required=True)


class Contact(Aggregate):
    phone: Phone = field(unique=True)


class Lead(Aggregate):
    phone: Phone | None = field(default=None, unique=True)


class Tag(ValueObject):
    label: str | None = field(max_length=20, default=None)
    meta: dict[str, Any] | None = None


class PlainTag(Tag):
    pass


class Badge(Aggregate):
    tag: Tag | None = field(unique=True, default=None)


class Site(Aggregate):
    address: Address | None = field(unique=True, default=None)


class Card(Aggregate):
    phone: Phone = field(default_factory=lambda: Phone(country_code="91"))


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    for element_cls in (
        Location,
        Address,
        Postcode,
        Money,
        Phone,
        Order,
        Invoice,
        Contact,
        Lead,
        Card,
        Tag,
        Badge,
        Site,
    ):
        test_domain.register(element_cls)
    test_domain.init(traverse=False)


def _address() -> Address:
    return Address(city="Pune", location=Location(latitude=18.5, longitude=73.8))


@pytest.mark.basic_storage
class TestRoundTrip:
    @pytest.mark.parametrize("field_name", ["shipping_address", "billing_address"])
    def test_nested_value_object_round_trips(self, test_domain, field_name):
        repo = test_domain.repository_for(Order)
        order = Order(**{field_name: _address()})
        repo.add(order)

        loaded = repo.get(order.id)

        assert getattr(loaded, field_name) == _address()

    @pytest.mark.parametrize("field_name", ["shipping_address", "billing_address"])
    def test_filter_on_a_column_finds_the_record(self, test_domain, field_name):
        repo = test_domain.repository_for(Order)
        repo.add(Order(**{field_name: Address(city="Pune")}))
        repo.add(Order(**{field_name: Address(city="Delhi")}))

        results = repo.query.filter(**{f"{field_name}__city": "Pune"}).all()

        assert [getattr(order, field_name).city for order in results] == ["Pune"]

    def test_inner_referenced_as_names_the_column(self, test_domain):
        repo = test_domain.repository_for(Order)
        repo.add(Order(postcode=Postcode(code="411001")))
        repo.add(Order(postcode=Postcode(code="110001")))

        results = repo.query.filter(postcode__code="411001").all()

        assert [order.postcode for order in results] == [Postcode(code="411001")]

    def test_assigned_value_object_replaces_the_stored_one(self, test_domain):
        repo = test_domain.repository_for(Order)
        order = Order(shipping_address=Address(city="Pune"))
        repo.add(order)
        loaded = repo.get(order.id)

        loaded.shipping_address = Address(city="Delhi")
        repo.add(loaded)

        assert repo.get(order.id).shipping_address == Address(city="Delhi")

    def test_required_value_object_with_empty_columns_loads_as_none(self, test_domain):
        repo = test_domain.repository_for(Invoice)
        invoice = Invoice(total=Money())
        repo.add(invoice)

        loaded = repo.get(invoice.id)

        assert loaded.total is None

    def test_required_annotation_with_empty_columns_loads_as_an_object(
        self, test_domain
    ):
        repo = test_domain.repository_for(Contact)
        contact = Contact(phone=Phone())
        repo.add(contact)

        loaded = repo.get(contact.id)

        assert loaded.phone == Phone()

    def test_annotation_with_a_default_and_empty_columns_loads_as_an_object(
        self, test_domain
    ):
        repo = test_domain.repository_for(Card)
        card = Card(phone=Phone())
        repo.add(card)

        loaded = repo.get(card.id)

        assert loaded.phone == Phone()


@pytest.mark.parametrize("field_name", ["shipping_address", "billing_address"])
def test_nested_value_object_is_one_column(field_name):
    names = set(attributes(Order))

    assert f"{field_name}_location" in names
    assert f"{field_name}_location_latitude" not in names
    assert field_name not in names


@pytest.mark.basic_storage
class TestUnique:
    def test_empty_column_is_distinct_from_a_stored_value(self, test_domain):
        repo = test_domain.repository_for(Contact)
        repo.add(Contact(phone=Phone(country_code="91", number="1")))
        repo.add(Contact(phone=Phone(country_code=None, number="1")))

        assert len(repo.query.all()) == 2

    def test_optional_value_objects_with_every_column_empty_are_not_checked(
        self, test_domain
    ):
        repo = test_domain.repository_for(Lead)
        repo.add(Lead(phone=Phone()))
        repo.add(Lead(phone=Phone()))

        assert [lead.phone for lead in repo.query.all()] == [None, None]

    def test_required_value_objects_with_every_column_empty_clash(self, test_domain):
        repo = test_domain.repository_for(Contact)
        repo.add(Contact(phone=Phone()))

        with pytest.raises(ValidationError) as exc:
            repo.add(Contact(phone=Phone()))

        assert list(exc.value.messages) == ["phone"]

    def test_update_to_a_stored_value_object_raises(self, test_domain):
        repo = test_domain.repository_for(Contact)
        repo.add(Contact(phone=Phone(country_code="91", number="1")))
        contact = Contact(phone=Phone(country_code="91", number="2"))
        repo.add(contact)
        loaded = repo.get(contact.id)

        loaded.phone = Phone(country_code="91", number="1")
        with pytest.raises(ValidationError) as exc:
            repo.add(loaded)

        assert list(exc.value.messages) == ["phone"]
        assert repo.get(contact.id).phone == Phone(country_code="91", number="2")

    def test_equal_dict_values_clash(self, test_domain):
        repo = test_domain.repository_for(Badge)
        repo.add(Badge(tag=Tag(label="a", meta={"k": 1})))

        with pytest.raises(ValidationError) as exc:
            repo.add(Badge(tag=Tag(label="a", meta={"k": 1})))

        assert list(exc.value.messages) == ["tag"]

    def test_different_dict_values_are_distinct(self, test_domain):
        repo = test_domain.repository_for(Badge)
        repo.add(Badge(tag=Tag(label="a", meta={"k": 1})))
        repo.add(Badge(tag=Tag(label="a", meta={"k": 2})))

        assert len(repo.query.all()) == 2

    def test_equal_nested_value_objects_clash(self, test_domain):
        repo = test_domain.repository_for(Site)
        repo.add(Site(address=_address()))

        with pytest.raises(ValidationError) as exc:
            repo.add(Site(address=_address()))

        assert list(exc.value.messages) == ["address"]

    def test_equal_subclass_values_with_a_dict_column_clash(self, test_domain):
        repo = test_domain.repository_for(Badge)
        repo.add(Badge(tag=PlainTag(label="a", meta={"k": 1})))

        with pytest.raises(ValidationError) as exc:
            repo.add(Badge(tag=PlainTag(label="a", meta={"k": 1})))

        assert list(exc.value.messages) == ["tag"]
