"""``render_ddl`` prints the statements that create the SQL event store's tables."""

from pathlib import Path

import pytest
from sqlalchemy import (
    Column,
    Engine,
    Integer,
    MetaData,
    Sequence,
    Table,
    create_engine,
    text,
)

from protean.adapters.event_store.sql.schema import (
    _render_tables,
    _sequences,
    render_ddl,
)
from protean.adapters.event_store.sql.store import SqlEventStore
from tests.shared import POSTGRES_URI

from .conftest import PG_SCHEMA, describe_schema

DDL_SCHEMA = f"{PG_SCHEMA}_ddl"
STORE_SCHEMA = f"{PG_SCHEMA}_store"

# The ``messages`` columns ADR-0048 decides, with the type PostgreSQL reports.
MESSAGES_POSTGRESQL_COLUMNS = [
    ("global_position", "BIGINT()"),
    ("id", "TEXT()"),
    ("stream_name", "TEXT()"),
    ("category", "TEXT()"),
    ("position", "BIGINT()"),
    ("type", "TEXT()"),
    ("data", "JSONB(astext_type=Text())"),
    ("metadata", "JSONB(astext_type=Text())"),
    ("time", "TIMESTAMP(timezone=True)"),
]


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


def _counter_table(sequence: Sequence) -> Table:
    return Table(
        "counter",
        MetaData(),
        Column("value", Integer, sequence, primary_key=True),
    )


class TestSequences:
    def test_lists_a_sequence_a_column_takes_its_default_from(self):
        sequence = Sequence("counter_seq")

        assert _sequences((_counter_table(sequence),)) == [sequence]

    def test_postgresql_creates_the_sequence_before_the_table(self):
        statements = _render_tables(
            (_counter_table(Sequence("counter_seq")),), "postgresql"
        )

        assert statements[0] == "CREATE SEQUENCE counter_seq;"
        assert statements[1].startswith("CREATE TABLE counter (")

    def test_sqlite_creates_no_sequence(self):
        statements = _render_tables(
            (_counter_table(Sequence("counter_seq")),), "sqlite"
        )

        assert [s.split("(")[0].strip() for s in statements] == ["CREATE TABLE counter"]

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

        from_ddl = describe_schema(ddl_engine, None)
        assert set(from_ddl["tables"]) == {"messages", "snapshots"}
        assert from_ddl["tables"]["messages"]["autoincrement"] is True
        assert from_ddl == describe_schema(store.get_connection(), None)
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

        from_ddl = describe_schema(engine, DDL_SCHEMA)
        assert set(from_ddl["tables"]) == {"messages", "snapshots"}
        assert from_ddl["sequences"] == ["messages_global_position_seq"]
        messages = from_ddl["tables"]["messages"]
        assert [(column[0], column[1]) for column in messages["columns"]] == (
            MESSAGES_POSTGRESQL_COLUMNS
        )
        assert messages["columns"][0][4]["start"] == 1
        assert messages["indexes"] == [
            (
                "ix_messages_category_global_position",
                ("category", "global_position"),
                False,
            ),
            ("uq_messages_id", ("id",), True),
            ("uq_messages_stream_position", ("stream_name", "position"), True),
        ]
        assert from_ddl == describe_schema(engine, STORE_SCHEMA)
    finally:
        store.close()
        with engine.begin() as conn:
            for schema in (DDL_SCHEMA, STORE_SCHEMA):
                conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        engine.dispose()
