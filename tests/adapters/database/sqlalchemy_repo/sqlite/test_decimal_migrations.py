"""Migrations give a SQLite ``Decimal`` column its collation, and later ones keep it."""

from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import Column, MetaData, String, Table, create_engine, event, text
from sqlalchemy.exc import IntegrityError

from protean.adapters.database.schema_migrator.autogenerate import (
    _decimal_columns,
    decimal_collation_reflected,
)
from protean.adapters.database.sqlalchemy import (
    DECIMAL_COLLATION,
    _register_decimal_collation,
)
from protean.exceptions import ValidationError
from tests.support.migrations import (
    MigrationsProject,
    assert_check_is_clean,
    execute,
    index_names,
    make_project,
    unique_constraints,
)

pytestmark = [pytest.mark.sqlite, pytest.mark.no_test_domain]

MODELS = Path(__file__).parents[4] / "support" / "migration_models"
INVOICE = MODELS / "invoice.py"
INVOICE_WITH_LONGER_NOTE = MODELS / "invoice_with_longer_note.py"
INVOICE_WITH_TEXT_TOTAL = MODELS / "invoice_with_text_total.py"
INVOICE_WITH_DECIMAL_TOTAL = MODELS / "invoice_with_decimal_total.py"
INVOICE_WITH_TAX = MODELS / "invoice_with_tax.py"
INVOICE_WITH_VARIANT_TOTAL_COLUMN = MODELS / "invoice_with_variant_total_column.py"
INVOICE_WITH_UPPER_CASE_COLLATION = MODELS / "invoice_with_upper_case_collation.py"
INVOICE_WITH_INDEXED_VARIANT_TOTAL = MODELS / "invoice_with_indexed_variant_total.py"

LONG = Decimal("123456789012345.1234")
INDEXES = {"ix_invoice_total", "ix_invoice_discount", "ix_invoice_total_desc"}

# The table of ``invoice.py`` with ``NUMERIC`` columns and two of its indexes.
NUMERIC_TABLE = [
    """
    CREATE TABLE invoice (
        note VARCHAR(50) NOT NULL,
        total NUMERIC NOT NULL,
        number NUMERIC NOT NULL,
        discount NUMERIC(30, 20),
        id VARCHAR(36) NOT NULL,
        _version INTEGER,
        PRIMARY KEY (id),
        UNIQUE (number)
    )
    """,
    "CREATE INDEX ix_invoice_total ON invoice (total)",
    "CREATE INDEX ix_invoice_discount ON invoice (discount) WHERE total > 5.5",
    "INSERT INTO invoice VALUES ('a', 10.50, 1, NULL, '1', 0)",
    "INSERT INTO invoice VALUES ('b', 9, 2.5, 0.25, '2', 0)",
    "INSERT INTO invoice VALUES ('c', 123456789012345.125, 3, NULL, '3', 0)",
]


@pytest.fixture
def url(tmp_path):
    return f"sqlite:///{tmp_path / 'shop.db'}"


@pytest.fixture
def project(tmp_path, monkeypatch, url):
    project = make_project(
        tmp_path, monkeypatch, {"default": {"provider": "sqlite", "database_uri": url}}
    )
    yield project
    project.forget_modules()


def migrate(project: MigrationsProject, model: Path, message: str) -> str:
    """Write and apply the migration to ``model``, and return its source."""
    project.copy_model(model)
    before = set(project.versions())
    project.run_ok("migrate", "-m", message)
    (written,) = set(project.versions()) - before
    project.run_ok("upgrade")
    return written.read_text(encoding="utf-8")


def assert_no_change(project: MigrationsProject) -> None:
    result = project.run_ok("migrate", "-m", "nothing")
    assert "No changes detected; no migration written." in result.output


def table_sql(url: str) -> str:
    return stored_sql(url, "invoice")


def index_sql(url: str, name: str) -> str:
    return stored_sql(url, name)


def stored_sql(url: str, name: str) -> str:
    """Return the statement that SQLite keeps for the table or index ``name``."""
    engine = create_engine(url)
    try:
        with engine.connect() as connection:
            return connection.execute(
                text("SELECT sql FROM sqlite_master WHERE name = :name"), {"name": name}
            ).scalar_one()
    finally:
        engine.dispose()


def add_invoices(project: MigrationsProject, *amounts: str) -> None:
    """Save one invoice per amount, which becomes its ``total`` and its ``number``."""
    with project.domain() as domain:
        invoice_cls = domain.registry.aggregates["domain.Invoice"].cls
        repository = domain.repository_for(invoice_cls)
        for amount in amounts:
            repository.add(invoice_cls(total=Decimal(amount), number=Decimal(amount)))


