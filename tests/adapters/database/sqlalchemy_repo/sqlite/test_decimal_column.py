"""A SQLite ``Decimal`` column holds exact text that sorts and compares by number."""

from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import (
    Column,
    Integer,
    MetaData,
    Numeric,
    String,
    Table,
    create_engine,
    event,
    select,
    text,
)
from sqlalchemy.dialects import sqlite
from sqlalchemy.exc import OperationalError, StatementError
from sqlalchemy.pool import NullPool
from sqlalchemy.schema import CreateIndex, CreateTable

from protean import Aggregate, DatabaseModel, Index, ValueObject
from protean.adapters.database.sqlalchemy import (
    _compare_decimal_text,
    _DecimalText,
    render_index_ddl,
)
from protean.exceptions import ValidationError
from protean.fields import ValueObject as ValueObjectField
from protean.fields import field
from protean.utils.query import F, Q
from tests.shared import provider_adapter
from tests.support.ddl import unquoted_collations

pytestmark = pytest.mark.sqlite

# In ascending order.
AMOUNTS = ["-3.1", "1E-11", "9", "10.50", "123456789012345.1234"]


class Money(ValueObject):
    amount: Decimal | None = None


class Invoice(
    Aggregate,
    indexes=[
        Index("total"),
        Index("discount", where=Q(total__gt=Decimal("5.5"))),
        Index("rounded", where=Q(rounded__gt=5)),
        Index("rate", where=Q(paid__amount__gt=Decimal("7.5"))),
        Index("tax"),
    ],
):
    total: Decimal
    discount: Decimal | None = None
    fee: Decimal | None = field(default=None, precision=19, scale=4)
    number: Decimal | None = field(default=None, unique=True)
    note: str | None = None
    rate: float | None = None
    rounded: int | None = None
    tax: Decimal | None = None
    paid = ValueObjectField(Money)


@pytest.fixture
def repository(test_domain):
    test_domain.register(Invoice)
    test_domain.init(traverse=False)
    provider = provider_adapter(test_domain, "default")
    repository = test_domain.repository_for(Invoice)
    _ = repository._dao
    provider._metadata.create_all(provider._engine)
    return repository


@pytest.fixture
def engine(test_domain, repository):
    return provider_adapter(test_domain, "default")._engine


def totals(query):
    """Return the text of each total that ``query`` finds, in order."""
    return [str(invoice.total) for invoice in query.all().items]


class TestColumnDefinition:
    @pytest.mark.parametrize("name", ["total", "discount", "fee", "number"])
    def test_each_decimal_column_holds_text_with_the_decimal_collation(
        self, repository, engine, name
    ):
        table = repository._dao.database_model_cls.__table__
        assert isinstance(table.columns[name].type, _DecimalText)

        ddl = unquoted_collations(str(CreateTable(table).compile(engine)))
        line = next(
            line for line in ddl.splitlines() if line.strip().startswith(f"{name} ")
        )
        assert "VARCHAR COLLATE protean_decimal" in line

    def test_a_text_column_keeps_the_default_collation(self, repository):
        column = repository._dao.database_model_cls.__table__.columns["note"]
        assert column.type.collation is None

    def test_a_column_type_of_a_custom_model_is_kept(self, test_domain):
        class Quote(Aggregate):
            price: Decimal

        class QuoteModel(DatabaseModel):
            price = Column(Numeric(10, 2))

        test_domain.register(Quote)
        test_domain.register(QuoteModel, part_of=Quote)
        test_domain.init(traverse=False)

        model_cls = test_domain.repository_for(Quote)._dao.database_model_cls
        provider = provider_adapter(test_domain, "default")
        provider._metadata.create_all(provider._engine)

        assert isinstance(model_cls.__table__.columns["price"].type, Numeric)


class TestSort:
    @pytest.fixture(autouse=True)
    def invoices(self, repository):
        for amount in ["10.50", "9", "-3.1", "123456789012345.1234", "1E-11"]:
            repository.add(
                Invoice(total=Decimal(amount), paid=Money(amount=Decimal(amount)))
            )

    def test_ascending_sort_follows_the_number(self, repository):
        assert totals(repository.query.order_by("total")) == AMOUNTS

    def test_descending_sort_follows_the_number(self, repository):
        assert totals(repository.query.order_by("-total")) == AMOUNTS[::-1]

    def test_a_value_object_field_sorts_by_number(self, repository):
        assert totals(repository.query.order_by("paid__amount")) == AMOUNTS

    def test_the_declared_index_provides_the_sort_order(self, engine):
        with engine.connect() as connection:
            plan = connection.execute(
                text("EXPLAIN QUERY PLAN SELECT total FROM invoice ORDER BY total")
            ).all()

        details = [row[3] for row in plan]
        assert details == ["SCAN invoice USING COVERING INDEX ix_invoice_total"]


