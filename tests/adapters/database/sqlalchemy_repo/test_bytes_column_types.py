"""Column types of ``bytes`` fields, with no database connection.

A ``bytes`` field takes the database's binary column, and an item of a list or
set stays text. The tests also cover the keys and indexes each database refuses
over a ``bytes`` field. The live round trip is in
``tests/conformance/database/test_bytes_round_trip.py``.
"""

from dataclasses import dataclass
from typing import Literal

import pytest
import sqlalchemy
from sqlalchemy import types as sa_types
from sqlalchemy.dialects import mysql as mysql_dialect
from sqlalchemy.dialects import postgresql as psql

from protean import Aggregate, DatabaseModel, Entity, Index, ValueObject
from protean.adapters.database.sqlalchemy import (
    MssqlDatabase,
    _check_mysql_index_key_widths,
    render_index_ddl,
)
from protean.exceptions import IncorrectUsageError
from protean.fields import Custom, FieldSpec, HasMany, String, ValueObjectList, field
from protean.fields import ValueObject as ValueObjectField
from tests.adapters.database.sqlalchemy_repo.test_choices_column_mapping import (
    compiled_type,
    host_domain,
    on,
    provider_for,
    table_and_engine,
)
from tests.adapters.database.sqlalchemy_repo.test_mssql_column_mapping import (
    MSSQL_URI,
    column_ddl,
    stub_dbapi,
    table_for,
)

pytestmark = pytest.mark.no_test_domain


class Seal(ValueObject):
    stamp: bytes | None = None


@dataclass(frozen=True)
class Mark:
    raw: bytes


def mark_bytes(mark: Mark) -> bytes:
    return mark.raw


class Attachment(Aggregate):
    content: bytes
    preview: bytes | None = None
    kind: bytes = field(default=b"a", choices=[b"a", b"b"])
    seal = ValueObjectField(Seal)
    chunks: list[bytes] = field(default_factory=list)
    gaps: list[bytes | None] = field(default_factory=list)
    keys: set[bytes] = field(default_factory=set)
    seals = ValueObjectList(content_type=ValueObjectField(Seal), pickled=True)
    mark: Mark | None = field(converter=Mark, serializer=mark_bytes, default=None)


# ``field(identifier=True)`` refuses a ``bytes`` annotation, and ``FieldSpec`` accepts one.
class Blob(Aggregate):
    digest: FieldSpec(bytes, identifier=True)
    name: String(max_length=20)


class UniqueBlob(Aggregate):
    digest: bytes = field(unique=True)


class TextBlob(Aggregate):
    digest: Custom(bytes, identifier=True)
    content: Custom(bytes, max_length=10)
    mark: Custom(Literal[b"a", b"b"], max_length=10)


class PickledKey(Aggregate):
    seals = ValueObjectList(
        content_type=ValueObjectField(Seal), pickled=True, unique=True
    )


class Vault(Aggregate):
    key: FieldSpec(bytes, identifier=True)
    drawers = HasMany("Drawer")


class Drawer(Entity, part_of=Vault):
    label: String(max_length=20)


BYTES_ATTRIBUTES = ["content", "preview", "kind", "seal_stamp", "mark"]


class TestScalarColumns:
    @pytest.mark.parametrize("attribute", BYTES_ATTRIBUTES)
    @pytest.mark.parametrize(
        ("dialect", "expected"),
        [
            pytest.param("sqlite", "BLOB", id="on-sqlite"),
            pytest.param("postgresql", "BYTEA", id="on-postgresql"),
            pytest.param("mysql", "LONGBLOB", id="on-mysql"),
            pytest.param("mariadb", "LONGBLOB", id="on-mariadb"),
        ],
    )
    def test_a_bytes_field_takes_the_binary_column(self, dialect, expected, attribute):
        assert compiled_type(Attachment, dialect, attribute) == expected

    def test_sql_server_takes_varbinary_max(self):
        table = table_for(Attachment)

        assert column_ddl(table, "content") == "content VARBINARY(max) NOT NULL"
        assert column_ddl(table, "preview") == "preview VARBINARY(max) NULL"
        assert column_ddl(table, "mark") == "mark VARBINARY(max) NULL"

    @on(["mysql", "mariadb"])
    def test_a_pickled_list_keeps_its_blob_column(self, dialect):
        assert compiled_type(Attachment, dialect, "seals") == "BLOB"


