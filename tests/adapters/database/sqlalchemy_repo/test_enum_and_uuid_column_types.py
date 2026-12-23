"""Column types of Enum and ``uuid.UUID`` fields, with no database connection.

An Enum field takes the column of its members' value type, and a ``uuid.UUID``
field that is not the identifier takes ``GUID``. Each test builds its provider
against a memory-backed domain and reads the table offline. The live SQLite
round trip is in ``sqlite/test_enum_and_uuid_columns.py``.
"""

import datetime
import decimal
import enum
import uuid

import pytest
from sqlalchemy import types as sa_types
from sqlalchemy.dialects import postgresql as psql

from protean import Aggregate, Index, ValueObject
from protean.adapters.database.sqlalchemy import (
    GUID,
    _check_mysql_index_key_widths,
    _resolve_python_type,
)
from protean.exceptions import IncorrectUsageError
from protean.fields import List, String, field
from protean.fields import ValueObject as ValueObjectField
from protean.utils.reflection import attributes
from tests.adapters.database.sqlalchemy_repo.test_choices_column_mapping import (
    compiled_type,
    host_domain,
    on,
    table_and_engine,
)

pytestmark = pytest.mark.no_test_domain


class Color(enum.Enum):
    RED = "red"
    BLUE = "blue"


class Size(enum.Enum):
    SMALL = 1
    LARGE = 2


class Grade(enum.IntEnum):
    LOW = 1


class Tone(enum.StrEnum):
    DARK = "dark"


class Tag(ValueObject):
    color: Color | None = None
    ref: uuid.UUID | None = None


class Swatch(Aggregate):
    color: Color | None = None
    size: Size | None = None
    grade: Grade | None = None
    tone: Tone | None = None
    ref: uuid.UUID | None = None
    colors: list[Color] = field(default_factory=list)
    sizes: list[Size] = field(default_factory=list)
    refs: list[uuid.UUID] = field(default_factory=list)
    tag = ValueObjectField(Tag)


class Money(ValueObject):
    currency: str
    amount: int


def holder_of(collection, item_type):
    """Build an aggregate with a field of ``item_type`` and one of ``item_type | None``."""
    return type(
        "Holder",
        (Aggregate,),
        {
            "__module__": __name__,
            "__annotations__": {
                "plain": collection[item_type],
                "optional": collection[item_type | None],
            },
            "plain": field(default_factory=collection),
            "optional": field(default_factory=collection),
        },
    )


# VARCHAR(737) takes 2948 bytes and a GUID takes CHAR(32), 128 bytes, so the
# 3076-byte key exceeds InnoDB's 3072-byte limit only when the check counts the
# UUID field.
class WideUuidKey(Aggregate):
    slug: String(max_length=737)
    ref: uuid.UUID | None = None


class TestResolvedType:
    @pytest.mark.parametrize(
        ("attribute", "expected"),
        [("color", str), ("size", int), ("grade", int), ("tone", str)],
    )
    def test_an_enum_resolves_to_its_value_type(self, attribute, expected):
        assert _resolve_python_type(attributes(Swatch)[attribute]) is expected


class TestScalarColumns:
    @on(["sqlite", "postgresql"])
    def test_an_enum_with_str_values_takes_a_string_column(self, dialect):
        table, _ = table_and_engine(Swatch, dialect)

        assert type(table.c["color"].type) is sa_types.String
        assert type(table.c["tone"].type) is sa_types.String

    @on(["sqlite", "postgresql"])
    def test_an_enum_with_int_values_takes_an_integer_column(self, dialect):
        table, _ = table_and_engine(Swatch, dialect)

        assert type(table.c["size"].type) is sa_types.Integer
        assert type(table.c["grade"].type) is sa_types.Integer

    @on(["sqlite", "postgresql"])
    def test_a_uuid_that_is_not_the_identifier_takes_a_guid_column(self, dialect):
        table, _ = table_and_engine(Swatch, dialect)

        assert isinstance(table.c["ref"].type, GUID)

    @on(["sqlite", "postgresql"])
    def test_a_shadow_field_takes_the_column_of_its_field(self, dialect):
        table, _ = table_and_engine(Swatch, dialect)

        assert type(table.c["tag_color"].type) is sa_types.String
        assert isinstance(table.c["tag_ref"].type, GUID)

    def test_postgresql_stores_the_uuid_as_native_uuid(self):
        table, engine = table_and_engine(Swatch, "postgresql")

        assert table.c["ref"].type.compile(dialect=engine.dialect) == "UUID"

    @on(["mysql", "mariadb"])
    def test_mysql_stores_an_enum_with_str_values_as_text(self, dialect):
        table, engine = table_and_engine(Swatch, dialect)

        assert table.c["color"].type.compile(dialect=engine.dialect) == "TEXT"


