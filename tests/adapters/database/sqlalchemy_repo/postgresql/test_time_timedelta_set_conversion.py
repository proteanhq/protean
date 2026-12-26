"""Run the PostgreSQL ``time`` and ``timedelta`` statements of the 0.19 guide."""

import datetime
import pathlib

import pytest
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError

from protean import Aggregate
from protean.domain import Domain
from protean.exceptions import ValidationError
from tests.shared import POSTGRES_URI, provider_adapter
from tests.support.migrations import fresh_database

pytest.importorskip("alembic")
from alembic.runtime.migration import MigrationContext

from protean.adapters.database.schema_migrator.autogenerate import (
    _compare,
    configure_options,
)

pytestmark = [pytest.mark.postgresql, pytest.mark.no_test_domain]

MIGRATION_GUIDE = (
    pathlib.Path(__file__).parents[5] / "docs" / "reference" / "migration" / "v0-19.md"
)

CONVERT = """\
ALTER TABLE slot ALTER COLUMN opens TYPE time USING opens::time;
ALTER TABLE slot ALTER COLUMN length TYPE interval USING length::interval;
"""


class Slot(Aggregate):
    opens: datetime.time | None = None
    length: datetime.timedelta | None = None


@pytest.fixture
def domain():
    """Give a domain whose ``slot`` table has the text columns of 0.18."""
    with fresh_database(POSTGRES_URI) as uri:
        domain = Domain(
            name="PostgresSlots",
            config={
                "databases": {
                    "default": {"provider": "postgresql", "database_uri": uri}
                }
            },
        )
        domain.register(Slot)
        domain.init(traverse=False)
        with domain.domain_context():
            domain.setup_database()
            engine = provider_adapter(domain, "default")._engine
            with engine.begin() as connection:
                for column in ("opens", "length"):
                    connection.execute(
                        text(
                            f"ALTER TABLE slot ALTER COLUMN {column} TYPE varchar "
                            "USING NULL"
                        )
                    )
            try:
                yield domain
            finally:
                domain.close()


def store(domain, column, value):
    """Store ``value`` as the text of ``column`` in a new row, and return its id."""
    slot = Slot()
    domain.repository_for(Slot).add(slot)
    engine = provider_adapter(domain, "default")._engine
    with engine.begin() as connection:
        connection.execute(
            text(f"UPDATE slot SET {column} = :value WHERE id = :id"),
            {"value": value, "id": slot.id},
        )
    return slot.id


def convert(domain):
    engine = provider_adapter(domain, "default")._engine
    with engine.begin() as connection:
        connection.execute(text(CONVERT))
    engine.clear_compiled_cache()


def column_types(domain):
    engine = provider_adapter(domain, "default")._engine
    with engine.connect() as connection:
        rows = connection.execute(
            text(
                "SELECT column_name, data_type FROM information_schema.columns "
                "WHERE table_name = 'slot' AND column_name IN ('opens', 'length')"
            )
        )
        return {row[0]: row[1] for row in rows}


class TestTheGuide:
    def test_it_gives_the_statements(self):
        assert f"```sql\n{CONVERT}```" in MIGRATION_GUIDE.read_text(encoding="utf-8")

    @pytest.mark.parametrize("expression", ["opens::time", "length::interval"])
    def test_it_gives_the_same_cast_for_a_generated_migration(self, expression):
        assert f"USING {expression};" in CONVERT
        assert f'`postgresql_using="{expression}"`' in MIGRATION_GUIDE.read_text(
            encoding="utf-8"
        )


class TestAfterConversion:
    def test_the_columns_get_the_new_types(self, domain):
        convert(domain)

        assert column_types(domain) == {
            "opens": "time without time zone",
            "length": "interval",
        }

    @pytest.mark.parametrize(
        ("column", "stored", "loaded"),
        [
            ("opens", "09:00:00.0005", datetime.time(9, 0, 0, 500)),
            ("opens", "09:00:00+05", datetime.time(9)),
            ("opens", None, None),
            (
                "length",
                "3 days 04:00:00.000007",
                datetime.timedelta(days=3, hours=4, microseconds=7),
            ),
            ("length", "-1 days +23:00:00", datetime.timedelta(hours=-1)),
            ("length", None, None),
        ],
    )
    def test_a_stored_value_loads(self, domain, column, stored, loaded):
        slot_id = store(domain, column, stored)

        convert(domain)

        assert getattr(domain.repository_for(Slot).get(slot_id), column) == loaded

    def test_a_filter_compares_durations(self, domain):
        three_days = store(domain, "length", "3 days 04:00:00.000007")
        store(domain, "length", "-1 days +23:00:00")

        convert(domain)

        found = (
            domain.repository_for(Slot)
            .query.filter(length__gt=datetime.timedelta(hours=2))
            .all()
            .items
        )
        assert [slot.id for slot in found] == [three_days]


class TestBeforeConversion:
    @pytest.mark.parametrize(
        ("column", "stored"),
        [("opens", "09:00:00+05"), ("length", "-1 days +23:00:00")],
    )
    def test_the_value_fails_to_load(self, domain, column, stored):
        slot_id = store(domain, column, stored)

        with pytest.raises(ValidationError) as error:
            domain.repository_for(Slot).get(slot_id)

        assert list(error.value.messages) == [column]

    @pytest.mark.parametrize(
        "criteria",
        [
            {"opens__gt": datetime.time(8)},
            {"length__gt": datetime.timedelta(hours=2)},
        ],
        ids=["time", "timedelta"],
    )
    def test_a_filter_fails(self, domain, criteria):
        query = domain.repository_for(Slot).query.filter(**criteria)

        with pytest.raises(ProgrammingError, match="operator does not exist"):
            query.all()


class TestGeneratedMigration:
    """The guide says which columns a generated migration alters."""

    def test_it_alters_both_columns(self, domain):
        provider = provider_adapter(domain, "default")
        metadata = provider.metadata
        with provider._engine.connect() as connection:
            context = MigrationContext.configure(
                connection, opts=configure_options(metadata, "postgresql", connection)
            )
            differences = _compare(context, metadata)

        assert sorted(differences) == sorted(
            f"modify_type slot.{column}" for column in ["opens", "length"]
        )