class TestCustomColumns:
    """A ``Custom(bytes)`` field stores base64 text, so its column stays text."""

    @pytest.mark.parametrize("attribute", ["digest", "content", "mark"])
    @pytest.mark.parametrize(
        ("dialect", "expected"),
        [
            pytest.param(
                "sqlite",
                {"digest": "VARCHAR(255)", "content": "VARCHAR", "mark": "VARCHAR"},
                id="on-sqlite",
            ),
            pytest.param(
                "postgresql",
                {"digest": "VARCHAR(255)", "content": "VARCHAR", "mark": "VARCHAR"},
                id="on-postgresql",
            ),
            pytest.param(
                "mysql",
                {"digest": "VARCHAR(255)", "content": "TEXT", "mark": "TEXT"},
                id="on-mysql",
            ),
        ],
    )
    def test_a_custom_bytes_field_takes_a_text_column(
        self, dialect, expected, attribute
    ):
        assert compiled_type(TextBlob, dialect, attribute) == expected[attribute]

    def test_sql_server_takes_a_text_column(self):
        table = table_for(TextBlob)

        assert "digest VARCHAR(255)" in column_ddl(table, "digest")
        assert column_ddl(table, "content") == "content VARCHAR(max) NULL"
        assert column_ddl(table, "mark") == "mark VARCHAR(max) NULL"


class TestCollectionColumns:
    @pytest.mark.parametrize("attribute", ["chunks", "gaps", "keys"])
    def test_postgresql_stores_the_items_as_text(self, attribute):
        table, _ = table_and_engine(Attachment, "postgresql")

        column_type = table.c[attribute].type
        assert isinstance(column_type, psql.ARRAY)
        assert type(column_type.item_type) is sa_types.String
        assert compiled_type(Attachment, "postgresql", attribute) == "VARCHAR[]"


IDENTIFIER_REMEDY = (
    "Use a str identifier with a max_length, or a generated identifier, or "
    "declare a VARBINARY(n) column for the field in a custom database model."
)
UNIQUE_REMEDY = (
    "Drop the constraint, or declare a VARBINARY(n) column for the field in a "
    "custom database model."
)


