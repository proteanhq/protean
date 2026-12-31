import datetime
import decimal
import enum
import pathlib
import uuid
from typing import Annotated, Literal

import pytest
from sqlalchemy import text
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import DataError, InvalidRequestError, ProgrammingError

from hooks.migration_guide import assemble
from protean import Aggregate, ValueObject
from protean.domain import Domain
from protean.exceptions import TransactionError, ValidationError
from protean.fields import FieldSpec, field
from tests.adapters.database.sqlalchemy_repo.test_enum_and_uuid_column_types import (
    list_field,
    status_item,
)
from tests.shared import POSTGRES_URI, provider_adapter

pytest.importorskip("alembic")
from alembic.runtime.migration import MigrationContext

from protean.adapters.database.schema_migrator.autogenerate import (
    _compare,
    configure_options,
)

pytestmark = [pytest.mark.postgresql, pytest.mark.no_test_domain]


class TypedTagHolder(Aggregate):
    name: str | None = field(max_length=50, default=None)
    tags: list[str]


class TypedScoreHolder(Aggregate):
    player: str | None = field(max_length=50, default=None)
    scores: list[int]


class Size(enum.Enum):
    SMALL = 2
    LARGE = 10


class Grade(enum.IntEnum):
    JUNIOR = 1
    SENIOR = 2


class Color(enum.Enum):
    RED = "red"


class Holiday(enum.Enum):
    NEW_YEAR = datetime.date(2026, 1, 1)


class Opening(enum.Enum):
    EARLY = datetime.time(9, 30)


class Rest(enum.Enum):
    LONG = datetime.timedelta(days=2, hours=2)


class Review(enum.Enum):
    FIRST = datetime.datetime(2026, 1, 1, 9, tzinfo=datetime.UTC)


class Money(ValueObject):
    currency: str
    amount: int


TWO_DAYS_TWO_HOURS = datetime.timedelta(days=2, hours=2)
MINUS_ONE_HOUR = datetime.timedelta(hours=-1)
NEW_YEAR = datetime.date(2026, 1, 1)
NINE_IN_CAIRO = datetime.datetime(
    2026, 1, 1, 9, tzinfo=datetime.timezone(datetime.timedelta(hours=2))
)

type CountChoice = Annotated[int, field(choices=[2, 10])]
type CountLiteral = Literal[2, 10]
type GradeChoice = Annotated[Grade, field(choices=[Grade.JUNIOR])]
type OptionalCountChoice = Annotated[int | None, field(choices=[2, 10])]
type RatioChoice = Annotated[float, field(choices=[1.5, 2.5])]
type FlagChoice = Annotated[bool, field(choices=[True])]
type TimeChoice = Annotated[
    datetime.time, field(choices=[datetime.time(9, 30), datetime.time(17)])
]
type DateChoice = Annotated[
    datetime.date, field(choices=[NEW_YEAR, datetime.date(2026, 5, 1)])
]
type MomentChoice = Annotated[
    datetime.datetime,
    field(
        choices=[NINE_IN_CAIRO, datetime.datetime(2026, 5, 1, 9, tzinfo=datetime.UTC)]
    ),
]
type DurationChoice = Annotated[
    datetime.timedelta, field(choices=[TWO_DAYS_TWO_HOURS, MINUS_ONE_HOUR])
]
type RateChoice = Annotated[
    decimal.Decimal, field(choices=[decimal.Decimal("1.50"), decimal.Decimal("2.25")])
]
type LabelChoice = Annotated[str, field(choices=["urgent", "late"])]
type TokenChoice = Annotated[
    uuid.UUID, field(choices=[uuid.UUID(int=1), uuid.UUID(int=2)])
]
type DigestChoice = Annotated[bytes, field(choices=[b"ab", b"cd"])]
type SizeChoice = Annotated[Size, field(choices=[Size.SMALL, Size.LARGE])]


