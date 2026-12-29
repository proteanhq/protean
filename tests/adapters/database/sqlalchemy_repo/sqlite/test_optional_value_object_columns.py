"""Each column of an optional value object is nullable, even for a required inner field.

An unset optional value object leaves all its columns NULL.
"""

import pytest

from protean import Aggregate, Entity, Projection, ValueObject
from protean.exceptions import ValidationError
from protean.fields import auto, field
from tests.shared import provider_adapter


class Money(ValueObject):
    amount: float
    currency: str = field(max_length=3, default="USD")


class Price(ValueObject):
    money: Money
    label: str | None = field(max_length=20, default=None)


class Order(Aggregate):
    total: Money
    discount: Money | None = None
    price: Price | None = None
    list_price: Price
    reference: str = field(max_length=20)
    lines: list["OrderLine"] = field(default_factory=list)


class OrderLine(Entity, part_of=Order):
    rebate: Money | None = None


class OrderSummary(Projection):
    order_id: str = auto(identifier=True)
    discount: Money | None = None


def _columns(domain, element_cls):
    dao = domain.repository_for(element_cls)._dao
    return dao.database_model_cls.__table__.columns


@pytest.fixture
def order_domain(test_domain):
    test_domain.register(Order)
    test_domain.register(OrderLine)
    test_domain.register(OrderSummary)
    test_domain.init(traverse=False)
    provider = provider_adapter(test_domain, "default")
    for element_cls in (Order, OrderLine, OrderSummary):
        test_domain.repository_for(element_cls)._dao
    # The tables live in a file database. A table left by an earlier run
    # keeps that run's columns, so the tables are rebuilt here.
    provider._metadata.drop_all(provider._engine)
    provider._metadata.create_all(provider._engine)
    return test_domain


@pytest.mark.sqlite
class TestOptionalValueObjectColumns:
    def test_required_field_of_an_optional_value_object_is_nullable(self, order_domain):
        assert _columns(order_domain, Order)["discount_amount"].nullable is True

    def test_optional_field_of_an_optional_value_object_is_nullable(self, order_domain):
        assert _columns(order_domain, Order)["discount_currency"].nullable is True

    def test_optional_value_object_that_nests_a_required_one_is_nullable(
        self, order_domain
    ):
        assert _columns(order_domain, Order)["price_money"].nullable is True

    def test_optional_value_object_in_an_entity_is_nullable(self, order_domain):
        assert _columns(order_domain, OrderLine)["rebate_amount"].nullable is True

    def test_optional_value_object_in_a_projection_is_nullable(self, order_domain):
        columns = _columns(order_domain, OrderSummary)
        assert columns["discount_amount"].nullable is True


@pytest.mark.sqlite
class TestRequiredValueObjectColumns:
    def test_required_field_of_a_required_value_object_is_not_null(self, order_domain):
        assert _columns(order_domain, Order)["total_amount"].nullable is False

    def test_optional_field_of_a_required_value_object_is_nullable(self, order_domain):
        assert _columns(order_domain, Order)["total_currency"].nullable is True

    def test_required_value_object_that_nests_a_required_one_is_not_null(
        self, order_domain
    ):
        assert _columns(order_domain, Order)["list_price_money"].nullable is False

    def test_required_plain_field_is_not_null(self, order_domain):
        assert _columns(order_domain, Order)["reference"].nullable is False


@pytest.mark.sqlite
class TestSavingWithoutAnOptionalValueObject:
    def test_aggregate_saves_and_loads_without_the_value_object(self, order_domain):
        order = Order(
            total=Money(amount=10.0),
            list_price=Price(money=Money(amount=12.0)),
            reference="A-1",
            lines=[OrderLine()],
        )
        order_domain.repository_for(Order).add(order)

        loaded = order_domain.repository_for(Order).get(order.id)

        assert loaded.discount is None
        assert loaded.price is None
        assert loaded.total == Money(amount=10.0)
        assert len(loaded.lines) == 1
        assert loaded.lines[0].rebate is None

    def test_unset_value_object_stores_null_in_every_column(self, order_domain):
        order = Order(
            total=Money(amount=10.0),
            list_price=Price(money=Money(amount=12.0)),
            reference="A-2",
        )
        order_domain.repository_for(Order).add(order)

        table = _columns(order_domain, Order)[0].table
        engine = provider_adapter(order_domain, "default")._engine
        with engine.connect() as connection:
            row = connection.execute(table.select().where(table.c.id == order.id)).one()

        assert row.discount_amount is None
        assert row.discount_currency is None
        assert row.total_currency == "USD"

    def test_projection_saves_and_loads_without_the_value_object(self, order_domain):
        summary = OrderSummary(order_id="S-1")
        order_domain.repository_for(OrderSummary).add(summary)

        loaded = order_domain.repository_for(OrderSummary).get("S-1")

        assert loaded.discount is None

    def test_value_object_still_requires_its_required_field(self):
        with pytest.raises(ValidationError) as exc:
            Money(currency="USD")

        assert "amount" in exc.value.messages
