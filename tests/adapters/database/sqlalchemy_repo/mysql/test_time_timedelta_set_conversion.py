"""Run the MySQL and MariaDB statements of the 0.19 guide on both servers."""

import datetime
import decimal
import enum
import pathlib
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from hooks.migration_guide import assemble
from protean import Aggregate, ValueObject
from protean.domain import Domain
from tests.shared import MARIADB_URI, MYSQL_URI, provider_adapter
from tests.support.migrations import fresh_database

pytest.importorskip("alembic")
from alembic.runtime.migration import MigrationContext

from protean.adapters.database.schema_migrator.autogenerate import (
    _compare,
    configure_options,
)

pytestmark = [pytest.mark.mysql, pytest.mark.no_test_domain]

MIGRATION_GUIDE = (
    pathlib.Path(__file__).parents[5] / "docs" / "guides" / "migration" / "v0-19.md"
)

CONVERT_TIME = """\
ALTER TABLE slot MODIFY opens TIME(6) NULL;
"""

REWRITE_TIMEDELTA = """\
UPDATE slot SET length = TIMESTAMPADD(MICROSECOND,
  IF(length LIKE '-%', -1, 1) * (
    ABS(CAST(SUBSTRING_INDEX(length, ':', 1) AS SIGNED)) * 3600000000
    + CAST(SUBSTRING_INDEX(SUBSTRING_INDEX(length, ':', 2), ':', -1) AS SIGNED) * 60000000
    + CAST(SUBSTRING_INDEX(length, ':', -1) AS DECIMAL(8, 6)) * 1000000),
  '1970-01-01')
WHERE length NOT LIKE '% %';
"""

REWRITE_OLDER_TIMEDELTA = """\
UPDATE slot SET length = TIMESTAMPADD(MICROSECOND,
  CAST(SUBSTRING_INDEX(length, ':', 1) AS SIGNED) * 3600000000
    + CAST(SUBSTRING_INDEX(SUBSTRING_INDEX(length, ':', 2), ':', -1) AS SIGNED) * 60000000
    + CAST(SUBSTRING_INDEX(length, ':', -1) AS DECIMAL(8, 6)) * 1000000,
  '1970-01-01')
WHERE length NOT LIKE '% %';
"""

ONE_DIGIT_HOUR = "AND length LIKE '-_:%'"

LIST_AMBIGUOUS = """\
    SELECT id, length FROM slot
    WHERE length REGEXP '^-[1-9][0-9]+:' AND length NOT LIKE '%:00:00';
"""

ALTER_TIMEDELTA = """\
ALTER TABLE slot MODIFY length DATETIME(6) NULL;
"""

CONVERT_SET = """\
UPDATE slot SET tags = JSON_ARRAY(tags) WHERE tags IS NOT NULL;
ALTER TABLE slot MODIFY tags JSON NULL;
"""

NUMBER_ITEM = "CONCAT('[', tags, ']')"

BOOL_ITEM = "IF(tags = '1', '[true]', '[false]')"

DATETIME_ITEM = "JSON_ARRAY(CONCAT(REPLACE(tags, ' ', 'T'), '+00:00'))"

ITEM_TWICE = "JSON_ARRAY(tags, tags)"

BYTES_ITEM = r"JSON_ARRAY(REPLACE(TO_BASE64(tags), '\n', ''))"

REWRITE_OLDER_TIMEDELTA_ITEM = """\
    UPDATE slot JOIN (
      SELECT id, CAST(SUBSTRING_INDEX(waits, ':', 1) AS SIGNED) * 3600
        + CAST(SUBSTRING_INDEX(SUBSTRING_INDEX(waits, ':', 2), ':', -1) AS SIGNED) * 60
        + CAST(SUBSTRING_INDEX(waits, ':', -1) AS DECIMAL(8, 6)) AS seconds
      FROM slot WHERE waits IS NOT NULL
    ) AS old USING (id)
    SET waits = JSON_ARRAY(CONCAT(IF(seconds < 0, '-', ''),
      'P', ABS(seconds) DIV 86400, 'DT', ABS(seconds) MOD 86400, 'S'));
"""

ENUM_ITEM = (
    """UPDATE slot SET colors = '["red"]' WHERE colors IN ('Color.RED', 'red')"""
)

NUMBER_ENUM_VALUE = "'[1]'"

