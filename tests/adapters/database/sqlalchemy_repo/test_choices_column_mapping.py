"""Column mapping for fields declared with ``choices``, with no database connection.

A ``choices`` field resolves to a ``Literal`` of its values, and the adapter reads
the column type off those values. Each test builds its provider against a
memory-backed domain and compiles the DDL offline. The live round trips are in
``sqlite/`` and ``postgresql/``. The SQL Server key-column check is in
``mssql/``.
"""

import datetime
import decimal
import enum
import typing

import pytest
from sqlalchemy.schema import CreateTable

from protean import Aggregate, Domain, Index
from protean.adapters.database.sqlalchemy import (
    MssqlDatabase,
    MysqlDatabase,
    PostgresqlDatabase,
    SqliteDatabase,
    _check_mysql_index_key_widths,
    _literal_value_type,
    _resolve_python_type,
)
from protean.exceptions import IncorrectUsageError
from protean.fields import FieldSpec, field
from protean.utils.reflection import attributes
from tests.adapters.database.sqlalchemy_repo.test_mssql_column_mapping import stub_dbapi
from tests.shared import MARIADB_URI, MSSQL_URI, MYSQL_URI, POSTGRES_URI
from tests.support.ddl import unquoted_collations

pytestmark = pytest.mark.no_test_domain


class Status(enum.Enum):
    DRAFT = "draft"
    PUBLISHED = "published"


class Grade(enum.IntEnum):
    LOW = 1
    HIGH = 2


class MixedEnum(enum.Enum):
    NAMED = "named"
    NUMBERED = 1


class Graded(Aggregate):
    status: str | None = field(
        max_length=20, choices=["draft", "published"], default=None
    )
    required_status: str = field(max_length=20, choices=["draft", "published"])
    # An Enum annotation takes no ``max_length``, and ``FieldSpec`` accepts one.
    enum_status: FieldSpec(str, max_length=20, choices=Status)
    level: int | None = field(choices=[1, 2, 3], default=None)
    required_level: int = field(choices=[1, 2, 3])
    ratio: float | None = field(choices=[1.5, 2.5], default=None)
    flag: bool | None = field(choices=[True, False], default=None)
    price: decimal.Decimal | None = field(
        choices=[decimal.Decimal("1.50"), decimal.Decimal("2.50")],
        precision=5,
        scale=2,
        default=None,
    )
    day: datetime.date | None = field(
        choices=[datetime.date(2026, 1, 1), datetime.date(2026, 2, 1)], default=None
    )
    moment: datetime.datetime | None = field(
        choices=[datetime.datetime(2026, 1, 1, 9), datetime.datetime(2026, 1, 1, 17)],
        default=None,
    )
    grade: Grade | None = None
    stage: Grade | None = None
    named_stage: FieldSpec(str, field_kind="status", choices=Status, max_length=10)


class UniqueStatus(Aggregate):
    status: str | None = field(
        max_length=20, choices=["draft", "published"], unique=True, default=None
    )


class UnboundedStatus(Aggregate):
    status = FieldSpec(str, choices=["draft", "published"], unique=True)


# A 700-character string takes 2800 bytes and a 70-character string takes 280
# bytes. The 3080-byte key exceeds the 3072-byte limit only when the check
# counts the choices field.
class WideChoices(Aggregate):
    slug: str | None = field(max_length=700, default=None)
    status: str | None = field(
        max_length=70, choices=["draft", "published"], default=None
    )


# VARCHAR(768) fills the 3072-byte key. The 4 bytes of the Integer column
# exceed it.
class FullKey(Aggregate):
    slug: str | None = field(max_length=768, default=None)
    level: int | None = field(choices=[1, 2, 3], default=None)


def host_domain(aggregates):
    domain = Domain(
        name="Choices mapping",
        config={
            "identity_type": "uuid",
            "databases": {"default": {"provider": "memory"}},
        },
    )
    try:
        for aggregate in aggregates:
            domain.register(aggregate)
        domain.init(traverse=False)
    except Exception:
        domain.close()
        raise
    return domain