def stored(project: MigrationsProject, order_by: str) -> list[Decimal]:
    """Return the values of the field that ``order_by`` names, in that order."""
    with project.domain() as domain:
        invoice_cls = domain.registry.aggregates["domain.Invoice"].cls
        query = domain.repository_for(invoice_cls).query.order_by(order_by)
        return [getattr(invoice, order_by.lstrip("-")) for invoice in query.all().items]


class TestNumericTable:
    @pytest.fixture(autouse=True)
    def numeric_table(self, project, url):
        execute(url, *NUMERIC_TABLE)
        project.copy_model(INVOICE)
        project.run_ok("init")

    def test_the_table_loads_and_filters_before_the_conversion(self, project):
        with project.domain() as domain:
            invoice_cls = domain.registry.aggregates["domain.Invoice"].cls
            query = domain.repository_for(invoice_cls).query

            matched = query.filter(total=Decimal("10.5")).all().items
            above = query.filter(total__gt=Decimal(9)).order_by("total").all().items
            fractions = query.filter(discount=Decimal("0.25")).all().items

        assert [invoice.total for invoice in matched] == [Decimal("10.5")]
        assert [invoice.note for invoice in above] == ["a", "c"]
        assert [invoice.discount for invoice in fractions] == [Decimal("0.25")]

    def test_the_conversion_keeps_the_rows_and_makes_new_values_exact(
        self, project, url
    ):
        source = migrate(project, INVOICE, "exact decimals")

        assert "type_=sa.String(collation='protean_decimal')" in source
        assert "_DecimalText" not in source
        assert_no_change(project)
        assert_check_is_clean(project)

        totals = stored(project, "total")
        assert totals[:2] == [Decimal(9), Decimal("10.5")]
        assert totals[2] == Decimal(str(123456789012345.125))

        execute(url, "DELETE FROM invoice")
        add_invoices(project, str(LONG))
        assert stored(project, "total") == [LONG]

    def test_the_conversion_changes_no_value_that_a_float_holds(self, project, url):
        # SQLite 3.55.0 casts the second and third floats to text with more
        # decimal places than the value has.
        amounts = ["0.1", "4134311520.8435", "953225381443.753", "1E-11"]
        execute(
            url,
            "DELETE FROM invoice",
            *(
                f"INSERT INTO invoice VALUES ('n', {amount}, {amount}, NULL, '{i}', 0)"
                for i, amount in enumerate(amounts)
            ),
        )
        before = stored(project, "total")

        migrate(project, INVOICE, "exact decimals")

        expected = sorted(Decimal(amount) for amount in amounts)
        assert before == expected
        assert stored(project, "total") == expected
        assert stored(project, "number") == expected
        with project.domain() as domain:
            invoice_cls = domain.registry.aggregates["domain.Invoice"].cls
            query = domain.repository_for(invoice_cls).query
            for amount in amounts:
                (found,) = query.filter(total=Decimal(amount)).all().items
                assert found.total == Decimal(amount)

    def test_the_conversion_compares_text_in_a_partial_index(self, project, url):
        assert index_sql(url, "ix_invoice_discount").endswith("WHERE total > 5.5")

        migrate(project, INVOICE, "exact decimals")

        assert index_sql(url, "ix_invoice_discount").endswith("WHERE total > '5.5'")
        assert_check_is_clean(project)

        project.run_ok("downgrade", "-1")

        assert index_sql(url, "ix_invoice_discount").endswith("WHERE total > 5.5")

    def test_the_downgrade_restores_the_numeric_columns(self, project, url):
        migrate(project, INVOICE, "exact decimals")
        assert DECIMAL_COLLATION in table_sql(url)

        project.run_ok("downgrade", "-1")

        assert DECIMAL_COLLATION not in table_sql(url)
        assert "total NUMERIC NOT NULL" in table_sql(url)
        assert stored(project, "note") == ["a", "b", "c"]