class ChosenItems(Aggregate):
    counts: list[CountChoice] | None = None
    unique_counts: set[CountChoice] | None = None
    optional_counts: list[OptionalCountChoice] | None = None
    ratios: list[RatioChoice] | None = None
    unique_ratios: set[RatioChoice] | None = None
    flags: list[FlagChoice] | None = None
    unique_flags: set[FlagChoice] | None = None
    times: list[TimeChoice] | None = None
    unique_times: set[TimeChoice] | None = None
    dates: list[DateChoice] | None = None
    unique_dates: set[DateChoice] | None = None
    moments: list[MomentChoice] | None = None
    unique_moments: set[MomentChoice] | None = None
    durations: list[DurationChoice] | None = None
    unique_durations: set[DurationChoice] | None = None
    rates: list[RateChoice] | None = None
    unique_rates: set[RateChoice] | None = None
    labels: list[LabelChoice] | None = None
    unique_labels: set[LabelChoice] | None = None
    tokens: list[TokenChoice] | None = None
    unique_tokens: set[TokenChoice] | None = None
    digests: list[DigestChoice] | None = None
    unique_digests: set[DigestChoice] | None = None
    sizes: list[SizeChoice] | None = None
    unique_sizes: set[SizeChoice] | None = None
    integers = list_field(FieldSpec(int, choices=[2, 10], required=True))
    days = list_field(FieldSpec(datetime.date, choices=[NEW_YEAR], required=True))
    decimals = list_field(
        FieldSpec(decimal.Decimal, choices=[decimal.Decimal("1.50")], required=True)
    )
    statuses = list_field(status_item(Size))
    aliased = list_field(CountLiteral)
    optional_aliased = list_field(CountLiteral | None)
    joined = list_field(Literal[2] | Literal[10])  # noqa: PYI030
    literal_with_none = list_field(Literal[2, None] | None)  # noqa: PYI061
    large = list_field(FieldSpec(int, choices=[2147483647, 2147483648], required=True))


class OptionalItems(Aggregate):
    counts: list[int | None] = field(default_factory=list)
    sizes: list[Size | None] = field(default_factory=list)
    unique_counts: set[int | None] = field(default_factory=set)
    times: list[datetime.time | None] = field(default_factory=list)
    unique_times: set[datetime.time | None] = field(default_factory=set)
    durations: list[datetime.timedelta | None] = field(default_factory=list)
    unique_durations: set[datetime.timedelta | None] = field(default_factory=set)
    rates: list[decimal.Decimal | None] = field(default_factory=list)
    unique_rates: set[decimal.Decimal | None] = field(default_factory=set)
    prices: list[Money | None] = field(default_factory=list)
    unique_prices: set[Money | None] = field(default_factory=set)


class Reading(Aggregate):
    values = list_field(int | float)


class Shift(Aggregate):
    headcounts: list[int | None] | None = None
    breaks: list[datetime.timedelta | None] | None = None
    checkins: list[datetime.datetime | None] | None = None
    badges: set[int | None] | None = None
    labels: set[str] | None = None
    digests: set[bytes] | None = None
    tokens: set[uuid.UUID] | None = None
    colors: set[Color] | None = None
    sizes: list[Size | None] | None = None
    ratios: list[float | None] | None = None
    flags: list[bool | None] | None = None
    days: list[datetime.date | None] | None = None
    opens: list[datetime.time | None] | None = None
    rates: list[decimal.Decimal | None] | None = None
    prices: list[Money | None] | None = None
    openings: list[datetime.time] | None = None
    pauses: list[datetime.timedelta] | None = None
    crew_sizes: list[CountChoice] | None = None
    zones: set[CountChoice] | None = None
    rests: list[DurationChoice] | None = None
    handovers: list[MomentChoice] | None = None
    start_times: list[TimeChoice] | None = None
    multipliers: list[RatioChoice] | None = None
    pay_rates: list[RateChoice] | None = None
    uniforms: list[SizeChoice] | None = None
    notes: set[LabelChoice] | None = None
    stations = list_field(FieldSpec(int, choices=[2, 10], required=True))
    approvals = list_field(FieldSpec(bool, choices=[True], required=True))
    holidays = list_field(FieldSpec(datetime.date, choices=[NEW_YEAR], required=True))
    gates = list_field(Literal[2, 10] | None)
    clearances = list_field(Literal[True] | None)
    teams = list_field(CountLiteral)
    closures = list_field(Literal[NEW_YEAR] | None)
    alarms = list_field(Literal[datetime.time(9, 30)] | None)
    reviews = list_field(
        Literal[datetime.datetime(2026, 1, 1, 9, tzinfo=datetime.UTC)] | None
    )
    aware_reviews = list_field(
        Literal[datetime.datetime(2026, 1, 1, 9, tzinfo=datetime.UTC)]
    )
    delays = list_field(Literal[TWO_DAYS_TWO_HOURS] | None)
    stages = list_field(status_item(Size))
    audits = list_field(
        FieldSpec(datetime.datetime, choices=[NINE_IN_CAIRO], required=True)
    )
    holiday_statuses = list_field(status_item(Holiday))
    opening_statuses = list_field(status_item(Opening))
    rest_statuses = list_field(status_item(Rest))
    review_statuses = list_field(status_item(Review))
    grade_statuses = list_field(status_item(Grade))
    grade_literals = list_field(Literal[Grade.JUNIOR] | None)
    size_literals = list_field(Literal[Size.SMALL] | None)
    local_reviews = list_field(Literal[datetime.datetime(2026, 1, 1, 9)] | None)
    grades: list[Grade] | None = None
    chosen_grades: list[GradeChoice] | None = None