class TestKeyColumns:
    @on(["mysql", "mariadb"])
    @pytest.mark.parametrize(
        ("aggregate_cls", "remedy"),
        [(Blob, IDENTIFIER_REMEDY), (UniqueBlob, UNIQUE_REMEDY)],
    )
    def test_mysql_refuses_a_bytes_key(self, dialect, aggregate_cls, remedy):
        with pytest.raises(IncorrectUsageError) as exc:
            table_and_engine(aggregate_cls, dialect)

        message = str(exc.value)
        assert f"Field 'digest' on '{aggregate_cls.__name__}'" in message
        assert "stored as a BLOB" in message
        assert message.endswith(f"so it cannot carry a key. {remedy}")

    @on(["mysql", "mariadb"])
    def test_a_pickled_key_gets_the_string_remedy(self, dialect):
        with pytest.raises(IncorrectUsageError) as exc:
            table_and_engine(PickledKey, dialect)

        assert str(exc.value).endswith(
            "Drop the constraint, or store the value in a bounded String column."
        )

    def test_sql_server_refuses_a_bytes_identifier(self):
        with pytest.raises(IncorrectUsageError) as exc:
            table_for(Blob)

        assert str(exc.value) == (
            "Field 'digest' on 'Blob' is mapped to a VARBINARY(max) column and "
            "marked as primary key. SQL Server cannot use a VARBINARY(max) "
            f"column as a key. {IDENTIFIER_REMEDY}"
        )

    def test_sql_server_refuses_a_unique_bytes_field(self):
        with pytest.raises(IncorrectUsageError) as exc:
            table_for(UniqueBlob)

        assert str(exc.value) == (
            "Field 'digest' on 'UniqueBlob' is mapped to a VARBINARY(max) column "
            "and marked as unique. SQL Server cannot use a VARBINARY(max) column "
            f"as a key. {UNIQUE_REMEDY}"
        )

    @on(["mysql", "mariadb", "mssql"])
    @pytest.mark.parametrize("column_name", [None, "digest_raw"])
    @pytest.mark.parametrize(
        ("aggregate_cls", "trait"),
        [(Blob, "primary_key"), (UniqueBlob, "unique")],
    )
    def test_a_sized_column_of_a_custom_model_is_accepted_as_a_key(
        self, dialect, column_name, aggregate_cls, trait
    ):
        database_type = "mssql" if dialect == "mssql" else "mysql"

        class KeyModel(
            DatabaseModel, part_of=aggregate_cls, database_type=database_type
        ):
            digest = sqlalchemy.Column(
                column_name, sqlalchemy.VARBINARY(64), **{trait: True}
            )

        domain = host_domain([aggregate_cls, KeyModel])
        try:
            with domain.domain_context():
                if dialect == "mssql":
                    provider = MssqlDatabase(
                        name="sql",
                        domain=domain,
                        config={
                            "provider": "mssql",
                            "database_uri": MSSQL_URI,
                            "module": stub_dbapi(),
                        },
                    )
                else:
                    provider = provider_for(dialect, domain)
                table = provider.model_for(aggregate_cls, KeyModel).__table__
        finally:
            domain.close()

        column = table.c[column_name or "digest"]
        assert column.type.compile(dialect=provider._engine.dialect) == "VARBINARY(64)"
        assert getattr(column, trait) is True

    @on(["sqlite", "postgresql"])
    @pytest.mark.parametrize("aggregate_cls", [Blob, UniqueBlob])
    def test_sqlite_and_postgresql_accept_a_bytes_key(self, dialect, aggregate_cls):
        table, _ = table_and_engine(aggregate_cls, dialect)

        assert type(table.c["digest"].type) is sa_types.LargeBinary

    @on(["sqlite", "postgresql"])
    def test_a_link_takes_the_binary_column_of_its_identifier(self, dialect):
        domain = host_domain([Vault, Drawer])
        try:
            with domain.domain_context():
                table = provider_for(dialect, domain).model_for(Drawer).__table__
        finally:
            domain.close()

        assert type(table.c["vault_key"].type) is sa_types.LargeBinary


def bytes_index_aggregate(*fields):
    """Return a fresh aggregate with one index over ``fields``."""

    class Scan(Aggregate, indexes=[Index(*fields, name="ix_scan")]):
        payload: bytes
        note: String(max_length=None)
        name: String(max_length=20)
        seal = ValueObjectField(Seal)

    return Scan


BYTES_REMEDY = (
    "Leave payload out of the index, or declare a VARBINARY(n) column for it "
    "in a custom database model."
)