def provider_for(dialect, domain):
    if dialect == "sqlite":
        return SqliteDatabase(
            name="sqlite",
            domain=domain,
            config={"provider": "sqlite", "database_uri": "sqlite:///:memory:"},
        )
    if dialect == "postgresql":
        return PostgresqlDatabase(
            name="postgresql",
            domain=domain,
            config={"provider": "postgresql", "database_uri": POSTGRES_URI},
        )
    if dialect == "mssql":
        return MssqlDatabase(
            name="mssql",
            domain=domain,
            config={
                "provider": "mssql",
                "database_uri": MSSQL_URI,
                "module": stub_dbapi(),
            },
        )
    uri = MARIADB_URI if dialect == "mariadb" else MYSQL_URI
    return MysqlDatabase(
        name="mysql",
        domain=domain,
        config={"provider": "mysql", "database_uri": uri},
    )


def table_and_engine(aggregate_cls, dialect):
    domain = host_domain([aggregate_cls])
    try:
        provider = provider_for(dialect, domain)
        with domain.domain_context():
            table = provider.model_for(aggregate_cls).__table__
        return table, provider._engine
    finally:
        domain.close()


def on(dialects):
    """Parametrize over ``dialects`` with ids that are not test markers.

    The suite skips any test whose keywords include ``sqlite``, ``mysql`` and
    the like, and a bare dialect name as a parameter id is such a keyword.
    """
    return pytest.mark.parametrize(
        "dialect", dialects, ids=[f"on-{dialect}" for dialect in dialects]
    )


def compiled_type(aggregate_cls, dialect, attribute):
    table, engine = table_and_engine(aggregate_cls, dialect)
    return table.c[attribute].type.compile(dialect=engine.dialect)


class TestResolvedType:
    @pytest.mark.parametrize(
        ("attribute", "expected"),
        [
            ("status", str),
            ("required_status", str),
            ("enum_status", str),
            ("level", int),
            ("required_level", int),
            ("ratio", float),
            ("flag", bool),
            ("price", decimal.Decimal),
            ("day", datetime.date),
            ("moment", datetime.datetime),
            ("grade", int),
            ("stage", int),
            ("named_stage", str),
        ],
    )
    def test_choices_sharing_one_type_resolve_to_it(self, attribute, expected):
        assert _resolve_python_type(attributes(Graded)[attribute]) is expected

    def test_a_literal_of_bool_and_int_stays_unresolved(self):
        assert _literal_value_type(typing.Literal[True, 1]) is None
        assert _literal_value_type(typing.Literal[True, False]) is bool