MIGRATION_GUIDE = (
    pathlib.Path(__file__).parents[5] / "docs" / "guides" / "migration" / "v0-19.md"
)

CONVERT_INT = """\
ALTER TABLE shift ALTER COLUMN headcounts TYPE integer[] USING headcounts::integer[];
"""

CONVERT_TIMEDELTA = """\
CREATE FUNCTION pg_temp.durations(varchar[]) RETURNS interval[]
LANGUAGE sql STRICT AS $$
  SELECT coalesce(array_agg(
    CASE WHEN x LIKE '-P%' THEN -(substr(x, 2)::interval) ELSE x::interval END
    ORDER BY o), '{}')
  FROM unnest($1) WITH ORDINALITY u(x, o)
$$;
ALTER TABLE shift ALTER COLUMN breaks TYPE interval[] USING pg_temp.durations(breaks);
"""

CONVERT_DATETIME = """\
SET TIME ZONE 'UTC';
ALTER TABLE shift ALTER COLUMN checkins TYPE timestamp[]
    USING checkins::timestamptz[]::timestamp[];
RESET TIME ZONE;
"""

CONVERT_SET = """\
ALTER TABLE shift ALTER COLUMN badges TYPE varchar[] USING badges::varchar[];
"""


def cast_statement(attribute, column_type):
    """Build the guide's ``int`` statement for another column and type."""
    return CONVERT_INT.replace("headcounts", attribute).replace(
        "integer[]", column_type
    )


def column_type_of(domain, table, attribute):
    """Return the type of a column in the database, such as ``integer[]``."""
    engine = provider_adapter(domain, "default")._engine
    with engine.connect() as connection:
        return connection.scalar(
            text(
                "SELECT format_type(atttypid, NULL) FROM pg_attribute "
                "WHERE attrelid = CAST(:table AS regclass) AND attname = :attribute"
            ),
            {"table": table, "attribute": attribute},
        )


def store_as_text(domain, attribute, stored, column_type="varchar[]"):
    """Give the column the type ``column_type`` and store ``stored`` in one row.

    Returns the identifier of the row.
    """
    shift = Shift()
    domain.repository_for(Shift).add(shift)
    engine = provider_adapter(domain, "default")._engine
    with engine.begin() as connection:
        connection.execute(
            text(
                f"ALTER TABLE shift ALTER COLUMN {attribute} TYPE {column_type} "
                "USING NULL"
            )
        )
        connection.execute(
            text(f"UPDATE shift SET {attribute} = :stored"), {"stored": stored}
        )
    # A statement compiled before the change keeps the result processors of the
    # old column type. An application that starts on the text column has none.
    engine.clear_compiled_cache()
    return shift.id


@pytest.fixture
def domain(monkeypatch):
    # The test server runs in UTC, which hides a datetime bound in local time.
    monkeypatch.setenv("PGTZ", "Asia/Kolkata")
    domain = Domain(
        name="PostgresTypedLists",
        config={
            "databases": {
                "default": {"provider": "postgresql", "database_uri": POSTGRES_URI}
            }
        },
    )
    domain.register(TypedTagHolder)
    domain.register(TypedScoreHolder)
    domain.register(OptionalItems)
    domain.register(ChosenItems)
    domain.register(Reading)
    domain.register(Shift)
    domain.init(traverse=False)

    with domain.domain_context():
        domain.setup_database()
        try:
            yield domain
        finally:
            domain.drop_database()
            domain.close()


def column_type(domain, aggregate_cls, attribute):
    provider = provider_adapter(domain, "default")
    table = provider.model_for(aggregate_cls).__table__
    return table.c[attribute].type.compile(dialect=postgresql.dialect())


class TestTypedListColumns:
    def test_a_list_of_str_is_a_varchar_array(self, domain):
        assert column_type(domain, TypedTagHolder, "tags") == "VARCHAR[]"

    def test_a_list_of_int_is_an_integer_array(self, domain):
        assert column_type(domain, TypedScoreHolder, "scores") == "INTEGER[]"

    def test_a_list_of_str_loads_back(self, domain):
        repo = domain.repository_for(TypedTagHolder)
        item = TypedTagHolder(name="Item1", tags=["a", "b", "c"])
        repo.add(item)

        assert repo.get(item.id).tags == ["a", "b", "c"]

    def test_a_list_of_int_loads_back(self, domain):
        repo = domain.repository_for(TypedScoreHolder)
        board = TypedScoreHolder(player="Alice", scores=[100, 200, 300])
        repo.add(board)

        assert repo.get(board.id).scores == [100, 200, 300]