def test_a_sort_on_an_optional_decimal_places_none_last(repository):
    for discount in ["10", None, "9"]:
        repository.add(
            Invoice(total=Decimal(1), discount=discount and Decimal(discount))
        )

    found = repository.query.order_by("discount").all().items

    assert [invoice.discount for invoice in found] == [Decimal(9), Decimal(10), None]


class TestFilter:
    @pytest.fixture(autouse=True)
    def invoices(self, repository):
        for amount in AMOUNTS:
            repository.add(
                Invoice(
                    total=Decimal(amount),
                    discount=Decimal("9.50"),
                    rate=float(amount),
                    paid=Money(amount=Decimal(amount)),
                )
            )

    @pytest.mark.parametrize(
        ("lookup", "expected"),
        [
            ({"total": Decimal("10.5")}, ["10.50"]),
            ({"total": Decimal("10.500")}, ["10.50"]),
            ({"total": 10.5}, ["10.50"]),
            ({"total": "10.5"}, ["10.50"]),
            ({"total": 9}, ["9"]),
            ({"total": Decimal("123456789012345.1234")}, ["123456789012345.1234"]),
            ({"total": Decimal("123456789012345.1235")}, []),
            ({"total": Decimal("0.00000000001")}, ["1E-11"]),
            ({"total__in": [Decimal("10.5"), 9, None]}, ["9", "10.50"]),
            ({"total__gt": Decimal("9.0")}, ["10.50", "123456789012345.1234"]),
            ({"total__gte": Decimal("9.0")}, ["9", "10.50", "123456789012345.1234"]),
            ({"total__lt": Decimal("9.0")}, ["-3.1", "1E-11"]),
            ({"total__lte": Decimal("9.0")}, ["-3.1", "1E-11", "9"]),
            ({"total": "abc"}, []),
            ({"total__gt": "9.0"}, ["10.50", "123456789012345.1234"]),
            ({"total__in": [9, "10.5"]}, ["9", "10.50"]),
            ({"total__in": ["10.5", Decimal(9)]}, ["9", "10.50"]),
            ({"total__in": [Decimal(9), "10.5"]}, ["9", "10.50"]),
            ({"total__in": [Decimal(9), "abc"]}, ["9"]),
            ({"total__gt": F("discount")}, ["10.50", "123456789012345.1234"]),
            ({"paid__amount__gte": 10}, ["10.50", "123456789012345.1234"]),
            ({"total__gt": Decimal("-Infinity")}, AMOUNTS),
            ({"total__lt": Decimal("-Infinity")}, []),
            ({"total__gt": Decimal("Infinity")}, []),
            ({"total__lt": Decimal("Infinity")}, AMOUNTS),
            ({"total__lte": float("inf")}, AMOUNTS),
            ({"total": Decimal("Infinity")}, []),
            ({"total": Decimal("NaN")}, []),
            ({"total__gt": Decimal("NaN")}, []),
            ({"total__lt": Decimal("NaN")}, []),
            ({"total__in": [Decimal("NaN"), Decimal(9)]}, ["9"]),
        ],
    )
    def test_a_lookup_compares_numbers(self, repository, lookup, expected):
        assert totals(repository.query.filter(**lookup).order_by("total")) == expected

    @pytest.mark.parametrize(
        ("lookup", "expected"),
        [
            ({"total__contains": "0.5"}, ["10.50"]),
            ({"total__icontains": "0.5"}, ["10.50"]),
            ({"total__contains": ".5"}, ["10.50"]),
            ({"total__startswith": "10"}, ["10.50"]),
            ({"total__startswith": "1E"}, ["1E-11"]),
            ({"total__iexact": "1e-11"}, ["1E-11"]),
            ({"total__iexact": "10.5"}, []),
            ({"total__endswith": ".1"}, ["-3.1"]),
            ({"total__endswith": ".5"}, []),
            ({"total__contains": Decimal("0.5")}, ["10.50"]),
        ],
    )
    def test_a_text_lookup_searches_the_stored_text(self, repository, lookup, expected):
        assert totals(repository.query.filter(**lookup)) == expected

    def test_an_exact_filter_uses_the_declared_index(self, repository, engine):
        statements = []

        def capture(conn, cursor, statement, parameters, context, executemany):
            statements.append((statement, parameters))

        event.listen(engine, "before_cursor_execute", capture)
        try:
            query = repository.query.filter(total=Decimal("10.5"))
            assert totals(query.order_by("total")) == ["10.50"]
        finally:
            event.remove(engine, "before_cursor_execute", capture)

        filters = [found for found in statements if "WHERE" in found[0]]
        assert filters
        statement, parameters = filters[0]
        with engine.connect() as connection:
            plan = connection.exec_driver_sql(
                f"EXPLAIN QUERY PLAN {statement}", parameters
            ).all()
        assert [row[3] for row in plan] == [
            "SEARCH invoice USING INDEX ix_invoice_total (total=?)"
        ]