class TestArrayColumns:
    def test_a_list_of_int_members_takes_integer_items(self):
        table, _ = table_and_engine(Swatch, "postgresql")

        column_type = table.c["sizes"].type
        assert isinstance(column_type, psql.ARRAY)
        assert type(column_type.item_type) is sa_types.Integer

    def test_a_list_of_str_members_takes_string_items(self):
        table, _ = table_and_engine(Swatch, "postgresql")

        column_type = table.c["colors"].type
        assert isinstance(column_type, psql.ARRAY)
        assert type(column_type.item_type) is sa_types.String

    def test_a_list_of_uuids_takes_string_items(self):
        table, _ = table_and_engine(Swatch, "postgresql")

        column_type = table.c["refs"].type
        assert isinstance(column_type, psql.ARRAY)
        assert type(column_type.item_type) is sa_types.String

    @pytest.mark.parametrize(
        ("item_type", "expected"),
        [
            (int, "INTEGER[]"),
            (Size, "INTEGER[]"),
            (float, "FLOAT[]"),
            (bool, "BOOLEAN[]"),
            (datetime.date, "DATE[]"),
            (datetime.datetime, "TIMESTAMP WITHOUT TIME ZONE[]"),
            (datetime.time, "TIME WITHOUT TIME ZONE[]"),
            (datetime.timedelta, "INTERVAL[]"),
            (decimal.Decimal, "NUMERIC[]"),
            (Money, "JSON[]"),
            (str, "VARCHAR[]"),
            (Color, "VARCHAR[]"),
        ],
    )
    def test_a_list_of_optional_items_takes_the_column_of_its_item_type(
        self, item_type, expected
    ):
        holder = holder_of(list, item_type)

        assert compiled_type(holder, "postgresql", "plain") == expected
        assert compiled_type(holder, "postgresql", "optional") == expected

    @pytest.mark.parametrize(
        ("item_type", "expected"),
        [(int, "INTEGER[]"), (float, "FLOAT[]"), (str, "VARCHAR[]")],
    )
    def test_a_set_of_optional_items_takes_the_column_of_its_item_type(
        self, item_type, expected
    ):
        holder = holder_of(set, item_type)

        assert compiled_type(holder, "postgresql", "plain") == expected
        assert compiled_type(holder, "postgresql", "optional") == expected

    @pytest.mark.parametrize(
        "content_type",
        [
            int | float,
            int | str,
            datetime.date | datetime.datetime,
            int | float | None,
        ],
    )
    def test_a_content_type_of_several_types_takes_string_items(self, content_type):
        holder = type(
            "Holder",
            (Aggregate,),
            {"__module__": __name__, "items": List(content_type=content_type)},
        )

        assert compiled_type(holder, "postgresql", "items") == "VARCHAR[]"


class TestMysqlKeyWidths:
    def test_an_index_counts_the_guid_width_of_a_uuid_field(self):
        index = Index("slug", "ref", name="ix_slug_ref")
        domain = host_domain([WideUuidKey])
        try:
            with domain.domain_context(), pytest.raises(IncorrectUsageError) as exc:
                _check_mysql_index_key_widths([index], WideUuidKey)
        finally:
            domain.close()

        assert "3076 bytes" in str(exc.value)
