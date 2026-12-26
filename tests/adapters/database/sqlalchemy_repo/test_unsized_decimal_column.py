"""MySQL, MariaDB and SQL Server refuse a ``Decimal`` column with no ``precision`` and ``scale``.

Each test builds its provider against a memory-backed domain, with no database
connection. The live round trip is in ``postgresql/``.
"""

import decimal

import pytest
from sqlalchemy import Column, Numeric

from protean import (
    Aggregate,
    Command,
    DatabaseModel,
    Domain,
    Entity,
    Event,
    Projection,
    ValueObject,
)
from protean.adapters.database.sqlalchemy import (
    MssqlDatabase,
    MysqlDatabase,
    PostgresqlDatabase,
    SqliteDatabase,
)
from protean.core.value_object import value_object_from_entity
from protean.exceptions import IncorrectUsageError
from protean.fields import (
    Custom,
    Decimal,
    HasMany,
    Identifier,
    Reference,
    String,
    field,
)
from protean.fields import ValueObject as ValueObjectField
from tests.shared import MARIADB_URI, MSSQL_URI, MYSQL_URI, POSTGRES_URI

pytestmark = pytest.mark.no_test_domain

PROVIDERS = {
    "sqlite": (SqliteDatabase, "sqlite:///:memory:"),
    "postgresql": (PostgresqlDatabase, POSTGRES_URI),
    "mysql": (MysqlDatabase, MYSQL_URI),
    "mariadb": (MysqlDatabase, MARIADB_URI),
    "mssql": (MssqlDatabase, MSSQL_URI),
}
ROUNDING = ["mysql", "mariadb", "mssql"]


class Money(ValueObject):
    amount: decimal.Decimal


class Product(Aggregate):
    price: decimal.Decimal


class OptionalProduct(Aggregate):
    price: decimal.Decimal | None = None


class ProductWithChoices(Aggregate):
    price: decimal.Decimal = field(
        choices=[decimal.Decimal("1.50"), decimal.Decimal("2.50")]
    )


class Order(Aggregate):
    name = String(max_length=50)
    lines = HasMany("OrderLine")


class OrderLine(Entity, part_of=Order):
    price: decimal.Decimal


class PriceList(Projection):
    code = Identifier(identifier=True)
    price: decimal.Decimal


class WholeAmount(Aggregate):
    amount: decimal.Decimal = field(precision=19, scale=0)


class Invoice(Aggregate):
    total = ValueObjectField(Money)


class Shipment(Aggregate):
    # The copy keeps no ``precision`` and ``scale`` of its source.
    item = ValueObjectField(value_object_from_entity(WholeAmount, exclude={"id"}))


class Rate(Aggregate):
    value = Decimal(identifier=True)


class Quote(Aggregate):
    rate = Reference(Rate)


class RenamedLinkQuote(Aggregate):
    rate = Reference(Rate, referenced_as="value")


class SizedPair(Aggregate):
    price = Custom(decimal.Decimal | None, precision=19, scale=4)


class SeveralTypes(Aggregate):
    price = Custom(decimal.Decimal | int)


class Weight:
    def __init__(self, grams):
        self.grams = grams


def dump_weight(weight: Weight) -> decimal.Decimal:
    return decimal.Decimal(weight.grams)


class Parcel(Aggregate):
    weight: Weight = field(converter=Weight, serializer=dump_weight)


class TypedParcelModel(DatabaseModel, part_of=Parcel):
    weight = Column(Numeric(12, 3))


class Basket(Aggregate):
    prices: list[decimal.Decimal]
    discounts: set[decimal.Decimal]
    rates: dict[str, decimal.Decimal]


class SetPrice(Command, part_of=Basket):
    price: decimal.Decimal


class PriceSet(Event, part_of=Basket):
    price: decimal.Decimal


class TypedProductModel(DatabaseModel, part_of=Product):
    price = Column(Numeric(30, 10))


def on(dialects):
    """Parametrize over ``dialects`` with ids that are not test markers.

    The suite skips any test whose keywords include ``mysql`` and the like, and
    a bare dialect name as a parameter id is such a keyword.
    """
    return pytest.mark.parametrize(
        "dialect", dialects, ids=[f"on-{dialect}" for dialect in dialects]
    )


def column_types(dialect, element, *others, model=None):
    """Return the compiled type of each column of ``element`` on ``dialect``."""
    domain = Domain(
        name="Unsized decimals",
        config={"databases": {"default": {"provider": "memory"}}},
    )
    try:
        for cls in (element, *others, *([model] if model else [])):
            domain.register(cls)
        domain.init(traverse=False)
        provider_cls, uri = PROVIDERS[dialect]
        provider = provider_cls(
            name=dialect,
            domain=domain,
            config={"provider": dialect, "database_uri": uri},
        )
        with domain.domain_context():
            args = (element, model) if model else (element,)
            table = provider.model_for(*args).__table__
        return {
            name: column.type.compile(dialect=provider._engine.dialect)
            for name, column in table.c.items()
        }
    finally:
        domain.close()