class TestNewTable:
    @pytest.fixture(autouse=True)
    def applied(self, project):
        project.copy_model(INVOICE)
        project.run_ok("init")
        migrate(project, INVOICE, "initial")

    def test_a_generated_migration_gives_each_decimal_column_the_collation(
        self, project, url
    ):
        assert _decimal_columns(table_sql(url)) == {"total", "number", "discount"}
        assert_no_change(project)
        assert_check_is_clean(project)

    def test_a_change_to_another_column_keeps_each_collation(self, project, url):
        amounts = ["10.50", "9", "-3.1", str(LONG), "1E-11"]
        add_invoices(project, *amounts)

        source = migrate(project, INVOICE_WITH_LONGER_NOTE, "longer note")

        assert "batch_op.alter_column('note'" in source
        assert "'total'" not in source
        # The copy already keeps the text that this condition compares.
        assert "'ix_invoice_discount'" not in source.partition("def downgrade")[0]
        assert "note VARCHAR(100)" in table_sql(url)
        assert _decimal_columns(table_sql(url)) == {"total", "number", "discount"}
        expected = sorted(Decimal(amount) for amount in amounts)
        assert stored(project, "total") == expected
        assert stored(project, "-total") == expected[::-1]
        assert stored(project, "number") == expected
        assert stored(project, "-number") == expected[::-1]
        assert index_names(url, "invoice") >= INDEXES
        assert ["number"] in unique_constraints(url, "invoice").values()
        assert_no_change(project)

    def test_the_unique_field_still_compares_numbers_after_the_change(self, project):
        add_invoices(project, "1.0")
        migrate(project, INVOICE_WITH_LONGER_NOTE, "longer note")

        with pytest.raises(ValidationError) as refused:
            add_invoices(project, "1.00")

        assert "number" in refused.value.messages

    def test_a_downgrade_keeps_each_collation(self, project, url):
        migrate(project, INVOICE_WITH_LONGER_NOTE, "longer note")

        project.run_ok("downgrade", "-1")

        assert "note VARCHAR(50)" in table_sql(url)
        assert _decimal_columns(table_sql(url)) == {"total", "number", "discount"}


class TestFieldChanges:
    @pytest.fixture(autouse=True)
    def applied(self, project):
        project.copy_model(INVOICE_WITH_TEXT_TOTAL)
        project.run_ok("init")
        migrate(project, INVOICE_WITH_TEXT_TOTAL, "initial")

    def test_a_text_field_changed_to_decimal_gains_the_collation(self, project, url):
        assert _decimal_columns(table_sql(url)) == {"number"}

        migrate(project, INVOICE_WITH_DECIMAL_TOTAL, "decimal total")

        assert _decimal_columns(table_sql(url)) == {"total", "number"}
        assert_no_change(project)

    def test_a_decimal_field_changed_to_text_loses_the_collation(self, project, url):
        migrate(project, INVOICE_WITH_DECIMAL_TOTAL, "decimal total")

        migrate(project, INVOICE_WITH_TEXT_TOTAL, "text total")

        assert _decimal_columns(table_sql(url)) == {"number"}
        assert_no_change(project)

    def test_an_added_decimal_field_has_the_collation(self, project, url):
        migrate(project, INVOICE_WITH_TAX, "tax")

        assert _decimal_columns(table_sql(url)) == {"total", "number", "tax"}
        assert_no_change(project)


@pytest.mark.parametrize(
    "model", [INVOICE_WITH_VARIANT_TOTAL_COLUMN, INVOICE_WITH_UPPER_CASE_COLLATION]
)
def test_a_custom_model_with_the_collation_gets_one_migration(project, url, model):
    project.copy_model(model)
    project.run_ok("init")
    migrate(project, model, "initial")

    assert _decimal_columns(table_sql(url)) == {"total"}
    assert_no_change(project)
    assert_check_is_clean(project)


def test_the_conversion_of_a_variant_column_is_exact_and_rebuilds_its_index(
    project, url
):
    execute(
        url,
        """
        CREATE TABLE invoice (
            total NUMERIC(10, 2) NOT NULL,
            id VARCHAR(36) NOT NULL,
            _version INTEGER,
            PRIMARY KEY (id)
        )
        """,
        "CREATE INDEX ix_invoice_total ON invoice (total) WHERE total > 5.5",
        "INSERT INTO invoice VALUES (123456789012345.125, '1', 0)",
        "INSERT INTO invoice VALUES (4134311520.8435, '2', 0)",
    )
    project.copy_model(INVOICE_WITH_INDEXED_VARIANT_TOTAL)
    project.run_ok("init")
    before = stored(project, "total")

    migrate(project, INVOICE_WITH_INDEXED_VARIANT_TOTAL, "exact decimals")

    assert _decimal_columns(table_sql(url)) == {"total"}
    assert before == [Decimal("4134311520.8435"), Decimal("123456789012345.12")]
    assert stored(project, "total") == before
    assert index_sql(url, "ix_invoice_total").endswith("WHERE total > '5.5'")
    assert_no_change(project)


