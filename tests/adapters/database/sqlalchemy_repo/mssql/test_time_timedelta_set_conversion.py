"""Run the SQL Server statements of the 0.19 guide."""

import datetime
import pathlib

import pytest
from sqlalchemy import Column, MetaData, String, Table, select, text
from sqlalchemy.exc import ProgrammingError

from hooks.migration_guide import assemble
from protean import Aggregate
from protean.domain import Domain
from tests.shared import MSSQL_URI, provider_adapter
from tests.support.migrations import fresh_database

pytest.importorskip("alembic")
from alembic.runtime.migration import MigrationContext

from protean.adapters.database.schema_migrator.autogenerate import (
    _compare,
    configure_options,
)

pytestmark = [pytest.mark.mssql, pytest.mark.no_test_domain]

MIGRATION_GUIDE = (
    pathlib.Path(__file__).parents[5] / "docs" / "guides" / "migration" / "v0-19.md"
)

CONVERT = """\
ALTER TABLE slot ALTER COLUMN opens TIME NULL;
ALTER TABLE slot ALTER COLUMN length DATETIME2 NULL;
ALTER TABLE slot ALTER COLUMN tags NVARCHAR(max) NULL;
"""

# The columns 0.18 declared for these fields.
OLD_SLOT = Table(
    "slot",
    MetaData(),
    Column("id", String(36)),
    Column("opens", String),
    Column("length", String),
    Column("tags", String),
)


class Slot(Aggregate):
    opens: datetime.time | None = None
    length: datetime.timedelta | None = None
    tags: set[str] | None = None


@pytest.fixture
def domain():
    """Give a domain whose ``slot`` table has the text columns of 0.18."""
    with fresh_database(MSSQL_URI) as uri:
        domain = Domain(
            name="MssqlSlots",
            config={
                "databases": {"default": {"provider": "mssql", "database_uri": uri}}
            },
        )
        domain.register(Slot)
        domain.init(traverse=False)
        with domain.domain_context():
            domain.setup_database()
            engine = provider_adapter(domain, "default")._engine
            with engine.begin() as connection:
                for column in ("opens", "length", "tags"):
                    connection.execute(text(f"ALTER TABLE slot DROP COLUMN {column}"))
                    connection.execute(
                        text(f"ALTER TABLE slot ADD {column} VARCHAR(max) NULL")
                    )
            try:
                yield domain
            finally:
                domain.close()


def save_as_text(domain, column, value):
    """Bind ``value`` to a ``String`` column, and return the text it stored."""
    slot = Slot()
    domain.repository_for(Slot).add(slot)
    engine = provider_adapter(domain, "default")._engine
    this_row = OLD_SLOT.c.id == slot.id
    with engine.begin() as connection:
        connection.execute(OLD_SLOT.update().where(this_row).values({column: value}))
        stored = connection.scalar(select(OLD_SLOT.c[column]).where(this_row))
    return slot.id, stored


def convert(domain):
    engine = provider_adapter(domain, "default")._engine
    with engine.begin() as connection:
        connection.execute(text(CONVERT))
    engine.clear_compiled_cache()


def test_the_guide_gives_the_statements():
    assert f"```sql\n{CONVERT}```" in assemble(MIGRATION_GUIDE)


class TestBeforeConversion:
    @pytest.mark.parametrize(
        "value",
        [
            datetime.time(9, 0, 0, 500),
            datetime.time(
                9, tzinfo=datetime.timezone(datetime.timedelta(hours=5, minutes=30))
            ),
        ],
        ids=["microseconds", "offset"],
    )
    def test_a_time_is_stored_to_the_second_with_no_offset(self, domain, value):
        assert save_as_text(domain, "opens", value)[1] == "09:00:00"

    @pytest.mark.parametrize(
        ("column", "value"),
        [
            ("length", datetime.timedelta(hours=2)),
            ("tags", {"urgent"}),
            ("tags", {"urgent", "late"}),
            ("tags", set()),
        ],
        ids=["timedelta", "one-item-set", "set", "empty-set"],
    )
    def test_a_timedelta_or_a_set_fails_to_save(self, domain, column, value):
        with pytest.raises(ProgrammingError, match="Invalid parameter type"):
            save_as_text(domain, column, value)

    def test_a_new_timedelta_fails_to_load(self, domain):
        repo = domain.repository_for(Slot)
        slot = Slot(length=datetime.timedelta(hours=2))
        repo.add(slot)

        with pytest.raises(TypeError):
            repo.get(slot.id)


class TestAfterConversion:
    def test_the_columns_get_the_new_types(self, domain):
        convert(domain)

        engine = provider_adapter(domain, "default")._engine
        with engine.connect() as connection:
            rows = connection.execute(
                text(
                    "SELECT column_name, data_type, character_maximum_length "
                    "FROM information_schema.columns WHERE table_name = 'slot' "
                    "AND column_name IN ('opens', 'length', 'tags')"
                )
            )
            types = {name: (data_type, length) for name, data_type, length in rows}
        # SQL Server reports the length of a ``max`` column as -1.
        assert types == {
            "opens": ("time", None),
            "length": ("datetime2", None),
            "tags": ("nvarchar", -1),
        }

    def test_a_stored_time_loads(self, domain):
        slot_id, _ = save_as_text(domain, "opens", datetime.time(9, 0, 0, 500))

        convert(domain)

        slot = domain.repository_for(Slot).get(slot_id)
        assert (slot.opens, slot.length, slot.tags) == (datetime.time(9), None, None)

    def test_new_values_load(self, domain):
        convert(domain)
        repo = domain.repository_for(Slot)
        slot = Slot(
            opens=datetime.time(9, 0, 0, 500),
            length=datetime.timedelta(hours=-1, microseconds=7),
            tags={"urgent", "late"},
        )
        repo.add(slot)

        loaded = repo.get(slot.id)

        assert loaded.opens == slot.opens
        assert loaded.length == slot.length
        assert loaded.tags == slot.tags


class TestGeneratedMigration:
    """The guide says which columns a generated migration alters."""

    def test_it_leaves_out_the_set_column(self, domain):
        provider = provider_adapter(domain, "default")
        metadata = provider.metadata
        with provider._engine.connect() as connection:
            context = MigrationContext.configure(
                connection, opts=configure_options(metadata, "mssql", connection)
            )
            differences = _compare(context, metadata)

        assert sorted(differences) == sorted(
            f"modify_type slot.{column}" for column in ["opens", "length"]
        )