class TestOptionalItems:
    @pytest.mark.parametrize(
        ("attribute", "column_type", "items"),
        [
            ("counts", "integer[]", [2, None, 10]),
            ("sizes", "integer[]", [Size.SMALL, None]),
            ("unique_counts", "integer[]", {2, None, 10}),
            ("times", "time without time zone[]", [datetime.time(9, 30), None]),
            ("unique_times", "time without time zone[]", {datetime.time(9, 30), None}),
            ("durations", "interval[]", [datetime.timedelta(hours=-1), None]),
            (
                "unique_durations",
                "interval[]",
                {datetime.timedelta(days=2, hours=2), None},
            ),
            ("rates", "numeric[]", [decimal.Decimal("1.50"), None]),
            ("unique_rates", "numeric[]", {decimal.Decimal("1.50"), None}),
            ("prices", "json[]", [Money(currency="USD", amount=10), None]),
            ("unique_prices", "json[]", {Money(currency="USD", amount=10), None}),
        ],
    )
    def test_the_items_load_back(self, domain, attribute, column_type, items):
        repo = domain.repository_for(OptionalItems)
        saved = OptionalItems(**{attribute: items})
        repo.add(saved)

        assert column_type_of(domain, "optional_items", attribute) == column_type
        assert getattr(repo.get(saved.id), attribute) == items

    def test_an_item_of_a_union_of_types_loads_back(self, domain):
        repo = domain.repository_for(Reading)
        reading = Reading(values=[1.5])
        repo.add(reading)

        assert repo.get(reading.id).values == [1.5]


class TestItemsWithChoices:
    CASES = [
        ("counts", "integer[]", [2, 10]),
        ("optional_counts", "integer[]", [2, None]),
        ("ratios", "double precision[]", [1.5, 2.5]),
        ("flags", "boolean[]", [True]),
        (
            "times",
            "time without time zone[]",
            [datetime.time(9, 30), datetime.time(17)],
        ),
        ("dates", "date[]", [NEW_YEAR]),
        ("moments", "timestamp without time zone[]", [NINE_IN_CAIRO]),
        ("durations", "interval[]", [TWO_DAYS_TWO_HOURS, MINUS_ONE_HOUR]),
        ("rates", "numeric[]", [decimal.Decimal("1.50")]),
        ("labels", "character varying[]", ["urgent", "late"]),
        ("tokens", "character varying[]", [uuid.UUID(int=1)]),
        ("digests", "character varying[]", [b"ab", b"cd"]),
        ("sizes", "integer[]", [Size.SMALL, Size.LARGE]),
        ("integers", "integer[]", [2, 10]),
        ("days", "date[]", [NEW_YEAR]),
        ("decimals", "numeric[]", [decimal.Decimal("1.50")]),
        ("statuses", "integer[]", [2, 10]),
        ("aliased", "integer[]", [2, 10]),
        ("optional_aliased", "integer[]", [2, None]),
        ("joined", "integer[]", [2, 10]),
        ("literal_with_none", "integer[]", [2, None]),
        ("large", "integer[]", [2147483647]),
    ]

    @pytest.mark.parametrize(
        ("attribute", "column_type", "items"),
        [
            *CASES,
            *[
                (f"unique_{attribute}", column_type, set(items))
                for attribute, column_type, items in CASES
                if f"unique_{attribute}" in ChosenItems.__annotations__
            ],
        ],
    )
    def test_the_items_load_back(self, domain, attribute, column_type, items):
        repo = domain.repository_for(ChosenItems)
        saved = ChosenItems(**{attribute: items})
        repo.add(saved)

        assert column_type_of(domain, "chosen_items", attribute) == column_type
        assert getattr(repo.get(saved.id), attribute) == items

    def test_a_choice_above_the_integer_range_fails_to_save(self, domain):
        with pytest.raises(TransactionError, match="integer out of range") as error:
            domain.repository_for(ChosenItems).add(ChosenItems(large=[2147483648]))

        assert isinstance(error.value.__cause__, DataError)

    def test_an_update_of_a_loaded_aggregate_loads_back(self, domain):
        repo = domain.repository_for(ChosenItems)
        saved = ChosenItems(
            integers=[2],
            durations=[TWO_DAYS_TWO_HOURS],
            moments=[NINE_IN_CAIRO],
            unique_rates={decimal.Decimal("1.50")},
        )
        repo.add(saved)
        assert {
            attribute: column_type_of(domain, "chosen_items", attribute)
            for attribute in ("integers", "durations", "moments", "unique_rates")
        } == {
            "integers": "integer[]",
            "durations": "interval[]",
            "moments": "timestamp without time zone[]",
            "unique_rates": "numeric[]",
        }

        loaded = repo.get(saved.id)
        loaded.integers = [10]
        loaded.durations = [MINUS_ONE_HOUR]
        loaded.moments = [datetime.datetime(2026, 5, 1, 9, tzinfo=datetime.UTC)]
        loaded.unique_rates = {decimal.Decimal("2.25")}
        repo.add(loaded)

        updated = repo.get(saved.id)
        assert updated.integers == [10]
        assert updated.durations == [MINUS_ONE_HOUR]
        assert updated.moments == [
            datetime.datetime(2026, 5, 1, 9, tzinfo=datetime.UTC)
        ]
        assert updated.unique_rates == {decimal.Decimal("2.25")}

    @pytest.mark.parametrize("lookup", ["", "__contains"], ids=["exact", "contains"])
    @pytest.mark.parametrize(
        ("attribute", "column_type", "items", "other"),
        [
            ("integers", "integer[]", [2], [10]),
            (
                "moments",
                "timestamp without time zone[]",
                [NINE_IN_CAIRO],
                [datetime.datetime(2026, 5, 1, 9, tzinfo=datetime.UTC)],
            ),
            ("durations", "interval[]", [MINUS_ONE_HOUR], [TWO_DAYS_TWO_HOURS]),
        ],
        ids=["int", "datetime", "timedelta"],
    )
    def test_a_filter_finds_the_matching_row(
        self, domain, attribute, column_type, items, other, lookup
    ):
        assert column_type_of(domain, "chosen_items", attribute) == column_type
        repo = domain.repository_for(ChosenItems)
        match = ChosenItems(**{attribute: items})
        repo.add(match)
        repo.add(ChosenItems(**{attribute: other}))

        found = repo._dao.query.filter(**{f"{attribute}{lookup}": items}).all()

        assert [item.id for item in found.items] == [match.id]