VALUE_OBJECT_ITEM = """'[{"amount": 1}, {"amount": 1}]'"""

SAVE_AGAIN = """\
with domain.domain_context():
    repository = domain.repository_for(Slot)
    for slot in repository.query.filter(waits__isnull=False).limit(None):
        slot.waits = set(slot.waits)
        repository.add(slot)
"""

ALTER_SET = CONVERT_SET.splitlines(keepends=True)[1]


class Color(enum.Enum):
    RED = "red"


class Size(enum.IntEnum):
    ONE = 1


class Money(ValueObject):
    amount: int


class Slot(Aggregate):
    opens: datetime.time | None = None
    length: datetime.timedelta | None = None
    tags: set[str] | None = None
    floors: set[int] | None = None
    rates: set[float] | None = None
    flags: set[bool] | None = None
    colors: set[Color] | None = None
    visits: set[datetime.datetime] | None = None
    days: set[datetime.date] | None = None
    starts: set[datetime.time] | None = None
    waits: set[datetime.timedelta] | None = None
    prices: set[decimal.Decimal] | None = None
    owners: set[uuid.UUID] | None = None
    keys: set[bytes] | None = None
    sizes: set[Size] | None = None
    fees: set[Money] | None = None


COLUMNS = (
    "opens",
    "length",
    "tags",
    "floors",
    "rates",
    "flags",
    "colors",
    "visits",
    "days",
    "starts",
    "waits",
    "prices",
    "owners",
    "keys",
    "sizes",
    "fees",
)


@pytest.fixture(params=[MYSQL_URI, MARIADB_URI], ids=["mysql", "mariadb"])
def created(request):
    """Give a domain whose ``slot`` table has the columns 0.19 creates."""
    with fresh_database(request.param) as uri:
        domain = Domain(
            name="MysqlSlots",
            config={
                "databases": {"default": {"provider": "mysql", "database_uri": uri}}
            },
        )
        domain.register(Money)
        domain.register(Slot)
        domain.init(traverse=False)
        with domain.domain_context():
            domain.setup_database()
            try:
                yield domain
            finally:
                domain.close()


@pytest.fixture
def created_types(created):
    return column_types(created)


@pytest.fixture
def domain(created, created_types):
    """Give the same domain, with the text columns of 0.18."""
    run(
        created, "".join(f"ALTER TABLE slot MODIFY `{c}` TEXT NULL;\n" for c in COLUMNS)
    )
    return created


def run(domain, statements):
    """Run each statement on its own, because PyMySQL takes one per call."""
    engine = provider_adapter(domain, "default")._engine
    with engine.begin() as connection:
        for statement in statements.split(";\n"):
            if statement.strip():
                connection.execute(text(statement))
    engine.clear_compiled_cache()


def store(domain, column, value):
    """Store ``value`` as the text of ``column`` in a new row, and return its id."""
    slot = Slot()
    domain.repository_for(Slot).add(slot)
    engine = provider_adapter(domain, "default")._engine
    with engine.begin() as connection:
        connection.execute(
            text(f"UPDATE slot SET `{column}` = :value WHERE id = :id"),
            {"value": value, "id": slot.id},
        )
    return slot.id


def load(domain, column, slot_id):
    return getattr(domain.repository_for(Slot).get(slot_id), column)


def save_again(domain, column):
    """Run the guide's script on ``column``."""
    exec(SAVE_AGAIN.replace("waits", column), {"domain": domain, "Slot": Slot})


def found(domain, column, value):
    """Return the ids that an ``exact`` filter finds, after ``in`` finds the same."""
    query = domain.repository_for(Slot).query
    exact = {slot.id for slot in query.filter(**{column: value})}
    assert {slot.id for slot in query.filter(**{f"{column}__in": [value]})} == exact
    return exact


def stored_text(domain, column, slot_id):
    engine = provider_adapter(domain, "default")._engine
    with engine.connect() as connection:
        return connection.scalar(
            text(f"SELECT CAST({column} AS CHAR) FROM slot WHERE id = :id"),
            {"id": slot_id},
        )


def column_types(domain):
    engine = provider_adapter(domain, "default")._engine
    with engine.connect() as connection:
        rows = connection.execute(
            text(
                "SELECT column_name, column_type FROM information_schema.columns "
                "WHERE table_schema = DATABASE() AND table_name = 'slot'"
            )
        )
        return {row[0]: row[1] for row in rows}