def test_raw_sql_names_the_collation_to_compare_a_function_result(repository, engine):
    for amount in ["9", "10.50", "500"]:
        repository.add(Invoice(total=Decimal(amount)))

    query = "SELECT total FROM invoice WHERE coalesce(total, '0') {} < '100'"
    with engine.connect() as connection:
        named = connection.execute(text(query.format("COLLATE protean_decimal")))
        assert sorted(named.scalars()) == ["10.50", "9"]
        unnamed = connection.execute(text(query.format("")))
        # As text, "9" sorts after "100".
        assert unnamed.scalars().all() == ["10.50"]


class TestStoredValue:
    def test_the_column_holds_the_text_of_the_value(self, repository, engine):
        repository.add(Invoice(total=Decimal("10.50"), discount=Decimal("1E-11")))

        with engine.connect() as connection:
            row = connection.execute(
                text("SELECT total, typeof(total), discount, fee FROM invoice")
            ).one()

        assert tuple(row) == ("10.50", "text", "1E-11", None)

    def test_update_all_writes_a_float_as_its_shortest_text(self, repository, engine):
        repository.add(Invoice(total=Decimal(1)))

        repository._dao.update_all(Q(total=1), {"total": 0.1})

        with engine.connect() as connection:
            stored = connection.execute(text("SELECT total FROM invoice")).scalar_one()
        assert stored == "0.1"

    @pytest.mark.parametrize(
        ("expression", "expected"),
        [
            (lambda total, discount: total + 1, "10"),
            (lambda total, discount: 1 + total, "10"),
            (lambda total, discount: total + Decimal("1.5"), "10.5"),
            (lambda total, discount: total + discount, "11.5"),
            (lambda total, discount: total + discount + 1, "12.5"),
            (lambda total, discount: total - 1, "8"),
            (lambda total, discount: 1 - total, "-8"),
            (lambda total, discount: total * discount, "22.5"),
            (lambda total, discount: total / 2, "4.5"),
            (lambda total, discount: total % 2, "1"),
            (lambda total, discount: -total, "-9"),
        ],
    )
    def test_update_all_computes_an_arithmetic_expression(
        self, repository, expression, expected
    ):
        repository.add(Invoice(total=Decimal(9), discount=Decimal("2.5")))
        model = repository._dao.database_model_cls

        repository._dao.update_all(
            Q(total=9), {"total": expression(model.total, model.discount)}
        )

        (invoice,) = repository.query.all().items
        assert invoice.total == Decimal(expected)

    def test_an_arithmetic_result_compares_as_a_number(self, repository, engine):
        for amount in ["9", "10.50", "500"]:
            repository.add(Invoice(total=Decimal(amount)))
        total = repository._dao.database_model_cls.total

        with engine.connect() as connection:
            found = connection.scalars(select(total).where(total * 2 < 100)).all()
            incremented = connection.scalars(select(total + 1).where(total == 9)).one()

        assert sorted(found) == [Decimal(9), Decimal("10.50")]
        assert incremented == Decimal(10)

    @pytest.mark.parametrize("field_name", ["total", "discount"])
    @pytest.mark.parametrize("value", ["NaN", "Infinity", "-Infinity"])
    def test_update_all_refuses_a_value_that_is_not_finite(
        self, repository, field_name, value
    ):
        repository.add(Invoice(total=Decimal(1), discount=Decimal(2)))

        with pytest.raises(StatementError, match="holds only finite numbers"):
            repository._dao.update_all(Q(total=1), {field_name: Decimal(value)})

        (invoice,) = repository.query.all().items
        assert (invoice.total, invoice.discount) == (Decimal(1), Decimal(2))

    def test_a_unique_decimal_refuses_an_equal_number_with_other_digits(
        self, repository
    ):
        repository.add(Invoice(total=Decimal(1), number=Decimal("1.0")))

        with pytest.raises(ValidationError) as refused:
            repository.add(Invoice(total=Decimal(2), number=Decimal("1.00")))

        assert "number" in refused.value.messages
        assert totals(repository.query) == ["1"]


