"""The two tables of the SQL event store: ``messages`` and ``snapshots``."""

from __future__ import annotations

from sqlalchemy import (
    JSON,
    BigInteger,
    Column,
    DateTime,
    Identity,
    Index,
    Integer,
    MetaData,
    Sequence,
    Table,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.engine import Dialect
from sqlalchemy.schema import CreateIndex, CreateSequence, CreateTable, DDLElement

# ``JSONB`` on PostgreSQL, ``JSON`` elsewhere. A Python ``None`` is stored as SQL
# ``NULL``, not the JSON value ``null``.
_JSON = JSON(none_as_null=True).with_variant(JSONB(none_as_null=True), "postgresql")

# SQLite gives a row id only to an ``INTEGER`` primary key, so the column is
# ``BIGINT`` on PostgreSQL and ``INTEGER`` on SQLite.
_GLOBAL_POSITION = BigInteger().with_variant(Integer(), "sqlite")

# The name of the unique constraint a stale write breaks. The store maps a
# violation of it, and only it, to ``ExpectedVersionError``.
STREAM_POSITION_CONSTRAINT = "uq_messages_stream_position"

# The databases ``render_ddl`` compiles for.
DDL_DIALECTS: dict[str, type[Dialect]] = {
    "postgresql": postgresql.dialect,
    "sqlite": sqlite.dialect,
}


def build_tables(metadata: MetaData) -> tuple[Table, Table]:
    """Add the ``messages`` and ``snapshots`` tables to ``metadata``.

    Returns the two tables in that order. The tables take the schema of
    ``metadata``.

    ``messages`` holds Message DB's columns plus ``category``, the stream name
    up to its first ``-``. ``global_position`` starts at 1 and is an identity
    column on PostgreSQL and an ``AUTOINCREMENT`` row id on SQLite.
    ``snapshots`` holds one row per snapshot stream and takes no global
    position.
    """
    messages = Table(
        "messages",
        metadata,
        Column(
            "global_position",
            _GLOBAL_POSITION,
            Identity(start=1),
            primary_key=True,
        ),
        Column("id", Text, nullable=False),
        Column("stream_name", Text, nullable=False),
        Column("category", Text, nullable=False),
        Column("position", BigInteger, nullable=False),
        Column("type", Text, nullable=False),
        Column("data", _JSON),
        Column("metadata", _JSON),
        Column("time", DateTime(timezone=True), nullable=False),
        UniqueConstraint("stream_name", "position", name=STREAM_POSITION_CONSTRAINT),
        UniqueConstraint("id", name="uq_messages_id"),
        Index("ix_messages_category_global_position", "category", "global_position"),
        sqlite_autoincrement=True,
    )
    snapshots = Table(
        "snapshots",
        metadata,
        Column("stream_name", Text, primary_key=True),
        Column("id", Text, nullable=False),
        Column("type", Text, nullable=False),
        Column("position", BigInteger, nullable=False),
        Column("data", _JSON),
        Column("metadata", _JSON),
        Column("time", DateTime(timezone=True), nullable=False),
    )
    return messages, snapshots


def render_ddl(dialect_name: str, schema: str | None) -> list[str]:
    """Return the statements that create the two tables in ``schema``.

    ``dialect_name`` is a key of ``DDL_DIALECTS``. The list holds a
    ``CREATE SEQUENCE`` for each sequence a column uses that ``CREATE TABLE``
    does not create, on PostgreSQL only, then a ``CREATE TABLE`` for
    ``messages`` and for ``snapshots``, then a ``CREATE INDEX`` for each of
    their indexes. Each statement ends with ``;``. Rendering connects to no
    database.

    Raises:
        KeyError: ``dialect_name`` is not a key of ``DDL_DIALECTS``.
    """
    return _render_tables(build_tables(MetaData(schema=schema)), dialect_name)


def _render_tables(tables: tuple[Table, ...], dialect_name: str) -> list[str]:
    """Return the statements of ``render_ddl`` for ``tables``."""
    dialect = DDL_DIALECTS[dialect_name]()
    statements: list[DDLElement] = []
    if dialect_name == "postgresql":
        statements.extend(CreateSequence(seq) for seq in _sequences(tables))
    statements.extend(CreateTable(table) for table in tables)
    statements.extend(
        CreateIndex(index)
        for table in tables
        for index in sorted(table.indexes, key=lambda index: str(index.name))
    )
    return [_statement_text(stmt, dialect) for stmt in statements]


def _statement_text(statement: DDLElement, dialect: Dialect) -> str:
    """Return ``statement`` compiled for ``dialect``, ending with ``;``."""
    # SQLAlchemy ends each column line of a ``CREATE TABLE`` with a space.
    lines = str(statement.compile(dialect=dialect)).strip().splitlines()
    return "\n".join(line.rstrip() for line in lines) + ";"


def _sequences(tables: tuple[Table, ...]) -> list[Sequence]:
    """Return the sequences the columns of ``tables`` take their default from.

    An ``Identity`` column is not in the list: ``CREATE TABLE`` creates its
    sequence.
    """
    return [
        column.default
        for table in tables
        for column in table.columns
        if isinstance(column.default, Sequence)
    ]
