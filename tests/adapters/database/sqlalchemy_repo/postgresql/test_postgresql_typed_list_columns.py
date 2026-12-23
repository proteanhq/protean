import datetime
import decimal
import enum
import pathlib

import pytest
from sqlalchemy import text
from sqlalchemy.dialects import postgresql

from protean import Aggregate, ValueObject
from protean.domain import Domain
from protean.fields import String, field
from tests.shared import POSTGRES_URI, provider_adapter

pytestmark = [pytest.mark.postgresql, pytest.mark.no_test_domain]


class TypedTagHolder(Aggregate):
    name: String(max_length=50)
    tags: list[str]


class TypedScoreHolder(Aggregate):
    player: String(max_length=50)
    scores: list[int]


class Size(enum.Enum):
    SMALL = 2
    LARGE = 10


class Money(ValueObject):
    currency: str
    amount: int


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


class Shift(Aggregate):
    headcounts: list[int | None] = field(default_factory=list)
    breaks: list[datetime.timedelta | None] = field(default_factory=list)
    checkins: list[datetime.datetime | None] = field(default_factory=list)


MIGRATION_GUIDE = (
    pathlib.Path(__file__).parents[5] / "docs" / "reference" / "migration" / "v0-19.md"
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
"""


@pytest.fixture
def domain():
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
        ("attribute", "items"),
        [
            ("counts", [2, None, 10]),
            ("sizes", [Size.SMALL, None]),
            ("unique_counts", {2, None, 10}),
            ("times", [datetime.time(9, 30), None]),
            ("unique_times", {datetime.time(9, 30), None}),
            ("durations", [datetime.timedelta(hours=-1), None]),
            ("unique_durations", {datetime.timedelta(days=2, hours=2), None}),
            ("rates", [decimal.Decimal("1.50"), None]),
            ("unique_rates", {decimal.Decimal("1.50"), None}),
            ("prices", [Money(currency="USD", amount=10), None]),
            ("unique_prices", {Money(currency="USD", amount=10), None}),
        ],
    )
    def test_the_items_load_back(self, domain, attribute, items):
        repo = domain.repository_for(OptionalItems)
        saved = OptionalItems(**{attribute: items})
        repo.add(saved)

        assert getattr(repo.get(saved.id), attribute) == items


class TestConvertingAVarcharArray:
    """The statements in the 0.19 migration guide convert a ``VARCHAR[]`` column."""

    def convert(self, domain, attribute, stored, statements):
        """Store ``stored`` as text items, run ``statements``, and load the field.

        Returns the column's type in the database and the loaded items.
        """
        repo = domain.repository_for(Shift)
        shift = Shift()
        repo.add(shift)
        engine = provider_adapter(domain, "default")._engine

        with engine.begin() as connection:
            connection.execute(
                text(
                    f"ALTER TABLE shift ALTER COLUMN {attribute} TYPE varchar[] "
                    f"USING {attribute}::varchar[]"
                )
            )
            connection.execute(
                text(f"UPDATE shift SET {attribute} = :items"), {"items": stored}
            )

        with engine.connect() as connection:
            connection.execute(text(statements))
            connection.commit()
            column_type = connection.scalar(
                text(f"SELECT pg_typeof({attribute})::text FROM shift")
            )
            # The guide's session settings and temporary function must not
            # return to the pool with the connection.
            connection.invalidate()

        return column_type, getattr(repo.get(shift.id), attribute)

    @pytest.mark.parametrize(
        "statements",
        [CONVERT_INT, CONVERT_TIMEDELTA, CONVERT_DATETIME],
        ids=["int", "timedelta", "datetime"],
    )
    def test_the_guide_gives_the_statements(self, statements):
        assert f"```sql\n{statements}```" in MIGRATION_GUIDE.read_text(encoding="utf-8")

    def test_int_items(self, domain):
        column_type, items = self.convert(
            domain, "headcounts", ["2", None, "10"], CONVERT_INT
        )

        assert column_type == "integer[]"
        assert items == [2, None, 10]

    @pytest.mark.parametrize(
        "stored",
        [
            ["P2DT2H", None, "-PT1H"],
            ["2 days 02:00:00", None, "-1 days +23:00:00"],
        ],
        ids=["iso-8601", "interval-text-of-0.18"],
    )
    def test_timedelta_items(self, domain, stored):
        column_type, items = self.convert(domain, "breaks", stored, CONVERT_TIMEDELTA)

        assert column_type == "interval[]"
        assert items == [
            datetime.timedelta(days=2, hours=2),
            None,
            datetime.timedelta(hours=-1),
        ]

    def test_datetime_items_keep_their_instant(self, domain):
        column_type, items = self.convert(
            domain,
            "checkins",
            ["2026-01-01T09:00:00+02:00", None, "2026-01-01T09:00:00"],
            CONVERT_DATETIME,
        )

        assert column_type == "timestamp without time zone[]"
        assert items == [
            datetime.datetime(2026, 1, 1, 7, tzinfo=datetime.UTC),
            None,
            datetime.datetime(2026, 1, 1, 9, tzinfo=datetime.UTC),
        ]

    def test_datetime_items_load_as_stored_before_conversion(self, domain):
        column_type, items = self.convert(
            domain,
            "checkins",
            ["2026-01-01T09:00:00+02:00", None, "2026-01-01T09:00:00"],
            "SELECT 1",
        )

        assert column_type == "character varying[]"
        assert [item and item.isoformat() for item in items] == [
            "2026-01-01T09:00:00+02:00",
            None,
            "2026-01-01T09:00:00",
        ]