class TestConnections:
    def test_each_connection_of_the_pool_can_filter_and_sort(self, repository, engine):
        repository.add(Invoice(total=Decimal("10.50")))
        query = text("SELECT total FROM invoice WHERE total = '10.5' ORDER BY total")

        with engine.connect() as first, engine.connect() as second:
            assert (
                first.connection.dbapi_connection
                is not second.connection.dbapi_connection
            )
            assert first.execute(query).scalars().all() == ["10.50"]
            assert second.execute(query).scalars().all() == ["10.50"]

    def test_a_connection_without_the_collation_cannot_compare_the_column(
        self, test_domain, repository, plain_engine
    ):
        repository.add(Invoice(total=Decimal("10.50"), rounded=1))

        with plain_engine.connect() as connection:
            for condition in [
                "1 = 1",
                "total IS NOT NULL",
                "fee IS NULL",
                "tax IS NULL",
                "number IS NULL",
                "total LIKE '10%'",
            ]:
                rows = connection.execute(
                    text(f"SELECT total FROM invoice WHERE {condition}")
                )
                assert rows.scalars().all() == ["10.50"]

        for statement in [
            "SELECT total FROM invoice ORDER BY total",
            "SELECT total FROM invoice GROUP BY total",
            "SELECT DISTINCT total FROM invoice",
            "SELECT MIN(total) FROM invoice",
            "SELECT MAX(total) FROM invoice",
            "SELECT total FROM invoice WHERE total = '10.50'",
            "SELECT total FROM invoice WHERE tax IS NOT NULL",
            "SELECT total FROM invoice WHERE number IS NOT NULL",
            "SELECT a.id FROM invoice a JOIN invoice b ON a.total = b.total",
            "CREATE INDEX ix_fee ON invoice (fee)",
            "REINDEX",
            "ANALYZE",
            "PRAGMA integrity_check",
            "VACUUM",
            "CREATE TABLE copied AS SELECT * FROM invoice",
            "ALTER TABLE invoice RENAME COLUMN note TO remark",
            "UPDATE invoice SET rate = 1",
            f"INSERT INTO invoice (id, total, _version) VALUES ('{uuid4()}', '1', 0)",
            "UPDATE invoice SET total = '2'",
            "DELETE FROM invoice WHERE rounded = 1",
        ]:
            with (
                plain_engine.connect() as connection,
                pytest.raises(OperationalError, match="no such collation sequence"),
            ):
                connection.execute(text(statement))

        with plain_engine.begin() as connection:
            connection.execute(text("DELETE FROM invoice"))
        assert totals(repository.query) == []

    @pytest.fixture
    def plain_engine(self, database_uri):
        """Yield an engine that registers no collation."""
        # An earlier ``IS NULL`` on a connection makes a later ``IS NOT NULL`` work.
        engine = create_engine(database_uri, poolclass=NullPool)
        yield engine
        engine.dispose()


