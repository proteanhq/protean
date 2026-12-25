"""Run the SQLite steps of the 0.19 guide on a table with the columns of 0.18."""

import datetime
import re

import pytest
import sqlalchemy

from tests.support.migrations import execute, make_project

pytest.importorskip("alembic")

pytestmark = [pytest.mark.sqlite, pytest.mark.no_test_domain]

DATABASE_URL = "sqlite:///app.db"

MODEL = """
import datetime

class Slot(Aggregate):
    opens: datetime.time | None = None
    length: datetime.timedelta | None = None
    tags: set[str] | None = None
"""

VALUES = {
    "opens": datetime.time(9, 30),
    "length": datetime.timedelta(hours=2),
    "tags": {"urgent", "late"},
}

OLD_COLUMNS = {"opens": "VARCHAR", "length": "VARCHAR", "tags": "VARCHAR"}


@pytest.fixture
def project(tmp_path, monkeypatch):
    """Give a project whose ``slot`` table has the text columns of 0.18."""
    project = make_project(
        tmp_path,
        monkeypatch,
        {"default": {"provider": "sqlite", "database_uri": DATABASE_URL}},
    )
    project.write(MODEL)
    execute(
        DATABASE_URL,
        "CREATE TABLE slot (opens VARCHAR, length VARCHAR, tags VARCHAR, "
        "id VARCHAR(36) NOT NULL, _version INTEGER, PRIMARY KEY (id), UNIQUE (id))",
    )
    return project


def save(project, **values):
    with project.domain() as domain:
        slot_cls = domain.registry.aggregates["domain.Slot"].cls
        slot = slot_cls(**values)
        domain.repository_for(slot_cls).add(slot)
        return slot.id


def load(project, slot_id):
    with project.domain() as domain:
        slot_cls = domain.registry.aggregates["domain.Slot"].cls
        slot = domain.repository_for(slot_cls).get(slot_id)
        return {name: getattr(slot, name) for name in VALUES}


def column_types():
    engine = sqlalchemy.create_engine(DATABASE_URL)
    try:
        return {
            column["name"]: str(column["type"])
            for column in sqlalchemy.inspect(engine).get_columns("slot")
            if column["name"] in VALUES
        }
    finally:
        engine.dispose()


def generate(project):
    """Generate a migration and return its file."""
    project.run_ok("init")
    project.run_ok("migrate", "-m", "slot columns")
    return project.versions()[-1]


def test_the_old_columns_hold_the_new_values(project):
    slot_id = save(project, **VALUES)

    assert column_types() == OLD_COLUMNS
    assert load(project, slot_id) == VALUES
    with project.domain() as domain:
        slot_cls = domain.registry.aggregates["domain.Slot"].cls
        query = domain.repository_for(slot_cls).query
        for name, value in VALUES.items():
            assert [slot.id for slot in query.filter(**{name: value})] == [slot_id]


def test_a_migration_before_the_first_save_changes_the_types(project):
    empty = save(project)
    generate(project)

    project.run_ok("upgrade")

    assert column_types() == {"opens": "TIME", "length": "DATETIME", "tags": "JSON"}
    assert load(project, empty) == dict.fromkeys(VALUES)
    assert load(project, save(project, **VALUES)) == VALUES


def test_a_migration_after_a_save_loses_the_time_and_the_timedelta(project):
    slot_id = save(project, **VALUES)
    generate(project)

    project.run_ok("upgrade")

    engine = sqlalchemy.create_engine(DATABASE_URL)
    try:
        with engine.connect() as connection:
            row = connection.exec_driver_sql("SELECT opens, length FROM slot").one()
    finally:
        engine.dispose()
    assert tuple(row) == (9, 1970)
    with pytest.raises(TypeError):
        load(project, slot_id)


def test_a_migration_without_the_two_calls_keeps_the_values(project):
    slot_id = save(project, **VALUES)
    migration = generate(project)
    source, removed = re.subn(
        r" +batch_op\.alter_column\('(?:opens|length)',.*?existing_nullable=True\)\n",
        "",
        migration.read_text(encoding="utf-8"),
        flags=re.DOTALL,
    )
    # Two calls in ``upgrade()`` and two in ``downgrade()``.
    assert removed == 4
    migration.write_text(source, encoding="utf-8")

    project.run_ok("upgrade")

    assert column_types() == {**OLD_COLUMNS, "tags": "JSON"}
    assert load(project, slot_id) == VALUES