class TestRefusal:
    @on(ROUNDING)
    @pytest.mark.parametrize(
        ("element", "others", "attribute"),
        [
            (Product, (), "price"),
            (OptionalProduct, (), "price"),
            (ProductWithChoices, (), "price"),
            (OrderLine, (Order,), "price"),
            (PriceList, (), "price"),
            (Invoice, (), "total_amount"),
            (Shipment, (), "item_amount"),
            (Rate, (), "value"),
        ],
        ids=[
            "aggregate",
            "optional",
            "choices",
            "entity",
            "projection",
            "value-object",
            "value-object-from-entity",
            "identifier",
        ],
    )
    def test_a_stored_decimal_with_neither_raises(
        self, dialect, element, others, attribute
    ):
        with pytest.raises(IncorrectUsageError) as exc:
            column_types(dialect, element, *others)

        message = str(exc.value)
        assert f"Field '{attribute}' on '{element.__name__}'" in message
        assert "no precision and scale" in message

    @pytest.mark.parametrize(
        ("dialect", "database"),
        [("mysql", "MySQL"), ("mariadb", "MariaDB"), ("mssql", "SQL Server")],
        ids=["on-mysql", "on-mariadb", "on-mssql"],
    )
    def test_the_message_names_the_database_and_the_fix(self, dialect, database):
        with pytest.raises(IncorrectUsageError) as exc:
            column_types(dialect, Product)

        assert str(exc.value) == (
            "Field 'price' on 'Product' is a Decimal with no precision and scale. "
            f"{database} would round its value to a whole number. Declare both on "
            "the field 'price' of 'Product' (e.g. precision=19, scale=4)."
        )

    @on(ROUNDING)
    @pytest.mark.parametrize(
        ("element", "others", "source"),
        [
            (Invoice, (), "'amount' of 'Money'"),
            (Quote, (Rate,), "'value' of 'Rate'"),
            (RenamedLinkQuote, (Rate,), "'value' of 'Rate'"),
        ],
        ids=["value-object", "link", "link-with-the-name-of-its-target"],
    )
    def test_the_message_names_the_field_that_gives_the_type(
        self, dialect, element, others, source
    ):
        with pytest.raises(IncorrectUsageError) as exc:
            column_types(dialect, element, *others)

        message = str(exc.value)
        assert f"which takes its type from the field {source}, is a Decimal" in message
        assert f"Declare both on the field {source}" in message

    @on(ROUNDING)
    def test_a_generated_value_object_is_written_by_hand(self, dialect):
        with pytest.raises(IncorrectUsageError) as exc:
            column_types(dialect, Shipment)

        message = str(exc.value)
        assert (
            "value_object_from_entity() built 'WholeAmountValueObject' and copies "
            "neither number. Write that value object by hand" in message
        )

    @on(ROUNDING)
    @pytest.mark.parametrize(
        ("element", "reason"),
        [(SeveralTypes, "holds several types"), (Parcel, "has a serializer")],
        ids=["several-types", "serializer"],
    )
    def test_a_field_that_takes_neither_number_needs_a_custom_model(
        self, dialect, element, reason
    ):
        with pytest.raises(IncorrectUsageError) as exc:
            column_types(dialect, element)

        message = str(exc.value)
        assert reason in message
        assert "Declare the column's type in a custom database model." in message
        assert "Declare both" not in message

    @on(ROUNDING)
    def test_a_model_that_only_renames_the_column_raises(self, dialect):
        database_type = "mssql" if dialect == "mssql" else "mysql"

        class RenamedProductModel(
            DatabaseModel, part_of=Product, database_type=database_type
        ):
            price = Column("unit_price")

        with pytest.raises(IncorrectUsageError, match="Field 'price' on 'Product'"):
            column_types(dialect, Product, model=RenamedProductModel)


class TestAcceptedDeclarations:
    @on(["sqlite", "postgresql"])
    def test_the_other_databases_build_a_bare_numeric(self, dialect):
        assert column_types(dialect, Product)["price"] == "NUMERIC"

    @on(list(PROVIDERS))
    def test_a_scale_of_zero_builds(self, dialect):
        assert column_types(dialect, WholeAmount)["amount"] == "NUMERIC(19, 0)"

    @on(list(PROVIDERS))
    def test_a_type_that_accepts_none_keeps_both_numbers(self, dialect):
        assert column_types(dialect, SizedPair)["price"] == "NUMERIC(19, 4)"

    @on(list(PROVIDERS))
    def test_collection_items_and_messages_need_neither(self, dialect):
        types = column_types(dialect, Basket, SetPrice, PriceSet)

        assert {"prices", "discounts", "rates"} <= set(types)

    @on(ROUNDING)
    def test_a_model_that_declares_the_column_type_builds(self, dialect):
        types = column_types(dialect, Product, model=TypedProductModel)

        assert types["price"] == "NUMERIC(30, 10)"

    @on(ROUNDING)
    def test_a_model_that_types_a_serialized_decimal_builds(self, dialect):
        types = column_types(dialect, Parcel, model=TypedParcelModel)

        assert types["weight"] == "NUMERIC(12, 3)"