@pytest.mark.parametrize(
    ("create_table", "expected"),
    [
        ("CREATE TABLE t (a VARCHAR COLLATE protean_decimal)", {"a"}),
        ("CREATE TABLE t (a VARCHAR collate PROTEAN_DECIMAL NOT NULL)", {"a"}),
        ('CREATE TABLE t (a VARCHAR COLLATE "protean_decimal")', {"a"}),
        ('CREATE TABLE t ("a ""b, c" TEXT COLLATE protean_decimal)', {'a "b, c'}),
        ("CREATE TABLE t (`a``b` TEXT COLLATE protean_decimal)", {"a`b"}),
        ("CREATE TABLE t ([a b] TEXT COLLATE protean_decimal)", {"a b"}),
        (
            "CREATE TABLE t (a NUMERIC(10, 2), b VARCHAR(5) COLLATE protean_decimal)",
            {"b"},
        ),
        ("CREATE TABLE t (a NUMERIC(10, 2) COLLATE protean_decimal)", {"a"}),
        (
            """
            CREATE TABLE t (
                a TEXT, -- COLLATE protean_decimal, x
                b TEXT COLLATE /* , */ protean_decimal
            )
            """,
            {"b"},
        ),
        ("CREATE TABLE t (a TEXT DEFAULT 'x COLLATE protean_decimal')", set()),
        ("CREATE TABLE t (a TEXT CHECK (a > '1' COLLATE protean_decimal))", set()),
        ("CREATE TABLE t (a TEXT, UNIQUE (a COLLATE protean_decimal))", set()),
        ("CREATE TABLE t (a TEXT COLLATE NOCASE, total TEXT)", set()),
        ("CREATE VIRTUAL TABLE t USING fts5(a)", set()),
        ("CREATE TABLE t AS SELECT 1", set()),
    ],
)
def test_the_columns_with_the_collation_come_from_the_table_statement(
    create_table, expected
):
    assert _decimal_columns(create_table) == expected


class TestReflection:
    @pytest.fixture
    def connection(self):
        engine = create_engine("sqlite://")
        event.listen(engine, "connect", _register_decimal_collation)
        with engine.connect() as connection:
            connection.exec_driver_sql("ATTACH ':memory:' AS billing")
            for schema, decimal_column in (("main", "total"), ("billing", "due")):
                connection.exec_driver_sql(
                    f"CREATE TABLE {schema}.invoice "
                    f"(note VARCHAR(9), {decimal_column} VARCHAR COLLATE protean_decimal)"
                )
            yield connection
        engine.dispose()

    @staticmethod
    def collations(connection, name="invoice", schema=None) -> dict[str, str | None]:
        table = Table(name, MetaData(), autoload_with=connection, schema=schema)
        return {column.name: column.type.collation for column in table.columns}

    @pytest.mark.parametrize(
        ("name", "schema", "decimal_column"),
        [
            ("invoice", None, "total"),
            ("Invoice", None, "total"),
            ("invoice", "billing", "due"),
        ],
    )
    def test_only_the_decimal_column_gains_the_collation(
        self, connection, name, schema, decimal_column
    ):
        with decimal_collation_reflected(connection):
            found = self.collations(connection, name, schema)

        assert found == {"note": None, decimal_column: DECIMAL_COLLATION}

    def test_the_length_of_the_column_is_kept(self, connection):
        connection.exec_driver_sql(
            "CREATE TABLE sized (total VARCHAR(40) COLLATE protean_decimal)"
        )

        with decimal_collation_reflected(connection):
            table = Table("sized", MetaData(), autoload_with=connection)

        assert table.columns["total"].type.length == 40
        assert table.columns["total"].type.collation == DECIMAL_COLLATION

    def test_reflection_is_unchanged_after_the_block(self, connection):
        with decimal_collation_reflected(connection):
            assert self.collations(connection)["total"] == DECIMAL_COLLATION

        assert self.collations(connection)["total"] is None

    def test_reflection_is_unchanged_after_a_block_that_raises(self, connection):
        with (
            pytest.raises(IntegrityError),
            decimal_collation_reflected(connection),
        ):
            assert self.collations(connection)["total"] == DECIMAL_COLLATION
            raise IntegrityError("INSERT", {}, ValueError("refused"))

        assert self.collations(connection)["total"] is None

    def test_reflection_on_another_connection_is_unchanged(self, connection):
        other = create_engine("sqlite://")
        with other.connect() as other_connection:
            Table("invoice", MetaData(), Column("total", String)).create(
                other_connection
            )
            with decimal_collation_reflected(connection):
                assert self.collations(other_connection) == {"total": None}
        other.dispose()
