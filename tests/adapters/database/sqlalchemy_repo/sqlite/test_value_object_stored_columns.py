"""Both value object field forms store one column per inner field on SQLite."""

from typing import Any

import pytest

from protean import Aggregate, ValueObject
from protean.exceptions import ValidationError
from protean.fields import field
from tests.shared import provider_adapter


class Address(ValueObject):
    city: str | None = field(max_length=50, default=None)
    country: str | None = "IN"


class Email(ValueObject):
    address: str | None = field(max_length=254, default=None)


class Phone(ValueObject):
    country_code: str | None = field(max_length=4, default=None)
    number: str | None = field(max_length=15, default=None)


class Point(ValueObject):
    x: float | None = None
    y: float = 5.0


class Pin(ValueObject):
    label: str | None = field(max_length=20, default=None)
    point: Point | None = None


class Tag(ValueObject):
    label: str | None = field(max_length=20, default=None)
    meta: dict[str, Any] | None = None


class Shipment(Aggregate):
    shipping_address: Address | None = None
    billing_address: Address | None = None


class Account(Aggregate):
    email: Email = field(unique=True)


class Member(Aggregate):
    email: Email | None = field(unique=True, default=None)


class Contact(Aggregate):
    phone: Phone = field(unique=True)


class Map(Aggregate):
    pin: Pin | None = field(unique=True, default=None)


class Badge(Aggregate):
    tag: Tag | None = field(unique=True, default=None)


_ELEMENTS = (Shipment, Account, Member, Contact, Map, Badge)


@pytest.fixture
def sqlite_domain(test_domain):
    for element_cls in (Address, Email, Phone, Point, Pin, Tag, *_ELEMENTS):
        test_domain.register(element_cls)
    test_domain.init(traverse=False)
    provider = provider_adapter(test_domain, "default")
    for element_cls in _ELEMENTS:
        test_domain.repository_for(element_cls)._dao
    # The tables live in a file database. A table left by an earlier run
    # keeps that run's columns, so the tables are rebuilt here.
    provider._metadata.drop_all(provider._engine)
    provider._metadata.create_all(provider._engine)
    return test_domain


def _row(domain, element_cls, identifier):
    dao = domain.repository_for(element_cls)._dao
    table = dao.database_model_cls.__table__
    engine = provider_adapter(domain, "default")._engine
    with engine.connect() as connection:
        return connection.execute(table.select().where(table.c.id == identifier)).one()


@pytest.mark.sqlite
class TestRoundTrip:
    def test_both_forms_store_one_column_per_inner_field(self, sqlite_domain):
        shipment = Shipment(
            shipping_address=Address(city="Pune"),
            billing_address=Address(city="Delhi", country="FR"),
        )
        sqlite_domain.repository_for(Shipment).add(shipment)

        row = _row(sqlite_domain, Shipment, shipment.id)

        assert row.shipping_address_city == "Pune"
        assert row.shipping_address_country == "IN"
        assert row.billing_address_city == "Delhi"
        assert row.billing_address_country == "FR"

    def test_both_forms_load_back_as_value_objects(self, sqlite_domain):
        repo = sqlite_domain.repository_for(Shipment)
        shipment = Shipment(
            shipping_address=Address(city="Pune", country=None),
            billing_address=Address(city="Delhi", country="FR"),
        )
        repo.add(shipment)

        loaded = repo.get(shipment.id)

        assert loaded.shipping_address == Address(city="Pune", country=None)
        assert loaded.billing_address == Address(city="Delhi", country="FR")

    def test_unset_value_objects_load_as_none(self, sqlite_domain):
        repo = sqlite_domain.repository_for(Shipment)
        shipment = Shipment()
        repo.add(shipment)

        loaded = repo.get(shipment.id)

        assert loaded.shipping_address is None
        assert loaded.billing_address is None

    def test_filter_on_a_column_of_each_form(self, sqlite_domain):
        repo = sqlite_domain.repository_for(Shipment)
        repo.add(Shipment(shipping_address=Address(city="Pune")))
        repo.add(Shipment(billing_address=Address(city="Pune")))

        by_shipping = repo.query.filter(shipping_address__city="Pune").all()
        by_billing = repo.query.filter(billing_address__city="Pune").all()

        assert len(by_shipping) == 1
        assert by_shipping.first.shipping_address == Address(city="Pune")
        assert len(by_billing) == 1
        assert by_billing.first.billing_address == Address(city="Pune")


@pytest.mark.sqlite
class TestUnique:
    @pytest.mark.parametrize("element_cls", [Account, Member])
    def test_second_save_with_the_same_value_object_raises(
        self, sqlite_domain, element_cls
    ):
        repo = sqlite_domain.repository_for(element_cls)
        repo.add(element_cls(email=Email(address="a@example.com")))

        with pytest.raises(ValidationError) as exc:
            repo.add(element_cls(email=Email(address="a@example.com")))

        assert list(exc.value.messages) == ["email"]

    @pytest.mark.parametrize("element_cls", [Account, Member])
    def test_second_save_with_another_value_object_succeeds(
        self, sqlite_domain, element_cls
    ):
        repo = sqlite_domain.repository_for(element_cls)
        repo.add(element_cls(email=Email(address="a@example.com")))
        repo.add(element_cls(email=Email(address="b@example.com")))

        assert len(repo.query.all()) == 2

    def test_value_objects_that_share_one_column_are_distinct(self, sqlite_domain):
        repo = sqlite_domain.repository_for(Contact)
        repo.add(Contact(phone=Phone(country_code="91", number="12345")))
        repo.add(Contact(phone=Phone(country_code="44", number="12345")))

        assert len(repo.query.all()) == 2

    def test_value_objects_with_an_empty_column_clash(self, sqlite_domain):
        repo = sqlite_domain.repository_for(Contact)
        repo.add(Contact(phone=Phone(number="12345")))

        with pytest.raises(ValidationError) as exc:
            repo.add(Contact(phone=Phone(number="12345")))

        assert list(exc.value.messages) == ["phone"]

    def test_equal_nested_value_objects_clash(self, sqlite_domain):
        repo = sqlite_domain.repository_for(Map)
        repo.add(Map(pin=Pin(label="home", point=Point(x=1.0, y=5.0))))

        with pytest.raises(ValidationError) as exc:
            repo.add(Map(pin=Pin(label="home", point=Point(x=1.0))))

        assert list(exc.value.messages) == ["pin"]

    def test_different_nested_value_objects_are_distinct(self, sqlite_domain):
        repo = sqlite_domain.repository_for(Map)
        repo.add(Map(pin=Pin(label="home", point=Point(x=1.0))))
        repo.add(Map(pin=Pin(label="home", point=Point(x=2.0))))

        assert len(repo.query.all()) == 2

    def test_equal_dict_values_clash(self, sqlite_domain):
        repo = sqlite_domain.repository_for(Badge)
        repo.add(Badge(tag=Tag(label="a", meta={"k": 1, "j": 2})))

        with pytest.raises(ValidationError) as exc:
            repo.add(Badge(tag=Tag(label="a", meta={"j": 2, "k": 1})))

        assert list(exc.value.messages) == ["tag"]

    def test_different_dict_values_are_distinct(self, sqlite_domain):
        repo = sqlite_domain.repository_for(Badge)
        repo.add(Badge(tag=Tag(label="a", meta={"k": 1})))
        repo.add(Badge(tag=Tag(label="a", meta={"k": 2})))

        assert len(repo.query.all()) == 2