class TestTheGuide:
    @pytest.mark.parametrize(
        "statements",
        [
            CONVERT_TIME,
            REWRITE_TIMEDELTA,
            REWRITE_OLDER_TIMEDELTA,
            ALTER_TIMEDELTA,
            CONVERT_SET,
        ],
        ids=["time", "timedelta", "older-timedelta", "timedelta-type", "set"],
    )
    def test_it_gives_the_statements(self, statements):
        assert f"```sql\n{statements}```" in assemble(MIGRATION_GUIDE)

    @pytest.mark.parametrize(
        "code",
        [
            f"`{ONE_DIGIT_HOUR}`",
            f"```sql\n{LIST_AMBIGUOUS}    ```",
            f"`{NUMBER_ITEM}`",
            f"`{BOOL_ITEM}`",
            f"`{DATETIME_ITEM}`",
            f"`{ITEM_TWICE}`",
            f"`{BYTES_ITEM}`",
            f"```sql\n{REWRITE_OLDER_TIMEDELTA_ITEM}    ```",
            f"`{ENUM_ITEM}`",
            f"`{NUMBER_ENUM_VALUE}`",
            f"`{VALUE_OBJECT_ITEM}`",
            f"```python\n# fragment\n{SAVE_AGAIN}```",
        ],
        ids=[
            "one-digit-hour",
            "ambiguous",
            "number-item",
            "bool-item",
            "datetime-item",
            "item-twice",
            "bytes-item",
            "older-timedelta-item",
            "enum-item",
            "number-enum-value",
            "value-object-item",
            "save-again",
        ],
    )
    def test_it_gives_the_variants(self, code):
        assert code in assemble(MIGRATION_GUIDE)


class TestTime:
    def test_the_values_load(self, domain, created_types):
        nine = store(domain, "opens", "09:00:00.000500")
        empty = store(domain, "opens", None)

        run(domain, CONVERT_TIME)

        assert column_types(domain)["opens"] == created_types["opens"] == "time(6)"
        assert load(domain, "opens", nine) == datetime.time(9, 0, 0, 500)
        assert load(domain, "opens", empty) is None

    def test_a_value_fails_to_load_before_conversion(self, domain):
        nine = store(domain, "opens", "09:00:00.000500")

        with pytest.raises(AttributeError):
            load(domain, "opens", nine)

    def test_a_new_value_fails_to_load_before_conversion(self, domain):
        slot = Slot(opens=datetime.time(9))
        domain.repository_for(Slot).add(slot)

        with pytest.raises(AttributeError):
            load(domain, "opens", slot.id)