class TestConvertingATextColumn:
    """The statements in the 0.19 migration guide convert the text columns of 0.18."""

    def convert(self, domain, attribute, stored, statements, column_type="varchar[]"):
        """Store ``stored`` as text, run ``statements``, and load the field."""
        created_type = column_type_of(domain, "shift", attribute)
        shift_id = store_as_text(domain, attribute, stored, column_type)

        engine = provider_adapter(domain, "default")._engine
        with engine.connect() as connection:
            # The statements must not depend on the time zone of the session.
            connection.execute(text("SET TIME ZONE 'Asia/Kolkata'"))
            connection.execute(text(statements))
            connection.commit()
            # The session settings and the temporary function must not return
            # to the pool with the connection.
            connection.invalidate()

        assert column_type_of(domain, "shift", attribute) == created_type
        return getattr(domain.repository_for(Shift).get(shift_id), attribute)

    @pytest.mark.parametrize(
        "statements",
        [CONVERT_INT, CONVERT_TIMEDELTA, CONVERT_DATETIME, CONVERT_SET],
        ids=["int", "timedelta", "datetime", "set"],
    )
    def test_the_guide_gives_the_statements(self, statements):
        assert f"```sql\n{statements}```" in assemble(MIGRATION_GUIDE)

    def test_int_items(self, domain):
        items = self.convert(domain, "headcounts", ["2", None, "10"], CONVERT_INT)

        assert column_type_of(domain, "shift", "headcounts") == "integer[]"
        assert items == [2, None, 10]

    @pytest.mark.parametrize(
        "attribute", ["crew_sizes", "stations", "gates", "teams", "stages"]
    )
    def test_int_items_with_choices(self, domain, attribute):
        statement = cast_statement(attribute, "integer[]")

        items = self.convert(domain, attribute, ["2", "10"], statement)

        assert column_type_of(domain, "shift", attribute) == "integer[]"
        assert items == [2, 10]

    def test_a_set_of_int_items_with_choices(self, domain):
        statements = CONVERT_SET.replace("badges", "zones") + cast_statement(
            "zones", "integer[]"
        )

        items = self.convert(domain, "zones", "{2,10}", statements, "varchar")

        assert column_type_of(domain, "shift", "zones") == "integer[]"
        assert items == {2, 10}

    def test_timedelta_items_with_choices(self, domain):
        statements = CONVERT_TIMEDELTA.replace("breaks", "rests")

        items = self.convert(domain, "rests", ["P2DT2H", "-PT1H"], statements)

        assert column_type_of(domain, "shift", "rests") == "interval[]"
        assert items == [TWO_DAYS_TWO_HOURS, MINUS_ONE_HOUR]

    @pytest.mark.parametrize(
        ("attribute", "column_type", "database_type", "stored", "loaded"),
        [
            ("multipliers", "float[]", "double precision[]", "1.5", 1.5),
            ("approvals", "boolean[]", "boolean[]", "true", True),
            ("clearances", "boolean[]", "boolean[]", "true", True),
            ("holidays", "date[]", "date[]", "2026-01-01", NEW_YEAR),
            ("closures", "date[]", "date[]", "2026-01-01", NEW_YEAR),
            (
                "start_times",
                "time[]",
                "time without time zone[]",
                "09:30:00",
                datetime.time(9, 30),
            ),
            (
                "alarms",
                "time[]",
                "time without time zone[]",
                "09:30:00",
                datetime.time(9, 30),
            ),
            ("pay_rates", "numeric[]", "numeric[]", "1.50", decimal.Decimal("1.50")),
            ("uniforms", "integer[]", "integer[]", "2", Size.SMALL),
            ("grade_literals", "integer[]", "integer[]", "1", Grade.JUNIOR),
        ],
    )
    def test_items_with_choices_take_the_cast_of_their_item_type(
        self, domain, attribute, column_type, database_type, stored, loaded
    ):
        statement = cast_statement(attribute, column_type)

        items = self.convert(domain, attribute, [stored], statement)

        assert column_type_of(domain, "shift", attribute) == database_type
        assert items == [loaded]

    @pytest.mark.parametrize(
        ("attribute", "stored", "loaded"),
        [
            ("handovers", "2026-01-01T09:00:00+02:00", NINE_IN_CAIRO),
            ("audits", "2026-01-01T09:00:00+02:00", NINE_IN_CAIRO),
            (
                "reviews",
                "2026-01-01T09:00:00+00:00",
                datetime.datetime(2026, 1, 1, 9, tzinfo=datetime.UTC),
            ),
        ],
    )
    def test_datetime_items_with_choices(self, domain, attribute, stored, loaded):
        statements = CONVERT_DATETIME.replace("checkins", attribute)

        items = self.convert(domain, attribute, [stored], statements)

        assert (
            column_type_of(domain, "shift", attribute)
            == "timestamp without time zone[]"
        )
        assert items == [loaded]

    @pytest.mark.parametrize(
        ("attribute", "stored", "statements"),
        [
            ("size_literals", "2", cast_statement("size_literals", "integer[]")),
            (
                "local_reviews",
                "2026-01-01T09:00:00",
                CONVERT_DATETIME.replace("checkins", "local_reviews"),
            ),
        ],
        ids=["enum-member", "datetime-with-no-offset"],
    )
    def test_a_literal_item_that_fails_to_load_after_conversion(
        self, domain, attribute, stored, statements
    ):
        with pytest.raises(ValidationError) as error:
            self.convert(domain, attribute, [stored], statements)

        assert list(error.value.messages) == [attribute]

    def test_enum_items_with_int_values(self, domain):
        statement = cast_statement("sizes", "integer[]")

        items = self.convert(domain, "sizes", ["2", None], statement)

        assert items == [Size.SMALL, None]

    @pytest.mark.parametrize(
        ("label", "column_type", "attribute", "stored", "loaded"),
        [
            ("`float`", "float[]", "ratios", "1.5", 1.5),
            ("`bool`", "boolean[]", "flags", "true", True),
            (
                "`date`",
                "date[]",
                "days",
                "2026-01-01",
                datetime.date(2026, 1, 1),
            ),
            ("`time`", "time[]", "opens", "09:30:00+02", datetime.time(9, 30)),
            ("`Decimal`", "numeric[]", "rates", "1.50", decimal.Decimal("1.50")),
            (
                "A value object",
                "json[]",
                "prices",
                '{"currency": "USD", "amount": 10}',
                Money(currency="USD", amount=10),
            ),
        ],
    )
    def test_items_of_the_cast_table(
        self, domain, label, column_type, attribute, stored, loaded
    ):
        row = f"| {label} | `{column_type}` |\n"
        assert row in assemble(MIGRATION_GUIDE)

        statement = cast_statement(attribute, column_type)
        items = self.convert(domain, attribute, [stored, None], statement)

        assert items == [loaded, None]

    @pytest.mark.parametrize(
        "stored",
        [
            ["P2DT2H", None, "-PT1H"],
            ["2 days 02:00:00", None, "-1 days +23:00:00"],
        ],
        ids=["iso-8601", "interval-text-of-0.18"],
    )
    def test_timedelta_items(self, domain, stored):
        items = self.convert(domain, "breaks", stored, CONVERT_TIMEDELTA)

        assert column_type_of(domain, "shift", "breaks") == "interval[]"
        assert items == [
            datetime.timedelta(days=2, hours=2),
            None,
            datetime.timedelta(hours=-1),
        ]

    def test_a_list_of_time(self, domain):
        statement = cast_statement("openings", "time[]")

        items = self.convert(domain, "openings", "{09:00:00,10:00:00}", statement)

        assert column_type_of(domain, "shift", "openings") == "time without time zone[]"
        assert items == [datetime.time(9), datetime.time(10)]

    def test_a_list_of_timedelta(self, domain):
        statements = CONVERT_TIMEDELTA.replace("breaks", "pauses")
        stored = '{1 day 02:00:00,"-1 days +23:00:00"}'

        items = self.convert(domain, "pauses", stored, statements)

        assert column_type_of(domain, "shift", "pauses") == "interval[]"
        assert items == [
            datetime.timedelta(days=1, hours=2),
            datetime.timedelta(hours=-1),
        ]

    @pytest.mark.parametrize("stored", [[], None], ids=["empty", "null"])
    def test_a_timedelta_column_with_no_items(self, domain, stored):
        assert self.convert(domain, "breaks", stored, CONVERT_TIMEDELTA) == stored

    def test_datetime_items_keep_their_instant(self, domain):
        items = self.convert(
            domain,
            "checkins",
            ["2026-01-01T09:00:00+02:00", None, "2026-01-01T09:00:00"],
            CONVERT_DATETIME,
        )

        assert items == [
            datetime.datetime(2026, 1, 1, 7, tzinfo=datetime.UTC),
            None,
            datetime.datetime(2026, 1, 1, 9, tzinfo=datetime.UTC),
        ]

    @pytest.mark.parametrize(
        ("stored", "loaded"),
        [("{2,NULL,10}", {2, None, 10}), ("{}", set()), (None, None)],
        ids=["items", "empty", "null"],
    )
    def test_a_set_of_int_items(self, domain, stored, loaded):
        statements = CONVERT_SET + cast_statement("badges", "integer[]")

        items = self.convert(domain, "badges", stored, statements, "varchar")

        assert items == loaded

    def test_a_set_of_str_items(self, domain):
        statement = CONVERT_SET.replace("badges", "labels")

        items = self.convert(domain, "labels", "{urgent,late}", statement, "varchar")

        assert items == {"urgent", "late"}


