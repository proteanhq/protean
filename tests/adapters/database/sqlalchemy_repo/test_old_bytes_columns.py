"""A ``bytes`` column created before 0.19 loads after the migration guide's statements.

Protean 0.18 gave a ``bytes`` field the column of a ``str`` field.
``create_old_table`` creates that column, and ``save_as_before`` saves a value
the way 0.18 did, by binding ``bytes`` to a text column. SQLite needs no
statement.
"""

from uuid import uuid4

import pytest
import sqlalchemy as sa
from sqlalchemy.exc import DataError, DBAPIError

from protean import Aggregate, Domain
from protean.fields import field
from tests.shared import (
    MARIADB_URI,
    MSSQL_URI,
    MYSQL_URI,
    POSTGRES_URI,
    provider_adapter,
)

pytest.importorskip("alembic")
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext

from protean.adapters.database.schema_migrator.autogenerate import (
    _compare,
    configure_options,
)

pytestmark = pytest.mark.no_test_domain

RAW = b"\x00\xff"


class Attachment(Aggregate):
    name: str | None = field(max_length=20, default=None)
    content: bytes


# The statements in docs/reference/migration/v0-19.md.
POSTGRESQL_RESTORE = r"""
UPDATE attachment
SET content = convert_from(content::bytea, 'UTF8')
WHERE content ~ '^\\x5c78((3[0-9]|6[1-6]){2})*$'
"""
POSTGRESQL_STATEMENTS = [
    "ALTER TABLE attachment ALTER COLUMN content TYPE bytea USING content::bytea",
]
MYSQL_STATEMENTS = ["ALTER TABLE attachment MODIFY content LONGBLOB NOT NULL"]
MSSQL_STATEMENTS = [
    "ALTER TABLE attachment ADD content_new VARBINARY(max) NULL",
    "UPDATE attachment SET content_new = CONVERT(VARBINARY(max), content)",
    "ALTER TABLE attachment ALTER COLUMN content_new VARBINARY(max) NOT NULL",
    "ALTER TABLE attachment DROP COLUMN content",
    "EXEC sp_rename 'attachment.content_new', 'content', 'COLUMN'",
]

SQLITE = pytest.param(
    "sqlite", None, sa.String(), marks=pytest.mark.sqlite, id="on-sqlite"
)
POSTGRESQL = pytest.param(
    "postgresql",
    POSTGRES_URI,
    sa.String(),
    marks=pytest.mark.postgresql,
    id="on-postgresql",
)
MYSQL = pytest.param(
    "mysql", MYSQL_URI, sa.Text(), marks=pytest.mark.mysql, id="on-mysql"
)
MARIADB = pytest.param(
    "mysql", MARIADB_URI, sa.Text(), marks=pytest.mark.mysql, id="on-mariadb"
)
MSSQL = pytest.param(
    "mssql", MSSQL_URI, sa.String(), marks=pytest.mark.mssql, id="on-mssql"
)

STATEMENTS = {
    "postgresql": POSTGRESQL_STATEMENTS,
    "mysql": MYSQL_STATEMENTS,
    "mssql": MSSQL_STATEMENTS,
}


class Database:
    """The ``attachment`` table on one server, and the domain that reads it."""

    def __init__(self, domain, provider_name, old_type):
        self.domain = domain
        self.provider_name = provider_name
        self.old_type = old_type
        self.repo = domain.repository_for(Attachment)
        self.table = self.repo._dao.database_model_cls.__table__
        self.provider = provider_adapter(domain, "default")
        self.engine = self.provider._engine

    def create_old_table(self):
        self.old_table = self.table.to_metadata(sa.MetaData())
        self.old_table.c["content"].type = self.old_type
        self.old_table.create(self.engine)

    def save_as_before(self, value):
        """Insert a row the way 0.18 did, and return its identifier."""
        attachment_id = str(uuid4())
        with self.engine.begin() as connection:
            connection.execute(
                sa.insert(self.old_table).values(
                    id=attachment_id, name="old", content=value, _version=0
                )
            )
        return attachment_id

    def convert(self):
        for statement in STATEMENTS[self.provider_name]:
            with self.engine.begin() as connection:
                connection.execute(sa.text(statement))

    def drift(self):
        """Return the lines ``protean db check`` reports for the database."""
        metadata = self.provider.metadata
        with self.engine.connect() as connection:
            context = MigrationContext.configure(
                connection,
                opts=configure_options(metadata, self.provider_name, connection),
            )
            return _compare(context, metadata)


