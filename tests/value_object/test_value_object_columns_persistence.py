"""A value object field saves and loads through its columns on every database."""

from typing import Any

import pytest
import sqlalchemy as sa

from protean import Aggregate, ValueObject
from protean.domain import Domain
from protean.exceptions import ValidationError
from protean.fields import ValueObject as ValueObjectField
from protean.fields import field
from protean.utils.reflection import attributes
from tests.shared import provider_adapter
from tests.support.stored_names import register_renamed


class Location(ValueObject):
    latitude: float | None = None
    longitude: float | None = None


class Address(ValueObject):
    city: str | None = field(max_length=50, default=None)
    location: Location | None = None


class Postcode(ValueObject):
    code: str | None = field(max_length=10, default=None)


class Money(ValueObject):
    amount: float | None = None


class Phone(ValueObject):
    country_code: str = field(max_length=4)
    number: str = field(max_length=15)


class PlainPhone(Phone):
    pass


class Landline(ValueObject):
    area_code: str | None = field(max_length=4, default=None)
    number: str | None = field(max_length=15, default=None)


class Order(Aggregate):
    shipping_address: Address | None = None
    billing_address: Address | None = None
    postcode: Postcode | None = None


class Invoice(Aggregate):
    total = ValueObjectField(Money, required=True)


class Employee(Aggregate):
    salary: Money | None = None
    bonus: Money | None = None


class Contractor(Aggregate):
    """Its database model renames the column of one of the two fields."""

    fee: Money | None = None
    bonus: Money | None = None


class Contact(Aggregate):
    phone: Phone = field(unique=True)


class Office(Aggregate):
    landline: Landline


class Tag(ValueObject):
    label: str | None = field(max_length=20, default=None)
    meta: dict[str, Any] | None = None


class Badge(Aggregate):
    tag: Tag | None = None


class Card(Aggregate):
    landline: Landline = field(default_factory=lambda: Landline(area_code="20"))


@pytest.fixture(autouse=True)
def register_elements(request, test_domain):
    if "no_test_domain" in request.keywords:
        return
    for element_cls in (
        Location,
        Address,
        Postcode,
        Money,
        Phone,
        PlainPhone,
        Landline,
        Order,
        Invoice,
        Employee,
        Contact,
        Office,
        Card,
        Tag,
        Badge,
    ):
        test_domain.register(element_cls)
    register_renamed(test_domain, Contractor, {"fee_amount": "pay"})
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

    def test_two_fields_of_one_value_object_keep_their_own_values(self, test_domain):
        """Each field stores its own column (#2338)."""
        repo = test_domain.repository_for(Employee)
        employee = Employee(salary=Money(amount=100.0), bonus=Money(amount=5.0))
        repo.add(employee)

        loaded = repo.get(employee.id)

        assert loaded.salary == Money(amount=100.0)
        assert loaded.bonus == Money(amount=5.0)
        assert repo.query.filter(salary__amount=100.0).all().total == 1
        assert repo.query.filter(bonus__amount=100.0).all().total == 0

    def test_a_model_renames_the_column_of_one_field_only(self, test_domain):
        repo = test_domain.repository_for(Contractor)
        contractor = Contractor(fee=Money(amount=100.0), bonus=Money(amount=5.0))
        repo.add(contractor)

        stored = repo._dao.database_model_cls.stored_names()
        loaded = repo.get(contractor.id)

        assert stored["fee__amount"] == "pay"
        assert stored["bonus__amount"] == "bonus_amount"
        assert loaded.fee == Money(amount=100.0)
        assert loaded.bonus == Money(amount=5.0)
        assert repo.query.filter(fee__amount=100.0).all().total == 1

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
        repo = test_domain.repository_for(Office)
        office = Office(landline=Landline())
        repo.add(office)

        loaded = repo.get(office.id)

        assert loaded.landline == Landline()

    def test_annotation_with_a_default_and_empty_columns_loads_as_an_object(
        self, test_domain
    ):
        repo = test_domain.repository_for(Card)
        card = Card(landline=Landline())
        repo.add(card)

        loaded = repo.get(card.id)

        assert loaded.landline == Landline()

    def test_a_dict_field_of_a_value_object_round_trips(self, test_domain):
        repo = test_domain.repository_for(Badge)
        badge = Badge(tag=Tag(label="a", meta={"k": 1}))
        repo.add(badge)

        assert repo.get(badge.id).tag == Tag(label="a", meta={"k": 1})


@pytest.mark.parametrize("field_name", ["shipping_address", "billing_address"])
def test_nested_value_object_is_one_column(field_name):
    names = set(attributes(Order))

    assert f"{field_name}_location" in names
    assert f"{field_name}_location_latitude" not in names
    assert field_name not in names


@pytest.mark.no_test_domain
@pytest.mark.sqlite
def test_a_table_has_one_column_per_field_of_one_value_object(tmp_path):
    """Neither field takes the column of the other (#2338)."""

    class Price(ValueObject):
        amount: float | None = None

    class Quote(Aggregate):
        list_price: Price | None = None
        sale_price: Price | None = None

    uri = f"sqlite:///{tmp_path / 'quotes.db'}"
    domain = Domain(
        name="Quotes",
        config={"databases": {"default": {"provider": "sqlite", "database_uri": uri}}},
    )
    try:
        domain.register(Quote)
        domain.init(traverse=False)
        with domain.domain_context():
            domain.setup_database()
            inspector = sa.inspect(provider_adapter(domain, "default")._engine)
            columns = {column["name"] for column in inspector.get_columns("quote")}
    finally:
        domain.close()

    assert columns == {"id", "list_price_amount", "sale_price_amount", "_version"}


@pytest.mark.basic_storage
class TestUnique:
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

    def test_a_value_of_a_subclass_clashes_with_an_equal_one(self, test_domain):
        repo = test_domain.repository_for(Contact)
        repo.add(Contact(phone=Phone(country_code="91", number="1")))

        with pytest.raises(ValidationError) as exc:
            repo.add(Contact(phone=PlainPhone(country_code="91", number="1")))

        assert list(exc.value.messages) == ["phone"]