class TestBeforeConversion:
    """The 0.19 migration guide lists what fails on an unconverted text column."""

    @pytest.mark.parametrize(
        "attribute", ["ratios", "rates", "multipliers", "pay_rates"]
    )
    @pytest.mark.parametrize("stored", [["1.5"], [], None])
    def test_a_numeric_list_fails_to_load(self, domain, attribute, stored):
        shift_id = store_as_text(domain, attribute, stored)

        with pytest.raises(InvalidRequestError, match="Unknown PG numeric type: 1015"):
            domain.repository_for(Shift).get(shift_id)

    @pytest.mark.parametrize(
        ("attribute", "stored"),
        [
            ("sizes", "2"),
            ("prices", '{"currency": "USD", "amount": 10}'),
            ("breaks", "-1 days +23:00:00"),
            ("opens", "09:30:00+00"),
            ("uniforms", "2"),
            ("rests", "-1 days +23:00:00"),
            ("start_times", "09:30:00+00"),
            ("gates", "2"),
            ("clearances", "true"),
            ("teams", "2"),
            ("closures", "2026-01-01"),
            ("alarms", "09:30:00"),
            ("reviews", "2026-01-01T09:00:00+00:00"),
            ("delays", "P2DT2H"),
            ("stages", "2"),
            ("holiday_statuses", "2026-01-01"),
            ("opening_statuses", "09:30:00"),
            ("rest_statuses", "2 days 02:00:00"),
            ("grade_statuses", "1"),
            ("grade_literals", "1"),
            ("size_literals", "2"),
            ("local_reviews", "2026-01-01T09:00:00"),
        ],
    )
    def test_an_item_fails_to_load(self, domain, attribute, stored):
        shift_id = store_as_text(domain, attribute, [stored])

        with pytest.raises(ValidationError) as error:
            domain.repository_for(Shift).get(shift_id)

        assert list(error.value.messages) == [attribute]

    @pytest.mark.parametrize(
        ("attribute", "stored", "loaded"),
        [
            ("stations", "2", 2),
            ("approvals", "true", True),
            ("holidays", "2026-01-01", NEW_YEAR),
        ],
    )
    def test_an_item_of_a_field_function_with_choices_loads(
        self, domain, attribute, stored, loaded
    ):
        shift_id = store_as_text(domain, attribute, [stored])

        items = getattr(domain.repository_for(Shift).get(shift_id), attribute)

        assert items == [loaded]

    @pytest.mark.parametrize("attribute", ["grades", "chosen_grades"])
    def test_an_int_enum_item_loads(self, domain, attribute):
        shift_id = store_as_text(domain, attribute, ["1"])

        items = getattr(domain.repository_for(Shift).get(shift_id), attribute)

        assert items == [Grade.JUNIOR]

    def test_a_none_item_of_a_literal_loads(self, domain):
        shift_id = store_as_text(domain, "gates", [None])

        assert domain.repository_for(Shift).get(shift_id).gates == [None]

    def test_datetime_items_load_in_utc(self, domain):
        shift_id = store_as_text(
            domain,
            "checkins",
            ["2026-01-01T09:00:00+02:00", None, "2026-01-01T09:00:00"],
        )

        items = domain.repository_for(Shift).get(shift_id).checkins

        assert [item and item.isoformat() for item in items] == [
            "2026-01-01T07:00:00+00:00",
            None,
            "2026-01-01T09:00:00+00:00",
        ]

    def test_a_new_datetime_item_loads_utc_aware(self, domain):
        store_as_text(domain, "checkins", None)
        repo = domain.repository_for(Shift)
        shift = Shift(checkins=[NINE_IN_CAIRO])
        repo.add(shift)

        [checkin] = repo.get(shift.id).checkins
        assert checkin == datetime.datetime(2026, 1, 1, 7, tzinfo=datetime.UTC)
        assert checkin.utcoffset() == datetime.timedelta(0)

    @pytest.mark.parametrize(
        ("attribute", "item"),
        [
            ("handovers", NINE_IN_CAIRO),
            ("audits", NINE_IN_CAIRO),
            ("review_statuses", Review.FIRST.value),
            (
                "aware_reviews",
                datetime.datetime(2026, 1, 1, 9, tzinfo=datetime.UTC),
            ),
        ],
    )
    def test_a_new_datetime_item_with_choices_loads_in_utc(
        self, domain, attribute, item
    ):
        store_as_text(domain, attribute, None)
        repo = domain.repository_for(Shift)
        shift = Shift(**{attribute: [item]})
        repo.add(shift)

        loaded = getattr(repo.get(shift.id), attribute)
        assert loaded == [item]
        assert loaded[0].utcoffset() == datetime.timedelta(0)

    @pytest.mark.parametrize(
        "criteria",
        [
            {"headcounts": [2]},
            {"headcounts__contains": [2]},
            {"headcounts__overlap": [2]},
            {"headcounts__any": 2},
        ],
        ids=["exact", "contains", "overlap", "any"],
    )
    def test_a_filter_fails(self, domain, criteria):
        store_as_text(domain, "headcounts", ["2"])
        query = domain.repository_for(Shift)._dao.query.filter(**criteria)

        with pytest.raises(ProgrammingError, match="operator does not exist"):
            query.all()

    def test_a_set_of_str_loads_as_single_characters(self, domain):
        shift_id = store_as_text(domain, "labels", "{urgent}", "varchar")

        assert domain.repository_for(Shift).get(shift_id).labels == set("{urgent}")