class TestTimedelta:
    @pytest.mark.parametrize("runs", [1, 2])
    def test_the_values_load(self, domain, created_types, runs):
        expected = {
            "02:00:00": ("1970-01-01 02:00:00.000000", datetime.timedelta(hours=2)),
            "-01:00:00": ("1969-12-31 23:00:00.000000", datetime.timedelta(hours=-1)),
            "-22:59:59.999993": (
                "1969-12-31 01:00:00.000007",
                datetime.timedelta(days=-1, hours=1, microseconds=7),
            ),
            "1000:00:00": (
                "1970-02-11 16:00:00.000000",
                datetime.timedelta(hours=1000),
            ),
            "-00:30:00": (
                "1969-12-31 23:30:00.000000",
                datetime.timedelta(minutes=-30),
            ),
            None: (None, None),
        }
        ids = {stored: store(domain, "length", stored) for stored in expected}

        run(domain, REWRITE_TIMEDELTA * runs + ALTER_TIMEDELTA)

        assert (
            column_types(domain)["length"] == created_types["length"] == "datetime(6)"
        )
        assert {
            stored: (
                stored_text(domain, "length", slot_id),
                load(domain, "length", slot_id),
            )
            for stored, slot_id in ids.items()
        } == expected

    @pytest.mark.parametrize("runs", [1, 2])
    def test_the_values_of_an_older_pymysql_load(self, domain, runs):
        expected = {
            "02:00:00": datetime.timedelta(hours=2),
            "-1:00:00": datetime.timedelta(hours=-1),
            "-1:30:00": datetime.timedelta(minutes=-30),
            "-11:30:00": datetime.timedelta(hours=-10, minutes=-30),
            "-23:00:00.000007": datetime.timedelta(days=-1, hours=1, microseconds=7),
            None: None,
        }
        ids = {stored: store(domain, "length", stored) for stored in expected}

        run(domain, REWRITE_OLDER_TIMEDELTA * runs + ALTER_TIMEDELTA)

        assert {
            stored: load(domain, "length", slot_id) for stored, slot_id in ids.items()
        } == expected

    def test_rows_of_both_pymysql_forms(self, domain):
        older_short = store(domain, "length", "-1:30:00")
        older_long = store(domain, "length", "-11:30:00")
        newer_short = store(domain, "length", "-00:30:00")
        newer_long = store(domain, "length", "-10:30:00")
        whole_hours = store(domain, "length", "-10:00:00")
        older = REWRITE_OLDER_TIMEDELTA.removesuffix(";\n")

        run(domain, f"{older} {ONE_DIGIT_HOUR};\n")
        engine = provider_adapter(domain, "default")._engine
        with engine.connect() as connection:
            # In SQLAlchemy 2.0, ``text()`` reads ``:00`` as a bind parameter.
            rows = connection.exec_driver_sql(LIST_AMBIGUOUS.replace("%", "%%"))
            assert {row.id for row in rows} == {older_long, newer_long}
        run(domain, f"{older} AND id = '{older_long}';\n")
        run(domain, REWRITE_TIMEDELTA + ALTER_TIMEDELTA)

        assert load(domain, "length", older_short) == datetime.timedelta(minutes=-30)
        assert load(domain, "length", newer_short) == datetime.timedelta(minutes=-30)
        for slot_id in (older_long, newer_long):
            assert load(domain, "length", slot_id) == datetime.timedelta(hours=-10.5)
        assert load(domain, "length", whole_hours) == datetime.timedelta(hours=-10)

    def test_the_type_change_alone_reads_a_duration_as_a_date(self, domain):
        slot_id = store(domain, "length", "12:10:05")

        run(domain, ALTER_TIMEDELTA)

        assert stored_text(domain, "length", slot_id).startswith("2012-10-05")

    @pytest.mark.parametrize("stored", ["80000000:00:00", "-17259889:00:00"])
    def test_a_duration_outside_the_years_fails(self, domain, stored):
        store(domain, "length", stored)

        with pytest.raises(DBAPIError):
            run(domain, REWRITE_TIMEDELTA + ALTER_TIMEDELTA)

    def test_a_stored_value_fails_to_load_before_conversion(self, domain):
        two_hours = store(domain, "length", "02:00:00")

        with pytest.raises(TypeError):
            load(domain, "length", two_hours)

    def test_a_new_value_fails_to_load_before_conversion(self, domain):
        slot = Slot(length=datetime.timedelta(hours=2))
        domain.repository_for(Slot).add(slot)

        with pytest.raises(TypeError):
            load(domain, "length", slot.id)


