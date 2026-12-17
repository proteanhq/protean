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
from sqlalchemy import types as sa_types
from sqlalchemy.schema import CreateTable

from protean import Aggregate, Domain, Index
from protean.adapters.database.elasticsearch import _es_field_mapping_for
from protean.adapters.database.sqlalchemy import (
    MysqlDatabase,
    PostgresqlDatabase,
    SqliteDatabase,
    _check_mysql_index_key_widths,
    _literal_value_type,
    _resolve_python_type,
)
from protean.exceptions import IncorrectUsageError
from protean.fields import Boolean, Date, DateTime, Float, Integer, String
from protean.fields import Decimal as ProteanDecimal
from protean.fields import Status as StatusField
from protean.utils.reflection import attributes
from tests.shared import MARIADB_URI, MYSQL_URI, POSTGRES_URI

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
    status: String(max_length=20, choices=["draft", "published"])
    required_status: String(
        max_length=20, choices=["draft", "published"], required=True
    )
    enum_status: String(max_length=20, choices=Status)
    level: Integer(choices=[1, 2, 3])
    required_level: Integer(choices=[1, 2, 3], required=True)
    ratio: Float(choices=[1.5, 2.5])
    flag: Boolean(choices=[True, False])
    price: ProteanDecimal(
        choices=[decimal.Decimal("1.50"), decimal.Decimal("2.50")],
        precision=5,
        scale=2,
    )
    day: Date(choices=[datetime.date(2026, 1, 1), datetime.date(2026, 2, 1)])
    moment: DateTime(
        choices=[datetime.datetime(2026, 1, 1, 9), datetime.datetime(2026, 1, 1, 17)]
    )
    grade: Integer(choices=Grade)
    stage: StatusField(Grade)
    named_stage: StatusField(Status, max_length=10)
    # The split spelling of Literal[1, "a"], which must map the same way.
    literal_union: typing.Literal[1] | typing.Literal["a"] | None = None  # noqa: PYI030
    literal_or_str: typing.Literal[1] | str | None = None
    # Choices of one type that has no column mapping.
    byte_code: typing.Literal[b"a", b"b"] | None = None
    # A union led by a non-Literal arm maps to that arm's column.
    int_or_literal: int | typing.Literal[1, 2] | None = None
    list_or_literal: list[int] | typing.Literal["unknown"] | None = None


class UniqueStatus(Aggregate):
    status: String(max_length=20, choices=["draft", "published"], unique=True)


class UnboundedStatus(Aggregate):
    status: String(max_length=None, choices=["draft", "published"], unique=True)


# A 700-character string takes 2800 bytes and a 70-character string takes 280
# bytes. The 3080-byte key exceeds the 3072-byte limit only when the check
# counts the choices field.
class WideChoices(Aggregate):
    slug: String(max_length=700)
    status: String(max_length=70, choices=["draft", "published"])


# VARCHAR(768) fills the 3072-byte key. The 4 bytes of the Integer column
# exceed it.
class FullKey(Aggregate):
    slug: String(max_length=768)
    level: Integer(choices=[1, 2, 3])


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
            ("int_or_literal", int),
            ("list_or_literal", list),
        ],
    )
    def test_choices_sharing_one_type_resolve_to_it(self, attribute, expected):
        assert _resolve_python_type(attributes(Graded)[attribute]) is expected

    @pytest.mark.parametrize(
        "attribute",
        ["literal_union", "literal_or_str"],
    )
    def test_choices_of_mixed_types_stay_unresolved(self, attribute):
        """A union whose first member is a ``Literal`` is mixed."""
        assert _resolve_python_type(attributes(Graded)[attribute]) is None

    def test_a_literal_of_bool_and_int_stays_unresolved(self):
        assert _literal_value_type(typing.Literal[True, 1]) is None
        assert _literal_value_type(typing.Literal[True, False]) is bool

    def test_choices_of_an_unmapped_type_stay_unresolved(self):
        assert _resolve_python_type(attributes(Graded)["byte_code"]) is None


class TestMixedTypeChoices:
    @pytest.mark.parametrize(
        ("choices", "culprit"),
        [(["a", 1], "1"), ([True, 1], "True"), (MixedEnum, "1")],
        ids=["mixed", "bool_and_int", "mixed_enum"],
    )
    def test_a_choice_of_another_type_fails_at_class_creation(self, choices, culprit):
        with pytest.raises(IncorrectUsageError) as exc:

            class Mixed(Aggregate):
                code: String(max_length=20, choices=choices)

        assert "`code`" in str(exc.value)
        assert f"choice {culprit}," in str(exc.value)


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

    @on(["sqlite", "postgresql", "mysql"])
    def test_a_decimal_with_choices_keeps_precision_and_scale(self, dialect):
        assert compiled_type(Graded, dialect, "price") == "NUMERIC(5, 2)"

    @pytest.mark.parametrize(
        "attribute",
        ["literal_union", "literal_or_str"],
    )
    def test_mixed_choices_keep_an_unsized_string_column(self, attribute):
        table, _ = table_and_engine(Graded, "sqlite")
        column_type = table.c[attribute].type

        assert type(column_type) is sa_types.String
        assert column_type.length is None

    def test_choices_of_an_unmapped_type_keep_an_unsized_string_column(self):
        table, _ = table_and_engine(Graded, "sqlite")
        column_type = table.c["byte_code"].type

        assert type(column_type) is sa_types.String
        assert column_type.length is None

    def test_a_union_led_by_a_non_literal_arm_keeps_that_arms_column(self):
        table, _ = table_and_engine(Graded, "sqlite")

        assert type(table.c["int_or_literal"].type) is sa_types.Integer
        assert type(table.c["list_or_literal"].type) is sa_types.JSON

    @on(["mysql", "mariadb"])
    def test_the_whole_create_table_has_no_text_for_a_sized_choice(self, dialect):
        table, engine = table_and_engine(Graded, dialect)
        ddl = str(CreateTable(table).compile(engine))

        assert "status VARCHAR(20)" in ddl
        assert "status TEXT" not in ddl


class TestElasticsearchMapping:
    @pytest.mark.parametrize("attribute", ["level", "ratio", "flag", "day"])
    def test_choices_fields_stay_keyword_fields(self, attribute):
        """The Elasticsearch adapter's own resolver never reads a ``Literal`` type."""
        assert _es_field_mapping_for(attributes(Graded)[attribute]).name == "keyword"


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
