"""Column types of ``time``, ``timedelta`` and ``set`` fields, with no database connection.

A ``time`` field takes ``Time``, a ``timedelta`` field takes ``Interval``, and a
``set[T]`` field takes the column a ``list[T]`` field takes. Each test builds
its provider against a memory-backed domain and reads the table offline. The
live round trip is in ``tests/conformance/database/test_time_timedelta_set_round_trip.py``.
"""

import datetime

import pytest
import sqlalchemy
from sqlalchemy import types as sa_types
from sqlalchemy.dialects import mssql as mssql_dialect
from sqlalchemy.dialects import mysql as mysql_dialect
from sqlalchemy.dialects import postgresql as psql

from protean import Aggregate, Index
from protean.adapters.database.sqlalchemy import (
    UTCDateTime,
    _check_mysql_index_key_widths,
    _mysql_fixed_column_key_width,
    _resolve_python_type,
    _StoredInterval,
)
from protean.exceptions import IncorrectUsageError
from protean.fields import field
from protean.utils.reflection import attributes
from tests.adapters.database.sqlalchemy_repo.test_choices_column_mapping import (
    host_domain,
    on,
    table_and_engine,
)
from tests.adapters.database.sqlalchemy_repo.test_mssql_column_mapping import (
    column_ddl,
    table_for,
)

pytestmark = pytest.mark.no_test_domain


class Slot(Aggregate):
    opens: datetime.time | None = None
    length: datetime.timedelta | None = None
    tags: set[str] = field(default_factory=set)
    counts: set[int] = field(default_factory=set)
    names: list[str] = field(default_factory=list)
    starts: datetime.datetime | None = None


# VARCHAR(767) takes 3068 bytes. TIME(6) adds 6 bytes and DATETIME(6) adds 8,
# so each key below exceeds InnoDB's 3072-byte limit only when the check counts
# the second field.
class WideTimeKey(Aggregate):
    slug: str | None = field(max_length=767, default=None)
    opens: datetime.time | None = None


class WideTimedeltaKey(Aggregate):
    slug: str | None = field(max_length=767, default=None)
    length: datetime.timedelta | None = None


class TestResolvedType:
    @pytest.mark.parametrize(
        ("attribute", "expected"),
        [
            ("tags", list),
            ("counts", list),
            ("names", list),
        ],
    )
    def test_a_set_resolves_like_a_list(self, attribute, expected):
        assert _resolve_python_type(attributes(Slot)[attribute]) is expected


class TestScalarColumns:
    @on(["sqlite", "postgresql"])
    def test_a_time_takes_a_time_column(self, dialect):
        table, _ = table_and_engine(Slot, dialect)

        assert type(table.c["opens"].type) is sa_types.Time

    @on(["sqlite", "postgresql"])
    def test_a_timedelta_takes_an_interval_column(self, dialect):
        table, _ = table_and_engine(Slot, dialect)

        assert type(table.c["length"].type) is sa_types.Interval

    def test_postgresql_stores_a_timedelta_as_a_native_interval(self):
        table, engine = table_and_engine(Slot, "postgresql")

        assert table.c["length"].type.compile(dialect=engine.dialect) == "INTERVAL"

    @on(["sqlite", "postgresql"])
    def test_a_datetime_keeps_its_utc_column(self, dialect):
        table, _ = table_and_engine(Slot, dialect)

        assert isinstance(table.c["starts"].type, UTCDateTime)


class TestSetColumns:
    def test_postgresql_stores_a_set_of_str_as_an_array_of_string(self):
        table, _ = table_and_engine(Slot, "postgresql")

        column_type = table.c["tags"].type
        assert isinstance(column_type, psql.ARRAY)
        assert type(column_type.item_type) is sa_types.String

    def test_postgresql_stores_a_set_of_int_as_an_array_of_integer(self):
        table, _ = table_and_engine(Slot, "postgresql")

        column_type = table.c["counts"].type
        assert isinstance(column_type, psql.ARRAY)
        assert type(column_type.item_type) is sa_types.Integer

    @pytest.mark.parametrize("attribute", ["tags", "counts"])
    def test_sqlite_stores_a_set_as_json(self, attribute):
        table, _ = table_and_engine(Slot, "sqlite")

        assert isinstance(table.c[attribute].type, sa_types.JSON)

    @on(["sqlite", "postgresql"])
    def test_a_set_takes_the_column_of_a_list(self, dialect):
        table, engine = table_and_engine(Slot, dialect)

        assert table.c["tags"].type.compile(dialect=engine.dialect) == (
            table.c["names"].type.compile(dialect=engine.dialect)
        )