class TestSet:
    def test_the_sets_of_str_load(self, domain, created_types):
        expected = {
            item: {item}
            for item in ("urgent", 'o\'x "5"', "5", "[draft]", '["a"]', "null")
        }
        ids = {stored: store(domain, "tags", stored) for stored in expected}
        empty = store(domain, "tags", None)

        run(domain, CONVERT_SET)

        assert column_types(domain)["tags"] == created_types["tags"]
        assert {
            stored: load(domain, "tags", slot_id) for stored, slot_id in ids.items()
        } == expected
        assert load(domain, "tags", empty) is None
        for stored, slot_id in ids.items():
            assert found(domain, "tags", expected[stored]) == {slot_id}

    def test_a_set_of_text_outside_ascii_loads(self, domain):
        slot_id = store(domain, "tags", "café 😀")

        run(domain, CONVERT_SET.replace("JSON_ARRAY(tags)", ITEM_TWICE))
        save_again(domain, "tags")

        assert load(domain, "tags", slot_id) == {"café 😀"}
        assert found(domain, "tags", {"café 😀"}) == {slot_id}

    def test_the_update_wraps_a_set_that_0_19_saved(self, domain):
        slot = Slot(tags={"a", "b"})
        domain.repository_for(Slot).add(slot)
        assert load(domain, "tags", slot.id) == {"a", "b"}

        run(domain, CONVERT_SET)

        assert load(domain, "tags", slot.id) == {'["a", "b"]'}

    def test_mysql_refuses_to_change_an_indexed_set_column(self, domain, request):
        if "mariadb" in request.node.callspec.id:
            pytest.skip("MariaDB keeps the index on its LONGTEXT column")
        slot_id = store(domain, "tags", "urgent")
        run(domain, "CREATE INDEX ix_tags ON slot (tags(20));\n")

        with pytest.raises(DBAPIError, match="3152"):
            run(domain, CONVERT_SET)

        # The refused ``ALTER TABLE`` commits the ``UPDATE`` before it.
        assert stored_text(domain, "tags", slot_id) == '["urgent"]'

    @pytest.mark.parametrize(
        ("stored", "item"), [("1.5", 1.5), ("1", 1.0), ("1e20", 1e20)]
    )
    def test_a_set_of_floats_loads(self, domain, stored, item):
        slot_id = store(domain, "rates", stored)

        run(domain, CONVERT_SET.replace("tags", "rates"))
        assert load(domain, "rates", slot_id) == {item}
        assert found(domain, "rates", {item}) == set()
        save_again(domain, "rates")

        assert load(domain, "rates", slot_id) == {item}
        assert found(domain, "rates", {item}) == {slot_id}

    @pytest.mark.parametrize(
        ("column", "expression", "stored", "item"),
        [
            ("floors", NUMBER_ITEM, "5", 5),
            ("flags", BOOL_ITEM, "1", True),
            ("flags", BOOL_ITEM, "0", False),
        ],
    )
    def test_a_set_of_int_or_bool_loads(self, domain, column, expression, stored, item):
        slot_id = store(domain, column, stored)
        statements = CONVERT_SET.replace("JSON_ARRAY(tags)", expression)

        run(domain, statements.replace("tags", column))

        loaded = load(domain, column, slot_id)
        assert loaded == {item}
        assert [type(value) for value in loaded] == [type(item)]
        assert found(domain, column, {item}) == {slot_id}

    @pytest.mark.parametrize("stored", ["Color.RED", "red"])
    def test_a_set_of_enum_members_loads(self, domain, stored):
        slot_id = store(domain, "colors", stored)

        run(domain, f"{ENUM_ITEM};\n" + ALTER_SET.replace("tags", "colors"))

        assert load(domain, "colors", slot_id) == {Color.RED}
        assert found(domain, "colors", {Color.RED}) == {slot_id}

    @pytest.mark.parametrize("stored", ["Size.ONE", "1"])
    def test_a_set_of_number_enum_members_loads(self, domain, stored):
        slot_id = store(domain, "sizes", stored)

        run(
            domain,
            f"UPDATE slot SET sizes = {NUMBER_ENUM_VALUE} "
            "WHERE sizes IN ('Size.ONE', '1');\n" + ALTER_SET.replace("tags", "sizes"),
        )

        assert load(domain, "sizes", slot_id) == {Size.ONE}
        assert found(domain, "sizes", {Size.ONE}) == {slot_id}

    def test_a_set_of_value_objects_loads(self, domain):
        slot_id = store(domain, "fees", "Money object ({'amount': 1})")

        run(
            domain,
            f"UPDATE slot SET fees = {VALUE_OBJECT_ITEM} "
            "WHERE fees = 'Money object ({''amount'': 1})';\n"
            + ALTER_SET.replace("tags", "fees"),
        )
        save_again(domain, "fees")

        assert load(domain, "fees", slot_id) == {Money(amount=1)}
        assert found(domain, "fees", {Money(amount=1)}) == {slot_id}

    @pytest.mark.parametrize(
        ("column", "stored", "item"),
        [
            ("days", "2026-01-01", datetime.date(2026, 1, 1)),
            ("starts", "09:00:00.000500", datetime.time(9, 0, 0, 500)),
            ("prices", "10.50", decimal.Decimal("10.50")),
            ("owners", str(uuid.UUID(int=7)), uuid.UUID(int=7)),
        ],
    )
    def test_an_item_stored_as_text_loads(self, domain, column, stored, item):
        slot_id = store(domain, column, stored)

        run(domain, CONVERT_SET.replace("tags", column))

        assert load(domain, column, slot_id) == {item}
        assert found(domain, column, {item}) == {slot_id}

    @pytest.mark.parametrize(
        ("stored", "item"),
        [
            (
                "2026-01-01 09:00:00",
                datetime.datetime(2026, 1, 1, 9, tzinfo=datetime.UTC),
            ),
            (
                "2026-01-01 09:00:00.000500",
                datetime.datetime(2026, 1, 1, 9, 0, 0, 500, tzinfo=datetime.UTC),
            ),
        ],
    )
    def test_a_set_of_datetimes_loads(self, domain, stored, item):
        slot_id = store(domain, "visits", stored)
        statements = CONVERT_SET.replace("JSON_ARRAY(tags)", DATETIME_ITEM)

        run(domain, statements.replace("tags", "visits"))

        assert load(domain, "visits", slot_id) == {item}
        assert found(domain, "visits", {item}) == {slot_id}

    @pytest.mark.parametrize(
        ("stored", "item"),
        [
            ("-00:30:00", datetime.timedelta(minutes=-30)),
            ("1000:00:00", datetime.timedelta(hours=1000)),
            (
                "10000000:00:00.000001",
                datetime.timedelta(hours=10000000, microseconds=1),
            ),
        ],
    )
    def test_a_set_of_timedeltas_loads(self, domain, stored, item):
        slot_id = store(domain, "waits", stored)

        run(domain, CONVERT_SET.replace("tags", "waits"))
        assert load(domain, "waits", slot_id) == {item}
        assert found(domain, "waits", {item}) == set()
        save_again(domain, "waits")

        assert load(domain, "waits", slot_id) == {item}
        assert found(domain, "waits", {item}) == {slot_id}

    @pytest.mark.parametrize("item", [b"abcd", b"a" * 100], ids=["short", "long"])
    def test_a_set_of_bytes_loads(self, domain, item):
        slot_id = store(domain, "keys", item.decode())
        statements = CONVERT_SET.replace("JSON_ARRAY(tags)", BYTES_ITEM)

        run(domain, statements.replace("tags", "`keys`"))

        assert load(domain, "keys", slot_id) == {item}
        assert found(domain, "keys", {item}) == {slot_id}

    def test_the_timedelta_items_of_an_older_pymysql_load(self, domain):
        expected = {
            "-1:30:00": {datetime.timedelta(minutes=-30)},
            "-11:30:00": {datetime.timedelta(hours=-10.5)},
            "-23:00:00.000007": {
                datetime.timedelta(days=-1, hours=1, microseconds=7),
            },
            "74:00:00": {datetime.timedelta(hours=74)},
            "00:00:05.500000": {datetime.timedelta(seconds=5.5)},
            "10000000:00:00.000001": {
                datetime.timedelta(hours=10000000, microseconds=1),
            },
            "-10000000:00:00.000001": {
                datetime.timedelta(hours=-10000000, microseconds=1),
            },
        }
        ids = {stored: store(domain, "waits", stored) for stored in expected}
        empty = store(domain, "waits", None)

        run(domain, REWRITE_OLDER_TIMEDELTA_ITEM + ALTER_SET.replace("tags", "waits"))
        save_again(domain, "waits")

        assert {
            stored: load(domain, "waits", slot_id) for stored, slot_id in ids.items()
        } == expected
        for stored, slot_id in ids.items():
            assert found(domain, "waits", expected[stored]) == {slot_id}
        assert load(domain, "waits", empty) is None

    def test_a_one_item_set_fails_to_load_before_conversion(self, domain):
        slot_id = store(domain, "tags", "urgent")

        with pytest.raises(ValueError, match="Expecting value"):
            load(domain, "tags", slot_id)

    @pytest.mark.parametrize(
        ("stored", "loaded"), [('["a"]', {"a"}), ("[]", set()), ("null", None)]
    )
    def test_an_item_of_json_text_loads_as_a_wrong_value_before_conversion(
        self, domain, stored, loaded
    ):
        slot_id = store(domain, "tags", stored)

        assert load(domain, "tags", slot_id) == loaded


class TestGeneratedMigration:
    """The guide says which columns a generated migration alters."""

    def test_it_alters_every_column(self, domain):
        provider = provider_adapter(domain, "default")
        metadata = provider.metadata
        with provider._engine.connect() as connection:
            context = MigrationContext.configure(
                connection, opts=configure_options(metadata, "mysql", connection)
            )
            differences = _compare(context, metadata)

        assert sorted(differences) == sorted(
            f"modify_type slot.{column}" for column in COLUMNS
        )