class TestGeneratedMigration:
    """The 0.19 migration guide says which columns a generated migration alters."""

    def differences(self, domain):
        """Return the lines ``protean db check`` reports for the database."""
        provider = provider_adapter(domain, "default")
        metadata = provider.metadata
        with provider._engine.connect() as connection:
            context = MigrationContext.configure(
                connection, opts=configure_options(metadata, "postgresql", connection)
            )
            return _compare(context, metadata)

    @pytest.mark.parametrize(
        "attribute",
        [
            "headcounts",
            "sizes",
            "breaks",
            "checkins",
            "ratios",
            "flags",
            "days",
            "opens",
            "rates",
            "prices",
            "openings",
            "pauses",
            "crew_sizes",
            "stations",
            "gates",
            "teams",
            "stages",
        ],
    )
    def test_it_alters_a_list_column(self, domain, attribute):
        store_as_text(domain, attribute, None)

        assert self.differences(domain) == [f"modify_type shift.{attribute}"]

    def test_it_alters_a_set_column_with_int_items(self, domain):
        store_as_text(domain, "badges", None, "varchar")

        assert self.differences(domain) == ["modify_type shift.badges"]

    @pytest.mark.parametrize(
        "attribute", ["labels", "digests", "tokens", "colors", "notes"]
    )
    def test_it_leaves_out_a_set_column_with_text_items(self, domain, attribute):
        assert column_type_of(domain, "shift", attribute) == "character varying[]"
        store_as_text(domain, attribute, None, "varchar")

        assert column_type_of(domain, "shift", attribute) == "character varying"
        assert self.differences(domain) == []
