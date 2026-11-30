"""``render_ddl`` prints the statements that create the SQL event store's tables."""

from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import (
    Column,
    Engine,
    Integer,
    MetaData,
    Sequence,
    Table,
    create_engine,
    inspect,
    text,
)

from protean.adapters.event_store.sql.schema import _sequences, render_ddl
from protean.adapters.event_store.sql.store import SqlEventStore
from tests.shared import POSTGRES_URI

from .conftest import PG_SCHEMA

DDL_SCHEMA = f"{PG_SCHEMA}_ddl"
STORE_SCHEMA = f"{PG_SCHEMA}_store"


def _describe(engine: Engine, schema: str | None) -> dict[str, Any]:
    """Return what the inspector reports of ``schema``'s tables and sequences."""
    inspector = inspect(engine)
    tables = {}
    for name in sorted(inspector.get_table_names(schema=schema)):
        tables[name] = {
            "columns": [
                (column["name"], str(column["type"]), column["nullable"])
                for column in inspector.get_columns(name, schema=schema)
            ],
            "primary_key": inspector.get_pk_constraint(name, schema=schema)[
                "constrained_columns"
            ],
            "unique": sorted(
                (constraint["name"], tuple(constraint["column_names"]))
                for constraint in inspector.get_unique_constraints(name, schema=schema)
            ),
            "indexes": sorted(
                (index["name"], tuple(index["column_names"]))
                for index in inspector.get_indexes(name, schema=schema)
            ),
        }
    sequences = (
        sorted(inspector.get_sequence_names(schema=schema))
        if engine.dialect.name == "postgresql"
        else []
    )
    return {"tables": tables, "sequences": sequences}


def _run(engine: Engine, statements: list[str]) -> None:
    with engine.begin() as conn:
        for statement in statements:
            conn.exec_driver_sql(statement)


class TestRenderedText:
    def test_postgresql_statements_name_the_schema_tables_and_indexes(self):
        ddl = "\n".join(render_ddl("postgresql", "events"))

        assert "CREATE TABLE events.messages (" in ddl
        assert "CREATE TABLE events.snapshots (" in ddl
        assert "CONSTRAINT uq_messages_stream_position UNIQUE" in ddl
        assert "CONSTRAINT uq_messages_id UNIQUE" in ddl
        assert (
            "CREATE INDEX ix_messages_category_global_position "
            "ON events.messages (category, global_position);"
        ) in ddl

    def test_statements_come_in_creation_order_and_end_with_a_semicolon(self):
        statements = render_ddl("postgresql", None)

        assert [statement.split("(")[0].strip() for statement in statements] == [
            "CREATE TABLE messages",
            "CREATE TABLE snapshots",
            "CREATE INDEX ix_messages_category_global_position ON messages",
        ]
        assert all(statement.endswith(";") for statement in statements)

    def test_no_line_ends_with_a_space(self):
        lines = "\n".join(render_ddl("postgresql", "events")).splitlines()

        assert lines
        assert [line for line in lines if line != line.rstrip()] == []

    def test_sqlite_statements_name_no_schema(self):
        ddl = "\n".join(render_ddl("sqlite", None))

        assert "CREATE TABLE messages (" in ddl
        assert "AUTOINCREMENT" in ddl
        assert "events." not in ddl


class TestSequences:
    def test_lists_a_sequence_a_column_takes_its_default_from(self):
        sequence = Sequence("counter_seq")
        table = Table(
            "counter",
            MetaData(),
            Column("value", Integer, sequence, primary_key=True),
        )

        assert _sequences((table,)) == [sequence]

    def test_leaves_out_the_identity_column(self):
        tables = render_ddl("postgresql", None)

        assert [s for s in tables if s.startswith("CREATE SEQUENCE")] == []


@pytest.mark.sqlite
def test_sqlite_ddl_creates_what_create_schema_creates(test_domain, tmp_path: Path):
    ddl_engine = create_engine(f"sqlite:///{tmp_path / 'ddl.db'}")
    store = SqlEventStore(
        "default",
        test_domain,
        {"provider": "sql", "database_uri": f"sqlite:///{tmp_path / 'store.db'}"},
    )
    try:
        _run(ddl_engine, render_ddl("sqlite", None))
        store.create_schema()

        from_ddl = _describe(ddl_engine, None)
        assert set(from_ddl["tables"]) == {"messages", "snapshots"}
        assert from_ddl == _describe(store.get_connection(), None)
    finally:
        ddl_engine.dispose()
        store.close()


@pytest.mark.postgresql
def test_postgresql_ddl_creates_what_create_schema_creates(test_domain):
    engine = create_engine(POSTGRES_URI)
    store = SqlEventStore(
        "default",
        test_domain,
        {"provider": "sql", "database_uri": POSTGRES_URI, "schema": STORE_SCHEMA},
    )
    try:
        with engine.begin() as conn:
            for schema in (DDL_SCHEMA, STORE_SCHEMA):
                conn.execute(text(f'CREATE SCHEMA IF NOT EXISTS "{schema}"'))
        _run(engine, render_ddl("postgresql", DDL_SCHEMA))
        store.create_schema()

        from_ddl = _describe(engine, DDL_SCHEMA)
        assert set(from_ddl["tables"]) == {"messages", "snapshots"}
        assert from_ddl["sequences"] == ["messages_global_position_seq"]
        assert from_ddl == _describe(engine, STORE_SCHEMA)
    finally:
        store.close()
        with engine.begin() as conn:
            for schema in (DDL_SCHEMA, STORE_SCHEMA):
                conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        engine.dispose()
