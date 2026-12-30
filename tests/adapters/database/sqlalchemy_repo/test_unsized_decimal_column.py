"""MySQL, MariaDB and SQL Server refuse a ``Decimal`` column with no ``precision`` and ``scale``.

Each test builds its provider against a memory-backed domain, with no database
connection. The live round trip is in ``postgresql/``.
"""

import decimal
from typing import Annotated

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
from protean.core.value_object import _value_object_from_entity
from protean.exceptions import IncorrectUsageError
from protean.fields import Decimal, FieldSpec, Reference, auto, computed, field
from tests.shared import MARIADB_URI, MSSQL_URI, MYSQL_URI, POSTGRES_URI
from tests.support.ddl import unquoted_collations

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


type Amount = Annotated[decimal.Decimal, field(precision=19, scale=4)]


class ComputedPrice(Aggregate):
    quantity: int

    @computed
    def price(self) -> decimal.Decimal:
        return decimal.Decimal(self.quantity)


class SizedComputedPrice(Aggregate):
    quantity: int

    @computed
    def price(self) -> Amount:
        return decimal.Decimal(self.quantity)


class OptionalProduct(Aggregate):
    price: decimal.Decimal | None = None


class ProductWithChoices(Aggregate):
    price: decimal.Decimal = field(
        choices=[decimal.Decimal("1.50"), decimal.Decimal("2.50")]
    )


class Order(Aggregate):
    name: str | None = field(max_length=50, default=None)
    lines: list["OrderLine"] = field(default_factory=list)


class OrderLine(Entity, part_of=Order):
    price: decimal.Decimal


class PriceList(Projection):
    code: str = auto(identifier=True)
    price: decimal.Decimal


class WholeAmount(Aggregate):
    amount: decimal.Decimal = field(precision=19, scale=0)


class Invoice(Aggregate):
    total: Money | None = None


class AnnotatedInvoice(Aggregate):
    total: Money


class RenamedPrice(Aggregate):
    price = Decimal(referenced_as="unit_price")


# The copy keeps no ``precision`` and ``scale`` of its source.
WholeAmountCopy = _value_object_from_entity(WholeAmount, exclude={"id"})


class Shipment(Aggregate):
    item: WholeAmountCopy | None = None


class Rate(Aggregate):
    value = Decimal(identifier=True)


class Quote(Aggregate):
    rate = Reference(Rate)


class RenamedLinkQuote(Aggregate):
    rate = Reference(Rate, referenced_as="value")


class SizedPair(Aggregate):
    price: decimal.Decimal | None = field(precision=19, scale=4, default=None)


# An annotation refuses a union of several types, and ``FieldSpec`` accepts one.
class SeveralTypes(Aggregate):
    price = FieldSpec(decimal.Decimal | int)


class IntegerFirst(Aggregate):
    price = FieldSpec(int | decimal.Decimal)


class TextFirst(Aggregate):
    price = FieldSpec(str | decimal.Decimal)


class IntegerOrText(Aggregate):
    price = FieldSpec(int | str)


