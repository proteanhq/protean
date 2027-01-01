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
from typing import Annotated, Literal

import pytest
from sqlalchemy import types as sa_types
from sqlalchemy.dialects import postgresql as psql

from protean import Aggregate, Index, ValueObject
from protean.adapters.database.sqlalchemy import (
    GUID,
    UTCDateTime,
    _check_mysql_index_key_widths,
    _resolve_python_type,
)
from protean.exceptions import IncorrectUsageError
from protean.fields import FieldSpec, field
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
    tag: Tag | None = None


class MixedStage(enum.Enum):
    DRAFT = 1
    DONE = "done"


class Money(ValueObject):
    currency: str
    amount: int


type CountChoice = Annotated[int, field(choices=[2, 10])]
type RatioChoice = Annotated[float, field(choices=[1.5, 2.5])]
type FlagChoice = Annotated[bool, field(choices=[True])]
type TimeChoice = Annotated[datetime.time, field(choices=[datetime.time(9, 30)])]
type DateChoice = Annotated[datetime.date, field(choices=[datetime.date(2026, 1, 1)])]
type MomentChoice = Annotated[
    datetime.datetime,
    field(choices=[datetime.datetime(2026, 1, 1, 9, tzinfo=datetime.UTC)]),
]
type DurationChoice = Annotated[
    datetime.timedelta, field(choices=[datetime.timedelta(hours=-1)])
]
type RateChoice = Annotated[decimal.Decimal, field(choices=[decimal.Decimal("1.50")])]
type LabelChoice = Annotated[str, field(choices=["urgent", "late"])]
type TokenChoice = Annotated[uuid.UUID, field(choices=[uuid.UUID(int=1)])]
type DigestChoice = Annotated[bytes, field(choices=[b"ab"])]
type SizeChoice = Annotated[Size, field(choices=[Size.SMALL])]
type ColorChoice = Annotated[Color, field(choices=[Color.RED])]
type CountLiteral = Literal[2, 10]
type OptionalCountLiteral = CountLiteral | None
type SelfReference = Literal[2] | SelfReference
type Unresolved = DeclaredNowhere | None  # noqa: F821
type OptionalCountChoice = Annotated[int | None, field(choices=[2, 10])]


def holder_with(**annotations):
    """Build an aggregate with one optional field for each annotation."""
    return type(
        "Holder",
        (Aggregate,),
        {
            "__module__": __name__,
            "__annotations__": {
                name: annotation | None for name, annotation in annotations.items()
            },
            **dict.fromkeys(annotations),
        },
    )


def list_field(content_type):
    """Return a list field whose items take ``content_type``, a type or a ``FieldSpec``.

    An annotation refuses some of these item types, and ``FieldSpec`` accepts them.
    """
    item_type = content_type
    if isinstance(content_type, FieldSpec):
        item_type = content_type.resolve_type()
    return FieldSpec(list[item_type], content_type=content_type, default=list)


def status_item(enum_cls):
    """Return the item spec of a list that holds the values of ``enum_cls``."""
    return FieldSpec(str, field_kind="status", choices=enum_cls, required=True)


def holder_of_content(content_type):
    """Build an aggregate whose ``items`` list has the given ``content_type``."""
    return type(
        "Holder",
        (Aggregate,),
        {"__module__": __name__, "items": list_field(content_type)},
    )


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
    slug: str | None = field(max_length=737, default=None)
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
        holder = holder_of_content(content_type)

        assert compiled_type(holder, "postgresql", "items") == "VARCHAR[]"

    @pytest.mark.parametrize("collection", [list, set])
    @pytest.mark.parametrize(
        ("choice_type", "item_type", "expected"),
        [
            (CountChoice, int, "INTEGER[]"),
            (RatioChoice, float, "FLOAT[]"),
            (FlagChoice, bool, "BOOLEAN[]"),
            (TimeChoice, datetime.time, "TIME WITHOUT TIME ZONE[]"),
            (DateChoice, datetime.date, "DATE[]"),
            (MomentChoice, datetime.datetime, "TIMESTAMP WITHOUT TIME ZONE[]"),
            (DurationChoice, datetime.timedelta, "INTERVAL[]"),
            (RateChoice, decimal.Decimal, "NUMERIC[]"),
            (SizeChoice, Size, "INTEGER[]"),
            (LabelChoice, str, "VARCHAR[]"),
            (TokenChoice, uuid.UUID, "VARCHAR[]"),
            (DigestChoice, bytes, "VARCHAR[]"),
            (ColorChoice, Color, "VARCHAR[]"),
        ],
        ids=lambda value: getattr(value, "__name__", None),
    )
    def test_items_with_choices_take_the_column_of_their_item_type(
        self, collection, choice_type, item_type, expected
    ):
        holder = holder_with(
            chosen=collection[choice_type], plain=collection[item_type]
        )

        assert compiled_type(holder, "postgresql", "chosen") == expected
        assert compiled_type(holder, "postgresql", "plain") == expected

    @pytest.mark.parametrize("collection", [list, set])
    def test_optional_items_with_int_choices_take_integer_items(self, collection):
        holder = holder_with(chosen=collection[OptionalCountChoice])

        assert compiled_type(holder, "postgresql", "chosen") == "INTEGER[]"

    @pytest.mark.parametrize(
        ("content_type", "expected"),
        [
            (FieldSpec(int, choices=[2, 10], required=True), "INTEGER[]"),
            (Literal[2, 10] | None, "INTEGER[]"),
            (CountLiteral, "INTEGER[]"),
            (CountLiteral | None, "INTEGER[]"),
            (OptionalCountLiteral, "INTEGER[]"),
            (Literal[2] | Literal[10], "INTEGER[]"),  # noqa: PYI030
            (Literal[2] | CountLiteral | None, "INTEGER[]"),
            (Annotated[Literal[2, 10], "crew size"] | None, "INTEGER[]"),
            (Annotated[CountLiteral, "crew size"] | None, "INTEGER[]"),
            (Literal[2, None] | None, "INTEGER[]"),  # noqa: PYI061
            (status_item(Size), "INTEGER[]"),
            (Literal[2, "a"] | None, "VARCHAR[]"),
            (Literal[2] | Literal["a"], "VARCHAR[]"),  # noqa: PYI030
            (Literal[2] | str, "VARCHAR[]"),
            (Literal[True, 1] | None, "VARCHAR[]"),
            (Literal[None] | None, "VARCHAR[]"),  # noqa: PYI061
            (status_item(MixedStage), "VARCHAR[]"),
            (SelfReference, "VARCHAR[]"),
            (Unresolved, "VARCHAR[]"),
        ],
        ids=[
            "integer-field",
            "literal",
            "alias",
            "optional-alias",
            "alias-of-an-optional-alias",
            "union-of-literals",
            "union-of-a-literal-and-an-alias",
            "annotated-literal",
            "annotated-alias",
            "literal-with-none",
            "status-with-int-values",
            "int-and-str",
            "union-of-int-and-str-literals",
            "literal-or-str",
            "bool-and-int",
            "only-none",
            "status-with-mixed-values",
            "alias-that-names-itself",
            "alias-that-does-not-evaluate",
        ],
    )
    def test_a_content_type_with_choices_takes_the_type_the_choices_share(
        self, content_type, expected
    ):
        holder = holder_of_content(content_type)

        assert compiled_type(holder, "postgresql", "items") == expected

    def test_datetime_items_with_choices_are_stored_in_utc(self):
        table, _ = table_and_engine(
            holder_with(chosen=list[MomentChoice]), "postgresql"
        )

        assert isinstance(table.c["chosen"].type.item_type, UTCDateTime)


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