class TestMixedTypeChoices:
    @pytest.mark.parametrize(
        ("choices", "culprit"),
        [(["a", 1], "1"), ([True, 1], "True")],
        ids=["mixed", "bool_and_int"],
    )
    def test_a_choice_of_another_type_fails_at_class_creation(self, choices, culprit):
        with pytest.raises(IncorrectUsageError) as exc:

            class Mixed(Aggregate):
                code: str | None = field(max_length=20, choices=choices, default=None)

        assert "`code`" in str(exc.value)
        assert f"choice {culprit}," in str(exc.value)

    def test_a_member_value_of_another_type_fails_at_class_creation(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Mixed(Aggregate):
                code = FieldSpec(str, max_length=20, choices=MixedEnum)

        assert "`code`" in str(exc.value)
        assert "choice 1," in str(exc.value)


class TestColumnDdl:
    @on(["sqlite", "postgresql", "mysql", "mariadb"])
    @pytest.mark.parametrize("attribute", ["status", "required_status", "enum_status"])
    def test_a_string_with_choices_keeps_its_max_length(self, dialect, attribute):
        assert compiled_type(Graded, dialect, attribute) == "VARCHAR(20)"

    @on(["sqlite", "postgresql", "mysql", "mariadb"])
    @pytest.mark.parametrize("attribute", ["level", "required_level"])
    def test_an_integer_with_choices_is_an_integer_column(self, dialect, attribute):
        assert compiled_type(Graded, dialect, attribute) == "INTEGER"

    @on(["sqlite", "postgresql", "mysql", "mariadb"])
    @pytest.mark.parametrize("attribute", ["grade", "stage"])
    def test_int_enum_choices_are_an_integer_column(self, dialect, attribute):
        assert compiled_type(Graded, dialect, attribute) == "INTEGER"

    @on(["sqlite", "postgresql", "mysql", "mariadb"])
    def test_a_status_keeps_its_max_length(self, dialect):
        assert compiled_type(Graded, dialect, "named_stage") == "VARCHAR(10)"

    @on(["sqlite", "postgresql", "mysql", "mariadb"])
    def test_a_date_with_choices_is_a_date_column(self, dialect):
        assert compiled_type(Graded, dialect, "day") == "DATE"

    @pytest.mark.parametrize(
        ("dialect", "expected"),
        [
            ("sqlite", "DATETIME"),
            ("postgresql", "TIMESTAMP WITHOUT TIME ZONE"),
            ("mysql", "DATETIME(6)"),
        ],
        ids=["on-sqlite", "on-postgresql", "on-mysql"],
    )
    def test_a_datetime_with_choices_is_a_datetime_column(self, dialect, expected):
        assert compiled_type(Graded, dialect, "moment") == expected

    @on(["sqlite", "postgresql"])
    def test_a_boolean_with_choices_is_a_boolean_column(self, dialect):
        assert compiled_type(Graded, dialect, "flag") == "BOOLEAN"

    @on(["postgresql", "mysql"])
    def test_a_decimal_with_choices_keeps_precision_and_scale(self, dialect):
        assert compiled_type(Graded, dialect, "price") == "NUMERIC(5, 2)"

    @on(["sqlite"])
    def test_a_decimal_with_choices_is_exact_text_on_sqlite(self, dialect):
        column_type = compiled_type(Graded, dialect, "price")

        assert unquoted_collations(column_type) == "VARCHAR COLLATE protean_decimal"

    @on(["mysql", "mariadb"])
    def test_the_whole_create_table_has_no_text_for_a_sized_choice(self, dialect):
        table, engine = table_and_engine(Graded, dialect)
        ddl = str(CreateTable(table).compile(engine))

        assert "status VARCHAR(20)" in ddl
        assert "status TEXT" not in ddl


class TestMysqlKeyWidths:
    def test_a_unique_string_with_choices_and_a_max_length_builds(self):
        table, _ = table_and_engine(UniqueStatus, "mysql")

        assert table.c["status"].type.length == 20
        assert table.c["status"].unique is True

    def test_a_unique_string_with_choices_and_no_max_length_is_rejected(self):
        """MySQL cannot index TEXT, so an unbounded key column fails despite choices."""
        with pytest.raises(IncorrectUsageError) as exc:
            table_and_engine(UnboundedStatus, "mysql")

        assert "status" in str(exc.value)
        assert "max_length" in str(exc.value)

    def test_a_string_with_choices_counts_its_max_length(self):
        index = Index("slug", "status", name="ix_slug_status")
        domain = host_domain([WideChoices])
        try:
            with domain.domain_context(), pytest.raises(IncorrectUsageError) as exc:
                _check_mysql_index_key_widths([index], WideChoices)

            assert "ix_slug_status" in str(exc.value)
            assert "3080 bytes" in str(exc.value)
        finally:
            domain.close()

    def test_an_integer_with_choices_counts_four_bytes(self):
        index = Index("slug", "level", name="ix_slug_level")
        domain = host_domain([FullKey])
        try:
            with domain.domain_context(), pytest.raises(IncorrectUsageError) as exc:
                _check_mysql_index_key_widths([index], FullKey)
        finally:
            domain.close()

        assert "3076 bytes" in str(exc.value)