@pytest.fixture
def database(request, tmp_path):
    provider_name, uri, old_type = request.param
    domain = Domain(
        name="Old bytes columns",
        config={
            "databases": {
                "default": {
                    "provider": provider_name,
                    "database_uri": uri or f"sqlite:///{tmp_path / 'old.db'}",
                }
            }
        },
    )
    domain.register(Attachment)
    domain.init(traverse=False)
    try:
        with domain.domain_context():
            database = Database(domain, provider_name, old_type)
            database.table.drop(database.engine, checkfirst=True)
            yield database
            database.table.drop(database.engine, checkfirst=True)
    finally:
        domain.close()


def on(*servers):
    return pytest.mark.parametrize(
        "database",
        [
            pytest.param(server.values, marks=server.marks, id=server.id)
            for server in servers
        ],
        indirect=True,
    )


@on(POSTGRESQL, MSSQL)
@pytest.mark.parametrize("value", [b"\x00\xffhi", b"hi", b""])
def test_a_converted_column_loads_each_old_value(database, value):
    database.create_old_table()
    attachment_id = database.save_as_before(value)

    database.convert()

    assert database.repo.get(attachment_id).content == value


@on(POSTGRESQL)
def test_postgresql_held_the_hex_text_of_each_value(database):
    database.create_old_table()
    with database.engine.begin() as connection:
        connection.execute(
            sa.insert(database.old_table),
            [
                {"id": "a", "name": "raw", "content": r"\x00ff6869", "_version": 0},
                {"id": "b", "name": "empty", "content": r"\x", "_version": 0},
            ],
        )

    database.convert()

    assert database.repo.get("a").content == b"\x00\xffhi"
    assert database.repo.get("b").content == b""


# The text that Protean 0.18.2 stored for each value: after the first save, and
# after each later load and save of the same aggregate.
STORED_BY_0_18 = [
    (RAW, [r"\x00ff", r"\x5c7830306666", r"\x5c78356337383330333036363636"]),
    (b"hi", [r"\x6869", r"\x5c7836383639"]),
    (b"", [r"\x", r"\x5c78"]),
]


@on(POSTGRESQL)
@pytest.mark.parametrize(
    ("value", "stored"), STORED_BY_0_18, ids=["raw", "hi", "empty"]
)
def test_the_restore_statement_recovers_rows_saved_again(database, value, stored):
    database.create_old_table()
    with database.engine.begin() as connection:
        connection.execute(
            sa.insert(database.old_table),
            [
                {"id": str(saves), "name": "old", "content": text, "_version": saves}
                for saves, text in enumerate(stored)
            ],
        )

    updated = []
    while not updated or updated[-1]:
        with database.engine.begin() as connection:
            updated.append(connection.execute(sa.text(POSTGRESQL_RESTORE)).rowcount)
    database.convert()

    assert updated == list(range(len(stored) - 1, -1, -1))
    assert [database.repo.get(str(saves)).content for saves in range(len(stored))] == [
        value
    ] * len(stored)


@on(POSTGRESQL)
def test_the_generated_alter_column_call_takes_the_cast(database):
    database.create_old_table()
    attachment_id = database.save_as_before(RAW)

    with database.engine.begin() as connection:
        Operations(MigrationContext.configure(connection)).alter_column(
            "attachment",
            "content",
            type_=sa.LargeBinary(),
            existing_type=sa.String(),
            existing_nullable=False,
            postgresql_using="content::bytea",
        )

    assert database.repo.get(attachment_id).content == RAW
    assert database.drift() == []