class TestPartialIndexPredicate:
    def test_a_decimal_value_is_quoted_text_in_the_database(self, repository, engine):
        with engine.connect() as connection:
            statement = connection.execute(
                text("SELECT sql FROM sqlite_master WHERE name = 'ix_invoice_discount'")
            ).scalar_one()

        assert statement.endswith("WHERE total > '5.5'")

    def test_rendered_ddl_quotes_a_decimal_value_and_no_integer(self):
        ddl = render_index_ddl(Invoice, "sqlite")

        assert [line.partition("WHERE ")[2] for line in ddl if "WHERE" in line] == [
            "total > '5.5'",
            "rounded > 5",
            "paid_amount > '7.5'",
        ]

    @pytest.mark.parametrize(
        ("column", "condition"),
        [
            (Column(Numeric(10, 2)), "price > 1.5"),
            (Column("price_text", String), "price_text > 1.5"),
            (Column("cost"), "cost > '1.5'"),
        ],
    )
    def test_rendered_ddl_matches_the_index_of_a_custom_model(
        self, test_domain, column, condition
    ):
        class Offer(
            Aggregate, indexes=[Index("id", where=Q(price__gt=Decimal("1.5")))]
        ):
            price: Decimal

        class OfferModel(DatabaseModel):
            price = column

        test_domain.register(Offer)
        test_domain.register(OfferModel, part_of=Offer, database_type="sqlite")
        test_domain.init(traverse=False)
        table = test_domain.repository_for(Offer)._dao.database_model_cls.__table__
        table.metadata.create_all(provider_adapter(test_domain, "default")._engine)
        (index,) = table.indexes

        with test_domain.domain_context():
            (rendered,) = render_index_ddl(Offer, "sqlite")

        assert rendered.partition(" WHERE ")[2] == condition
        assert rendered == str(CreateIndex(index).compile(dialect=sqlite.dialect()))

    def test_rendered_ddl_for_postgresql_leaves_a_decimal_unquoted(self):
        ddl = render_index_ddl(Invoice, "postgresql")

        assert "CREATE INDEX ix_invoice_discount" in "\n".join(ddl)
        assert any(line.endswith("WHERE total > 5.5") for line in ddl)


class TestCompareDecimalText:
    @pytest.mark.parametrize(
        ("left", "right", "expected"),
        [
            ("9", "10.50", -1),
            ("10.50", "9", 1),
            ("1.0", "1.00", 0),
            ("-0", "0", 0),
            ("1E-11", "0.00000000001", 0),
            ("-3.1", "1E-11", -1),
        ],
    )
    def test_numbers_compare_by_value(self, left, right, expected):
        assert _compare_decimal_text(left, right) == expected

    @pytest.mark.parametrize(
        "other", ["NaN", "sNaN", "Infinity", "-Infinity", "", "abc"]
    )
    def test_any_other_text_sorts_after_every_number(self, other):
        assert _compare_decimal_text(other, "123456789012345.1234") == 1
        assert _compare_decimal_text("-3.1", other) == -1
        assert _compare_decimal_text(other, other) == 0

    def test_two_other_texts_sort_as_text(self):
        assert _compare_decimal_text("abc", "abd") == -1
        assert _compare_decimal_text("sNaN", "NaN") == 1


class TestNumericColumn:
    """The table predates the text column, so it holds a float."""

    @pytest.fixture
    def legacy(self):
        return Table(
            "legacy",
            MetaData(),
            Column("id", Integer),
            Column("total", _DecimalText()),
        )

    @pytest.fixture
    def connection(self, engine):
        with engine.connect() as connection:
            connection.execute(
                text("CREATE TEMP TABLE legacy (id INTEGER, total NUMERIC)")
            )
            connection.execute(
                text(
                    "INSERT INTO legacy VALUES (1, 10.5), (2, 9), (3, 0.1), (4, 1E-11)"
                )
            )
            yield connection

    @staticmethod
    def found(connection, legacy, *conditions):
        query = legacy.select().where(*conditions).order_by(legacy.c.total)
        return [str(value) for value in connection.execute(query).scalars("total")]

    def test_a_number_loads_with_its_shortest_digits(self, connection, legacy):
        assert self.found(connection, legacy) == ["1E-11", "0.1", "9", "10.5"]

    def test_a_filter_compares_numbers(self, connection, legacy):
        total = legacy.c.total

        assert self.found(connection, legacy, total > 8) == ["9", "10.5"]
        assert self.found(connection, legacy, total == Decimal("0.10")) == ["0.1"]

    @pytest.mark.parametrize("sign", ["", "-"])
    def test_an_infinite_bound_lies_beyond_every_number(self, connection, legacy, sign):
        total, bound = legacy.c.total, Decimal(f"{sign}Infinity")
        everything = ["1E-11", "0.1", "9", "10.5"]

        above = self.found(connection, legacy, total > bound)
        below = self.found(connection, legacy, total < bound)

        assert (above, below) == ((everything, []) if sign else ([], everything))

    def test_a_long_value_is_rounded_when_it_is_saved(self, connection, legacy):
        connection.execute(legacy.delete())
        connection.execute(
            legacy.insert().values(id=1, total=Decimal("123456789012345.1234"))
        )

        assert self.found(connection, legacy) == ["123456789012345.12"]