class IntegerFirstModel(DatabaseModel, part_of=IntegerFirst):
    price = Column(Numeric(12, 3))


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
            (RenamedPrice, (), "unit_price"),
            (Invoice, (), "total_amount"),
            (AnnotatedInvoice, (), "total_amount"),
            (Shipment, (), "item_amount"),
            (Rate, (), "value"),
        ],
        ids=[
            "aggregate",
            "optional",
            "choices",
            "entity",
            "projection",
            "referenced-as",
            "value-object",
            "annotated-value-object",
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
            (RenamedPrice, (), "'price' of 'RenamedPrice'"),
            (Invoice, (), "'amount' of 'Money'"),
            (AnnotatedInvoice, (), "'amount' of 'Money'"),
            (Quote, (Rate,), "'value' of 'Rate'"),
            (RenamedLinkQuote, (Rate,), "'value' of 'Rate'"),
        ],
        ids=[
            "referenced-as",
            "value-object",
            "annotated-value-object",
            "link",
            "link-with-the-name-of-its-target",
        ],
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
    def test_a_computed_field_takes_both_from_a_shared_return_type(self, dialect):
        with pytest.raises(IncorrectUsageError) as exc:
            column_types(dialect, ComputedPrice)

        assert str(exc.value).endswith(
            "Annotate the `@computed` method 'price' of 'ComputedPrice' with a "
            "shared type that sets both, as in `type Amount = "
            "Annotated[Decimal, field(precision=19, scale=4)]`."
        )
        assert "NUMERIC(19, 4)" in str(column_types(dialect, SizedComputedPrice))

    @on(ROUNDING)
    def test_a_generated_value_object_is_written_by_hand(self, dialect):
        with pytest.raises(IncorrectUsageError) as exc:
            column_types(dialect, Shipment)

        message = str(exc.value)
        assert (
            "Protean built 'WholeAmountValueObject' from an entity and copies "
            "neither number. Write that value object by hand, and declare both on "
            "its field 'amount' (e.g. precision=19, scale=4)." in message
        )

    @on(ROUNDING)
    @pytest.mark.parametrize(
        ("element", "reason"),
        [
            (
                SeveralTypes,
                (
                    "The field 'price' of 'SeveralTypes' holds several types, so it "
                    "takes neither number."
                ),
            ),
            (
                IntegerFirst,
                (
                    "The field 'price' of 'IntegerFirst' holds several types, so it "
                    "takes neither number."
                ),
            ),
            (
                Parcel,
                (
                    "The field 'weight' of 'Parcel' has a serializer, so it takes "
                    "neither number."
                ),
            ),
        ],
        ids=["decimal-first", "integer-first", "serializer"],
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

    @pytest.mark.parametrize(
        ("dialect", "database"),
        [("mysql", "MySQL"), ("mariadb", "MariaDB"), ("mssql", "SQL Server")],
        ids=["on-mysql", "on-mariadb", "on-mssql"],
    )
    def test_the_message_names_an_integer_column(self, dialect, database):
        with pytest.raises(IncorrectUsageError) as exc:
            column_types(dialect, IntegerFirst)

        assert str(exc.value).startswith(
            f"Field 'price' on 'IntegerFirst' can hold a Decimal, and {database} "
            "would store it in an integer column, which keeps no digits after the "
            "decimal point. The field 'price' of 'IntegerFirst' holds several types"
        )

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
    @on(["postgresql"])
    def test_postgresql_builds_a_bare_numeric(self, dialect):
        assert column_types(dialect, Product)["price"] == "NUMERIC"

    @on([name for name in PROVIDERS if name != "sqlite"])
    def test_a_scale_of_zero_builds(self, dialect):
        assert column_types(dialect, WholeAmount)["amount"] == "NUMERIC(19, 0)"

    @on([name for name in PROVIDERS if name != "sqlite"])
    def test_a_type_that_accepts_none_keeps_both_numbers(self, dialect):
        assert column_types(dialect, SizedPair)["price"] == "NUMERIC(19, 4)"

    @on(["sqlite"])
    @pytest.mark.parametrize(
        ("element", "attribute"),
        [(Product, "price"), (WholeAmount, "amount"), (SizedPair, "price")],
        ids=["bare", "scale-of-zero", "sized-and-optional"],
    )
    def test_sqlite_stores_exact_text(self, dialect, element, attribute):
        column_type = column_types(dialect, element)[attribute]

        assert unquoted_collations(column_type) == "VARCHAR COLLATE protean_decimal"

    @on(list(PROVIDERS))
    def test_collection_items_and_messages_need_neither(self, dialect):
        types = column_types(dialect, Basket, SetPrice, PriceSet)

        assert {"prices", "discounts", "rates"} <= set(types)

    @on(ROUNDING)
    def test_a_model_that_declares_the_column_type_builds(self, dialect):
        types = column_types(dialect, Product, model=TypedProductModel)

        assert types["price"] == "NUMERIC(30, 10)"

    @on(ROUNDING)
    def test_a_union_stored_as_text_builds(self, dialect):
        text = "VARCHAR(max)" if dialect == "mssql" else "TEXT"

        assert column_types(dialect, TextFirst)["price"] == text

    @on(ROUNDING)
    def test_a_union_with_no_decimal_builds(self, dialect):
        assert column_types(dialect, IntegerOrText)["price"] == "INTEGER"

    @on(ROUNDING)
    def test_a_model_that_types_an_integer_first_union_builds(self, dialect):
        types = column_types(dialect, IntegerFirst, model=IntegerFirstModel)

        assert types["price"] == "NUMERIC(12, 3)"

    @on(ROUNDING)
    def test_a_model_that_types_a_serialized_decimal_builds(self, dialect):
        types = column_types(dialect, Parcel, model=TypedParcelModel)

        assert types["weight"] == "NUMERIC(12, 3)"