class TestDeclaredIndexes:
    @on(["mysql", "mariadb"])
    def test_the_mysql_model_builder_refuses_a_bytes_field(self, dialect):
        with pytest.raises(IncorrectUsageError) as exc:
            table_and_engine(bytes_index_aggregate("payload"), dialect)

        message = str(exc.value)
        assert "Index 'ix_scan' on 'Scan' covers payload" in message
        assert message.endswith(BYTES_REMEDY)

    def test_the_sql_server_model_builder_refuses_a_bytes_field(self):
        with pytest.raises(IncorrectUsageError) as exc:
            table_for(bytes_index_aggregate("payload"))

        message = str(exc.value)
        assert "Index 'ix_scan' on 'Scan' covers payload" in message
        assert BYTES_REMEDY in message
        assert "max_length" not in message

    @on(["mysql", "mariadb", "mssql"])
    @pytest.mark.parametrize("attribute", ["payload", "seal__stamp"])
    def test_the_index_renderer_refuses_a_bytes_field(self, dialect, attribute):
        aggregate_cls = bytes_index_aggregate("name", attribute)
        domain = host_domain([aggregate_cls])
        try:
            with domain.domain_context():
                with pytest.raises(IncorrectUsageError) as exc:
                    render_index_ddl(aggregate_cls, dialect)
        finally:
            domain.close()

        message = str(exc.value)
        assert f"covers {attribute}, which maps" in message
        assert f"Leave {attribute} out of the index" in message
        assert "max_length" not in message

    @on(["mysql", "mssql"])
    def test_a_string_beside_a_bytes_field_gets_its_own_remedy(self, dialect):
        aggregate_cls = bytes_index_aggregate("payload", "note")
        domain = host_domain([aggregate_cls])
        try:
            with domain.domain_context():
                with pytest.raises(IncorrectUsageError) as exc:
                    render_index_ddl(aggregate_cls, dialect)
        finally:
            domain.close()

        message = str(exc.value)
        assert "covers payload, note, which map to" in message
        assert f"{BYTES_REMEDY} Give note a max_length" in message

    @on(["mysql", "mssql"])
    @pytest.mark.parametrize("fields", [("digest",), ("vault_key",)])
    def test_the_index_renderer_refuses_a_bytes_identifier_and_a_link_to_one(
        self, dialect, fields
    ):
        domain = host_domain([])

        class Vault(Aggregate, domain=domain):
            key: FieldSpec(bytes, identifier=True)
            drawers = HasMany("Drawer")

        class Drawer(
            Entity, part_of=Vault, indexes=[Index(*fields, name="ix")], domain=domain
        ):
            digest: FieldSpec(bytes, identifier=True)

        try:
            domain.init(traverse=False)
            with domain.domain_context():
                with pytest.raises(IncorrectUsageError) as exc:
                    render_index_ddl(Drawer, dialect)
        finally:
            domain.close()

        message = str(exc.value)
        assert f"covers {fields[0]}, which maps" in message
        assert f"Leave {fields[0]} out of the index" in message
        assert "string identity" not in message

    @on(["sqlite", "postgresql"])
    def test_sqlite_and_postgresql_index_a_bytes_field(self, dialect):
        table, _ = table_and_engine(bytes_index_aggregate("payload"), dialect)

        assert "ix_scan" in {index.name for index in table.indexes}

    @pytest.mark.parametrize(
        "column_type",
        [
            mysql_dialect.TINYBLOB(),
            mysql_dialect.MEDIUMBLOB(),
            mysql_dialect.LONGBLOB(),
        ],
        ids=["tinyblob", "mediumblob", "longblob"],
    )
    def test_mysql_refuses_an_index_over_its_own_blob_types(self, column_type):
        aggregate_cls = bytes_index_aggregate("name")
        column = sqlalchemy.Column("name", column_type)

        with pytest.raises(IncorrectUsageError, match="covers name, which maps"):
            _check_mysql_index_key_widths(
                aggregate_cls.meta_.indexes, aggregate_cls, lambda name: column
            )

    @on(["mysql", "mariadb", "mssql"])
    def test_an_index_over_a_sized_varbinary_column_is_accepted(self, dialect):
        aggregate_cls = bytes_index_aggregate("payload")
        database_type = "mssql" if dialect == "mssql" else "mysql"

        class ScanModel(
            DatabaseModel, part_of=aggregate_cls, database_type=database_type
        ):
            payload = sqlalchemy.Column(sqlalchemy.VARBINARY(64))
            name = sqlalchemy.Column(sqlalchemy.String(20))

        domain = host_domain([aggregate_cls, ScanModel])
        try:
            with domain.domain_context():
                table = (
                    provider_for(dialect, domain)
                    .model_for(aggregate_cls, ScanModel)
                    .__table__
                )
        finally:
            domain.close()

        assert "ix_scan" in {index.name for index in table.indexes}