@on(MYSQL, MARIADB)
@pytest.mark.parametrize("value", [b"hi", b"", b"\x00", "é漢".encode()])
def test_a_converted_mysql_column_loads_each_old_value(database, value):
    database.create_old_table()
    attachment_id = database.save_as_before(value)

    database.convert()

    assert database.repo.get(attachment_id).content == value


OPTIONAL_STATEMENTS = {
    "postgresql": POSTGRESQL_STATEMENTS,
    "mysql": ["ALTER TABLE attachment MODIFY content LONGBLOB NULL"],
    "mssql": [s for s in MSSQL_STATEMENTS if "NOT NULL" not in s],
}


@on(POSTGRESQL, MYSQL, MARIADB, MSSQL)
def test_the_optional_statements_keep_values_and_nulls(database):
    assert_optional_statements_keep_values_and_nulls(database)


@on(MYSQL, MARIADB)
def test_the_optional_statements_convert_an_old_mysql_link_column(database):
    """MySQL and MariaDB stored a link to a ``bytes`` identifier as ``VARCHAR(255)``."""
    database.old_type = sa.String(255)
    assert_optional_statements_keep_values_and_nulls(database)


def assert_optional_statements_keep_values_and_nulls(database):
    database.table.c["content"].nullable = True
    database.create_old_table()
    database.save_as_before(None)
    database.save_as_before(b"hi")

    for statement in OPTIONAL_STATEMENTS[database.provider_name]:
        with database.engine.begin() as connection:
            connection.execute(sa.text(statement))

    with database.engine.connect() as connection:
        contents = connection.scalars(sa.select(database.table.c["content"])).all()
    assert sorted(contents, key=lambda value: value is None) == [b"hi", None]
    assert database.drift() == []


@on(MYSQL, MARIADB)
def test_an_old_mysql_column_refused_bytes_that_are_not_utf_8(database):
    database.create_old_table()

    with pytest.raises(DataError, match="Incorrect string value"):
        database.save_as_before(RAW)


@on(SQLITE)
@pytest.mark.parametrize("value", [RAW, b"hi", b""])
def test_an_old_sqlite_column_loads_and_filters_with_no_statement(database, value):
    database.create_old_table()
    attachment_id = database.save_as_before(value)

    assert database.repo.get(attachment_id).content == value
    found = database.repo._dao.query.filter(content=value).all().items
    assert [attachment.id for attachment in found] == [attachment_id]


@on(POSTGRESQL, MYSQL, MARIADB, MSSQL)
def test_a_converted_column_takes_new_values(database):
    database.create_old_table()
    database.convert()
    attachment = Attachment(name="new", content=RAW)
    database.repo.add(attachment)

    assert database.repo.get(attachment.id).content == RAW


@on(MSSQL)
def test_sql_server_refuses_a_direct_change_of_type(database):
    """The guide copies the values to a new column for this reason."""
    database.create_old_table()

    with pytest.raises(DBAPIError, match="Implicit conversion from data type varchar"):
        with database.engine.begin() as connection:
            connection.execute(
                sa.text(
                    "ALTER TABLE attachment ALTER COLUMN content "
                    "VARBINARY(max) NOT NULL"
                )
            )


@on(SQLITE, POSTGRESQL, MYSQL, MARIADB, MSSQL)
class TestDrift:
    def test_an_old_column_is_reported(self, database):
        database.create_old_table()

        assert database.drift() == ["modify_type attachment.content"]

    def test_a_new_table_is_not_reported(self, database):
        database.table.create(database.engine)

        assert database.drift() == []


@on(POSTGRESQL, MYSQL, MARIADB, MSSQL)
def test_a_converted_column_is_not_reported(database):
    database.create_old_table()
    database.convert()

    assert database.drift() == []