class TestMysqlColumns:
    @on(["mysql", "mariadb"])
    def test_a_time_keeps_microseconds(self, dialect):
        table, engine = table_and_engine(Slot, dialect)

        column_type = table.c["opens"].type
        assert isinstance(column_type, mysql_dialect.TIME)
        assert column_type.compile(dialect=engine.dialect) == "TIME(6)"

    @on(["mysql", "mariadb"])
    def test_a_timedelta_is_stored_in_a_datetime_with_microseconds(self, dialect):
        table, engine = table_and_engine(Slot, dialect)

        column_type = table.c["length"].type
        assert isinstance(column_type, _StoredInterval)
        assert isinstance(column_type.impl, mysql_dialect.DATETIME)
        assert column_type.compile(dialect=engine.dialect) == "DATETIME(6)"

    def test_the_interval_repr_rebuilds_the_same_type(self):
        table, _ = table_and_engine(Slot, "mysql")

        rendered = repr(table.c["length"].type)
        rebuilt = eval(rendered, {"sa": sqlalchemy, "_StoredInterval": _StoredInterval})

        assert rendered == "_StoredInterval(sa.dialects.mysql.DATETIME(fsp=6))"
        assert isinstance(rebuilt, _StoredInterval)
        assert isinstance(rebuilt.impl, mysql_dialect.DATETIME)
        assert rebuilt.impl.fsp == 6

    @on(["mysql", "mariadb"])
    def test_a_set_is_stored_as_json(self, dialect):
        table, _ = table_and_engine(Slot, dialect)

        assert isinstance(table.c["tags"].type, mysql_dialect.JSON)


class TestSqlServerColumns:
    def test_a_timedelta_is_stored_in_a_datetime2(self):
        table = table_for(Slot)

        column_type = table.c["length"].type
        assert isinstance(column_type, _StoredInterval)
        assert isinstance(column_type.impl, mssql_dialect.DATETIME2)
        assert column_ddl(table, "length") == "length DATETIME2 NULL"

    def test_the_interval_repr_rebuilds_the_same_type(self):
        rendered = repr(table_for(Slot).c["length"].type)
        rebuilt = eval(rendered, {"sa": sqlalchemy, "_StoredInterval": _StoredInterval})

        assert rendered == "_StoredInterval(sa.dialects.mssql.DATETIME2())"
        assert isinstance(rebuilt.impl, mssql_dialect.DATETIME2)

    def test_a_time_is_a_time_column(self):
        table = table_for(Slot)

        assert column_ddl(table, "opens") == "opens TIME NULL"


class TestMysqlKeyWidths:
    @pytest.mark.parametrize(
        ("aggregate_cls", "field_name", "width"),
        [
            (WideTimeKey, "opens", "3074 bytes"),
            (WideTimedeltaKey, "length", "3076 bytes"),
        ],
    )
    def test_an_index_counts_the_width_of_the_field(
        self, aggregate_cls, field_name, width
    ):
        index = Index("slug", field_name, name="ix_wide")
        domain = host_domain([aggregate_cls])
        try:
            with domain.domain_context(), pytest.raises(IncorrectUsageError) as exc:
                _check_mysql_index_key_widths([index], aggregate_cls)
        finally:
            domain.close()

        assert width in str(exc.value)

    @pytest.mark.parametrize(
        ("column_type", "width"),
        [
            (mysql_dialect.TIME(fsp=6), 6),
            (_StoredInterval(mysql_dialect.DATETIME(fsp=6)), 8),
        ],
    )
    def test_a_mapped_column_is_measured_at_its_precision(self, column_type, width):
        assert _mysql_fixed_column_key_width(column_type) == width
