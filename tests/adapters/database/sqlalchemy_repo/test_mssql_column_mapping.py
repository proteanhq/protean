"""Date and time column types, and index key columns, for the SQL Server provider.

Nothing here opens a connection. A provider constructed on its own skips the
liveness check, so the core suite can pin the column types the adapter picks
when it builds a model. The round-trip against a live SQL Server lives in
``mssql/``.

SQL Server's ``DATETIME`` rounds to increments of about 3 ms, so two timestamps
written microseconds apart can read back equal without any error.
"""

import datetime
import types
from typing import Any

import pytest
from sqlalchemy import Column
from sqlalchemy import types as sa_types
from sqlalchemy.dialects import mssql as mssql_dialect
from sqlalchemy.dialects import mysql as mysql_dialect
from sqlalchemy.dialects import postgresql as postgresql_dialect
from sqlalchemy.dialects import sqlite as sqlite_dialect
from sqlalchemy.orm import mapped_column
from sqlalchemy.schema import CreateIndex, CreateTable

from protean import Aggregate, DatabaseModel, Domain, Entity, ValueObject
from protean.adapters.database.sqlalchemy import (
    MSSQLJSON,
    MssqlDatabase,
    MysqlDatabase,
    PostgresqlDatabase,
    SqliteDatabase,
    UTCDateTime,
    render_index_ddl,
)
from protean.core.index import Index
from protean.exceptions import IncorrectUsageError
from protean.fields import FieldSpec, field
from protean.utils.consume_idempotency import ProcessedMessage
from protean.utils.outbox import Outbox
from protean.utils.query import Q
from tests.shared import MSSQL_URI, MYSQL_URI, POSTGRES_URI

pytestmark = pytest.mark.no_test_domain


class Booking(Aggregate):
    reference: str | None = field(max_length=50, default=None)
    booked_at: datetime.datetime
    cancelled_at: datetime.datetime | None = None
    travel_date: datetime.date | None = None
    extra: dict[str, Any] | list[Any] = field(default_factory=dict)


class Window(ValueObject):
    opens_at: datetime.datetime | None = None
    opens_on: datetime.date | None = None


class Slot(Aggregate):
    window: Window | None = None


def host_domain(aggregate_cls):
    domain = Domain(
        name="MSSQL mapping",
        config={
            "identity_type": "uuid",
            "databases": {"default": {"provider": "memory"}},
        },
    )
    domain.register(aggregate_cls)
    domain.init(traverse=False)
    return domain


def stub_dbapi():
    """Return a DBAPI module that stands in for pyodbc.

    pyodbc loads only where the unixODBC library is installed, and nothing here
    connects, so the SQL Server engine gets this module instead.
    """
    dbapi = types.ModuleType("stub_dbapi")
    dbapi.paramstyle = "qmark"
    dbapi.version = "5.0.0"
    dbapi.Cursor = type("Cursor", (), {"nextset": None})
    return dbapi


def table_for(aggregate_cls, provider_cls=MssqlDatabase, uri=MSSQL_URI):
    domain = host_domain(aggregate_cls)
    config = {"provider": provider_cls.database_type, "database_uri": uri}
    if provider_cls is MssqlDatabase:
        config["module"] = stub_dbapi()
    provider = provider_cls(name="sql", domain=domain, config=config)
    try:
        with domain.domain_context():
            return provider.model_for(aggregate_cls).__table__
    finally:
        domain.close()


def sql_server_2016():
    """Return the SQL Server dialect as it is set up after connecting to a 2016 server.

    A bare ``mssql.dialect()`` assumes a server older than 2008 and compiles
    ``Date`` as ``DATETIME``.
    """
    dialect = mssql_dialect.dialect()
    dialect.server_version_info = (13,)
    dialect._setup_version_attributes()
    return dialect


def column_ddl(table, name):
    """Return the line ``CREATE TABLE`` emits on SQL Server for column ``name``."""
    ddl = str(CreateTable(table).compile(dialect=sql_server_2016()))
    lines = [line.strip().rstrip(",") for line in ddl.splitlines()]
    matching = [line for line in lines if line.startswith(f"{name} ")]
    assert len(matching) == 1, ddl
    return matching[0]


class TestDateTimeOnSqlServer:
    def test_datetime_is_a_datetime2(self):
        table = table_for(Booking)

        assert isinstance(table.c["booked_at"].type, UTCDateTime)
        assert isinstance(table.c["booked_at"].type.impl, mssql_dialect.DATETIME2)
        assert column_ddl(table, "booked_at") == "booked_at DATETIME2 NOT NULL"

    def test_an_optional_datetime_stays_nullable(self):
        table = table_for(Booking)

        assert isinstance(table.c["cancelled_at"].type.impl, mssql_dialect.DATETIME2)
        assert column_ddl(table, "cancelled_at") == "cancelled_at DATETIME2 NULL"

    def test_date_is_not_widened(self):
        table = table_for(Booking)

        assert not isinstance(table.c["travel_date"].type, sa_types.DateTime)
        assert column_ddl(table, "travel_date") == "travel_date DATE NULL"

    def test_other_types_are_left_alone(self):
        table = table_for(Booking)

        assert column_ddl(table, "reference") == "reference VARCHAR(50) NULL"
        assert isinstance(table.c["extra"].type, MSSQLJSON)

    def test_a_value_object_datetime_is_a_datetime2(self):
        table = table_for(Slot)

        assert column_ddl(table, "window_opens_at") == "window_opens_at DATETIME2 NULL"
        assert column_ddl(table, "window_opens_on") == "window_opens_on DATE NULL"

    def test_the_processed_message_timestamp_is_a_datetime2(self):
        table = table_for(ProcessedMessage)

        assert column_ddl(table, "processed_at") == "processed_at DATETIME2 NULL"

    def test_every_outbox_timestamp_is_a_datetime2(self):
        """The claim orders on ``created_at``, so rounding it reorders rows."""
        table = table_for(Outbox)
        timestamps = [
            "created_at",
            "published_at",
            "last_processed_at",
            "next_retry_at",
            "locked_until",
        ]

        for name in timestamps:
            assert isinstance(table.c[name].type.impl, mssql_dialect.DATETIME2), name
        assert column_ddl(table, "created_at") == "created_at DATETIME2 NULL"


class TestDateTimeOnOtherDatabases:
    def test_postgresql_keeps_timestamp(self):
        column = table_for(Booking, PostgresqlDatabase, POSTGRES_URI).c["booked_at"]

        assert isinstance(column.type, UTCDateTime)
        assert type(column.type.impl) is sa_types.DateTime

    def test_sqlite_keeps_datetime(self):
        column = table_for(Booking, SqliteDatabase, "sqlite:///:memory:").c["booked_at"]

        assert isinstance(column.type, UTCDateTime)
        assert type(column.type.impl) is sa_types.DateTime

    def test_mysql_keeps_datetime_with_microseconds(self):
        column = table_for(Booking, MysqlDatabase, MYSQL_URI).c["booked_at"]

        assert isinstance(column.type, UTCDateTime)
        assert isinstance(column.type.impl, mysql_dialect.DATETIME)
        assert column.type.impl.fsp == 6


def index_domain(aggregate_cls, models=()):
    """Return a memory-backed domain that owns ``aggregate_cls`` and its custom ``models``."""
    domain = Domain(
        name="MSSQL indexes",
        config={
            "identity_type": "uuid",
            "databases": {"default": {"provider": "memory"}},
        },
    )
    domain.register(aggregate_cls)
    for model_cls in models:
        domain.register(model_cls)
    domain.init(traverse=False)
    return domain


def mssql_index_names(aggregate_cls, model_cls=None, **engine_args):
    """Return the index names on the table the SQL Server provider builds.

    With ``model_cls``, the table is built from that custom model.
    ``engine_args`` go to ``create_engine`` through the provider config.
    """
    domain = index_domain(aggregate_cls, [model_cls] if model_cls else [])
    try:
        provider = MssqlDatabase(
            name="sql",
            domain=domain,
            config={
                "provider": "mssql",
                "database_uri": MSSQL_URI,
                "module": stub_dbapi(),
                **engine_args,
            },
        )
        with domain.domain_context():
            table = provider.model_for(aggregate_cls, model_cls).__table__
        return {index.name for index in table.indexes}
    finally:
        domain.close()


def rendered(aggregate_cls, dialect="mssql", models=()):
    """Return the ``CREATE INDEX`` statements rendered offline for ``dialect``."""
    domain = index_domain(aggregate_cls, models)
    try:
        with domain.domain_context():
            return render_index_ddl(aggregate_cls, dialect)
    finally:
        domain.close()


def user(*indexes):
    """Return a fresh ``User`` aggregate that declares ``indexes``."""

    class User(Aggregate, indexes=list(indexes)):
        name: str | None = field(max_length=100, default=None)
        city = FieldSpec(str)
        bio = FieldSpec(str, field_kind="text")
        prefs: dict[str, Any] | list[Any] = field(default_factory=dict)
        tags: list[Any] = field(default_factory=list)
        zip_code: str | None = field(max_length=255, default=None)
        summary: str | None = field(max_length=200, default=None)
        alias = FieldSpec(str)
        windows: list[Window] = field(default_factory=list)

    return User


def user_model(user_cls, *raw_indexes):
    """Return a SQL Server model of ``user_cls`` that declares ``raw_indexes``."""

    class UserModel(
        DatabaseModel,
        part_of=user_cls,
        database_type="mssql",
        indexes=list(raw_indexes),
    ):
        pass

    return UserModel


class TestIndexKeyColumnsOnSqlServer:
    """Protean refuses a ``max`` type as an index key column before SQL Server does.

    SQL Server refuses one at ``CREATE INDEX``.
    """

    UNBOUNDED = ["city", "bio", "prefs", "tags", "windows", "alias"]

    @pytest.mark.parametrize("field_name", UNBOUNDED)
    def test_the_model_refuses_an_unbounded_key_column(self, field_name):
        with pytest.raises(IncorrectUsageError) as exc:
            mssql_index_names(user(Index(field_name, name="ix_key")))

        message = str(exc.value)
        assert f"on 'User' covers {field_name}, which maps" in message
        assert "'ix_key'" in message
        assert "max_length" in message
        assert "include=" in message

    def test_a_renamed_unbounded_key_column_is_refused_by_its_domain_name(self):
        user_cls = user(Index("alias", name="ix_key"))

        class AliasModel(DatabaseModel, part_of=user_cls, database_type="mssql"):
            alias = Column("alias_col")

        with pytest.raises(IncorrectUsageError) as exc:
            mssql_index_names(user_cls, model_cls=AliasModel)

        assert "on 'User' covers alias, which maps" in str(exc.value)

    @pytest.mark.parametrize("field_name", UNBOUNDED)
    def test_the_renderer_refuses_an_unbounded_key_column(self, field_name):
        with pytest.raises(IncorrectUsageError) as exc:
            rendered(user(Index(field_name, name="ix_key")))

        assert f"on 'User' covers {field_name}, which maps" in str(exc.value)

    @pytest.mark.parametrize("fields", [("name", "city"), ("city", "name")])
    def test_one_unbounded_column_in_a_composite_key_is_refused(self, fields):
        for build in (mssql_index_names, rendered):
            with pytest.raises(IncorrectUsageError) as exc:
                build(user(Index(*fields, name="ix_both")))

            assert "covers city, which maps" in str(exc.value)

    def test_every_unbounded_column_is_named_once(self):
        for build in (mssql_index_names, rendered):
            with pytest.raises(IncorrectUsageError) as exc:
                build(user(Index("city", "bio", "city", name="ix_many")))

            assert "covers city, bio, which map to" in str(exc.value)

    def test_an_unnamed_index_is_named_by_its_fields(self):
        with pytest.raises(IncorrectUsageError) as exc:
            rendered(user(Index("city")))

        assert "'over city'" in str(exc.value)

    def test_a_bounded_key_column_is_accepted(self):
        index = Index("zip_code", name="ix_zip")

        assert "ix_zip" in mssql_index_names(user(index))
        assert rendered(user(index)) == ["CREATE INDEX ix_zip ON [user] (zip_code)"]

    def test_a_text_field_with_a_max_length_is_accepted(self):
        index = Index("summary", name="ix_summary")

        assert "ix_summary" in mssql_index_names(user(index))
        assert rendered(user(index)) == ["CREATE INDEX ix_summary ON [user] (summary)"]

    def test_an_unbounded_include_column_is_accepted(self):
        index = Index("zip_code", include=["city", "bio"], name="ix_zip")

        assert "ix_zip" in mssql_index_names(user(index))
        statements = rendered(user(index))
        assert len(statements) == 1
        assert "INCLUDE (city, bio)" in statements[0]

    def test_a_raw_index_is_not_checked(self):
        """A raw index lives on the database model, outside the key-column check."""
        raw = Index.from_sql("mssql", "CREATE INDEX ix_raw ON [user] (city)")

        user_cls = user()

        assert rendered(user_cls, models=[user_model(user_cls, raw)]) == [
            "CREATE INDEX ix_raw ON [user] (city)"
        ]

    def test_other_dialects_render_the_same_index(self):
        assert rendered(user(Index("city", name="ix_city")), "postgresql") == [
            'CREATE INDEX ix_city ON "user" (city)'
        ]


class Place(Aggregate, indexes=[Index("window__opens_at", "city", name="ix_place")]):
    city = FieldSpec(str)
    window: Window | None = None


class TestValueObjectNameInAKeyOnSqlServer:
    def test_the_renderer_checks_the_other_key_columns(self):
        with pytest.raises(IncorrectUsageError) as exc:
            rendered(Place)

        assert "covers city, which maps" in str(exc.value)

    def test_the_model_checks_the_other_key_columns(self):
        with pytest.raises(IncorrectUsageError) as exc:
            mssql_index_names(Place)

        assert "covers city, which maps" in str(exc.value)


class Doc(Aggregate, indexes=[Index("slug", name="ix_slug")]):
    slug = FieldSpec(str)


def doc_model(database_type):
    """Return a fresh custom model of ``Doc`` for ``database_type``."""

    class DocModel(DatabaseModel, part_of=Doc, database_type=database_type):
        slug = Column(sa_types.String(100))

    return DocModel


class TestRenderWithACustomModelOnSqlServer:
    """The renderer leaves an entity with a custom model to ``protean db setup``.

    The renderer cannot see the columns a custom model declares, and
    ``protean db setup`` reads the real columns.
    """

    @pytest.mark.parametrize(
        "database_type", ["mssql", None], ids=["sql-server-model", "any-database"]
    )
    def test_a_custom_model_skips_the_check(self, database_type):
        statements = rendered(Doc, models=[doc_model(database_type)])

        assert statements == ["CREATE INDEX ix_slug ON doc (slug)"]

    def test_a_model_for_another_database_does_not_skip_it(self):
        with pytest.raises(IncorrectUsageError, match="covers slug, which maps"):
            rendered(Doc, models=[doc_model("mysql")])


def note_index_names(index, **engine_args):
    """Return the index names on a fresh ``Note`` that declares ``index``.

    The SQL Server provider builds the table from the custom model ``NoteModel``.
    """

    class Note(Aggregate, indexes=[index]):
        summary = FieldSpec(str)
        body = FieldSpec(str)
        digest = FieldSpec(str)
        blob = FieldSpec(str)
        wide = FieldSpec(str)
        nwide = FieldSpec(str)
        doc = FieldSpec(str)
        tags = FieldSpec(str)
        legacy = FieldSpec(str)
        nlegacy = FieldSpec(str)

    class NoteModel(DatabaseModel, part_of=Note, database_type="mssql"):
        summary = Column(sa_types.Text(200))
        body = Column(sa_types.Text())
        digest = Column(sa_types.LargeBinary(64))
        blob = Column(sa_types.LargeBinary())
        wide = Column(sa_types.String("max"))
        nwide = Column(mssql_dialect.NVARCHAR("max"))
        doc = Column(sa_types.JSON())
        tags = Column(postgresql_dialect.ARRAY(sa_types.Integer))
        legacy = Column(mssql_dialect.TEXT(collation="Latin1_General_CI_AS"))
        nlegacy = Column(mssql_dialect.NTEXT(collation="Latin1_General_CI_AS"))

    return mssql_index_names(Note, model_cls=NoteModel, **engine_args)


class TestCustomModelKeyColumnsOnSqlServer:
    """The model builder reads a custom model's real column types."""

    @pytest.mark.parametrize("field_name", ["summary", "digest"])
    def test_a_lengthed_text_or_binary_column_is_accepted(self, field_name):
        index = Index(field_name, name="ix_key")

        assert "ix_key" in note_index_names(index)

    @pytest.mark.parametrize("field_name", ["body", "blob", "wide", "nwide", "doc"])
    def test_a_max_column_is_refused(self, field_name):
        with pytest.raises(IncorrectUsageError) as exc:
            note_index_names(Index(field_name, name="ix_key"))

        message = str(exc.value)
        assert f"covers {field_name}, which maps" in message
        assert "narrow the column in its custom database model" in message

    @pytest.mark.parametrize("field_name", ["legacy", "nlegacy"])
    def test_a_collated_text_or_ntext_column_is_refused(self, field_name):
        with pytest.raises(IncorrectUsageError) as exc:
            note_index_names(Index(field_name, name="ix_key"))

        message = str(exc.value)
        assert f"covers {field_name}, which maps" in message
        assert "A TEXT, NTEXT or IMAGE column may not." in message

    @pytest.mark.parametrize("field_name", ["summary", "digest"])
    def test_without_large_types_a_lengthed_column_is_refused(self, field_name):
        """The engine emits ``Text(200)`` as ``TEXT`` and ``LargeBinary(64)`` as ``IMAGE``.

        This holds with ``deprecate_large_types=False``.
        """
        with pytest.raises(IncorrectUsageError) as exc:
            note_index_names(
                Index(field_name, name="ix_key"), deprecate_large_types=False
            )

        assert f"covers {field_name}, which maps" in str(exc.value)

    def test_a_column_sql_server_cannot_compile_is_left_to_create_table(self):
        index = Index("tags", name="ix_tags")

        assert "ix_tags" in note_index_names(index)


class TestAssociationKeyColumnOnSqlServer:
    """The error for an association key column gives a remedy other than ``max_length``.

    Under a string identity the column has no length on SQL Server, and the
    entity never declared the column.
    """

    @staticmethod
    def bin_domain(identity_type, field_name):
        """Return a domain and its fresh ``Bin`` with an index over ``field_name``."""
        domain = Domain(
            name="MSSQL references",
            config={
                "identity_type": identity_type,
                "databases": {"default": {"provider": "memory"}},
            },
        )
        try:

            class Rack(Aggregate, domain=domain):
                name: str | None = field(max_length=50, default=None)
                slots: list["Bin"] = field(default_factory=list)

            class Bin(
                Entity,
                part_of=Rack,
                indexes=[Index(field_name, name="ix_rack")],
                domain=domain,
            ):
                label: str | None = field(max_length=50, default=None)

            domain.init(traverse=False)
        except Exception:
            domain.close()
            raise
        return domain, Bin

    def render(self, identity_type, field_name):
        domain, bin_cls = self.bin_domain(identity_type, field_name)
        try:
            with domain.domain_context():
                return render_index_ddl(bin_cls, "mssql")
        finally:
            domain.close()

    def model_index_names(self, identity_type, field_name):
        domain, bin_cls = self.bin_domain(identity_type, field_name)
        try:
            provider = MssqlDatabase(
                name="sql",
                domain=domain,
                config={
                    "provider": "mssql",
                    "database_uri": MSSQL_URI,
                    "module": stub_dbapi(),
                },
            )
            with domain.domain_context():
                table = provider.model_for(bin_cls).__table__
            return {index.name for index in table.indexes}
        finally:
            domain.close()

    def test_a_string_identity_reference_is_refused(self):
        for build in (self.render, self.model_index_names):
            with pytest.raises(IncorrectUsageError) as exc:
                build("string", "rack_id")

            message = str(exc.value)
            assert "covers rack_id, which maps" in message
            assert "rack_id holds the referenced aggregate's string identity" in message
            assert "max_length" not in message

    def test_a_uuid_identity_reference_is_accepted(self):
        assert self.render("uuid", "rack_id") == [
            "CREATE INDEX ix_rack ON bin (rack_id)"
        ]
        assert "ix_rack" in self.model_index_names("uuid", "rack_id")

    def test_a_reference_name_is_refused_and_gives_its_link(self):
        with pytest.raises(
            IncorrectUsageError, match="a query names its link: `rack_id`"
        ):
            self.render("uuid", "rack")


class Coupon(Aggregate):
    code = FieldSpec(str, unique=True)


def coupon_table(declared, provider_cls=MssqlDatabase, uri=MSSQL_URI):
    """Return the table built from a model that declares ``code`` as ``declared``."""

    class CouponModel(
        DatabaseModel, part_of=Coupon, database_type=provider_cls.database_type
    ):
        code = declared

    domain = index_domain(Coupon, [CouponModel])
    config = {"provider": provider_cls.database_type, "database_uri": uri}
    if provider_cls is MssqlDatabase:
        config["module"] = stub_dbapi()
    try:
        provider = provider_cls(name="sql", domain=domain, config=config)
        with domain.domain_context():
            return provider.model_for(Coupon, CouponModel).__table__
    finally:
        domain.close()


@pytest.mark.parametrize(
    "provider_cls, uri",
    [(MssqlDatabase, MSSQL_URI), (MysqlDatabase, MYSQL_URI)],
    # The ids ``mssql`` and ``mysql`` match the markers that skip a test
    # without its server.
    ids=["sql-server", "my-sql"],
)
class TestARenamedKeyColumn:
    """The key-column check reads the traits the renaming column states."""

    def test_a_stated_length_is_accepted(self, provider_cls, uri):
        declared = Column("coupon_code", sa_types.String(50))

        column = coupon_table(declared, provider_cls, uri).c["coupon_code"]

        assert column.type.length == 50
        assert column.unique is True

    def test_a_column_that_states_it_is_not_unique_is_accepted(self, provider_cls, uri):
        declared = Column("coupon_code", unique=False)

        column = coupon_table(declared, provider_cls, uri).c["coupon_code"]

        assert column.unique is False

    def test_a_column_that_states_neither_is_refused(self, provider_cls, uri):
        with pytest.raises(IncorrectUsageError) as exc:
            coupon_table(Column("coupon_code"), provider_cls, uri)

        assert "Field 'code' on 'Coupon'" in str(exc.value)
        assert "max_length" in str(exc.value)


def test_a_stated_not_null_list_column_stores_none_as_json_null():
    class Basket(Aggregate):
        items: list[Any] = field(default_factory=list)

    class BasketModel(DatabaseModel, part_of=Basket, database_type="mysql"):
        items = Column("item_list", nullable=False)

    domain = index_domain(Basket, [BasketModel])
    try:
        provider = MysqlDatabase(
            name="sql",
            domain=domain,
            config={"provider": "mysql", "database_uri": MYSQL_URI},
        )
        with domain.domain_context():
            column = provider.model_for(Basket, BasketModel).__table__.c["item_list"]
    finally:
        domain.close()

    assert column.nullable is False
    assert column.type.none_as_null is False


class Profile(Aggregate):
    tags: list[Any] | None = field()
    settings: dict[str, Any] | None = field()


@pytest.mark.parametrize(
    "provider_cls, uri, dialect, binds_sql_null",
    [
        (MssqlDatabase, MSSQL_URI, mssql_dialect.dialect(), True),
        (MysqlDatabase, MYSQL_URI, mysql_dialect.dialect(), False),
        (PostgresqlDatabase, POSTGRES_URI, postgresql_dialect.dialect(), False),
        (SqliteDatabase, "sqlite:///:memory:", sqlite_dialect.dialect(), False),
    ],
    # These ids match no marker name, so no test is skipped without its server.
    ids=["sql-server", "my-sql", "postgres-ql", "sq-lite"],
)
@pytest.mark.parametrize("name", ["tags", "settings"])
def test_none_in_a_required_list_or_dict_is_sql_null_only_on_sql_server(
    provider_cls, uri, dialect, binds_sql_null, name
):
    column = table_for(Profile, provider_cls, uri).c[name]
    bind = column.type.dialect_impl(dialect).bind_processor(dialect)

    assert column.nullable is False
    assert (bind(None) is None) is binds_sql_null


class Contact(
    Aggregate,
    indexes=[
        Index("name", include=("city",), where=Q(name="Kit"), name="ix_name"),
    ],
):
    name: str | None = field(max_length=50, default=None)
    city: str | None = field(max_length=50, default=None)


@pytest.mark.parametrize("column_form", [Column, mapped_column])
@pytest.mark.parametrize(
    "provider_cls, uri, expected",
    [
        (
            MssqlDatabase,
            MSSQL_URI,
            {
                "ix_name": "(full_name) INCLUDE (town)",
                "ix_name_nl": "(_nl_full_name, full_name) INCLUDE (town)",
            },
        ),
        (
            MysqlDatabase,
            MYSQL_URI,
            {
                "ix_name": "(full_name)",
                "ix_name_nl": (
                    "((CASE WHEN (full_name IS NULL) THEN 1 ELSE 0 END), full_name)"
                ),
            },
        ),
        (
            SqliteDatabase,
            "sqlite:///:memory:",
            {
                "ix_name": "(full_name) WHERE full_name = 'Kit'",
                "ix_name_nl": (
                    "(CASE WHEN (full_name IS NULL) THEN 1 ELSE 0 END, full_name) "
                    "WHERE full_name = 'Kit'"
                ),
            },
        ),
        (
            PostgresqlDatabase,
            POSTGRES_URI,
            {"ix_name": "(full_name) INCLUDE (town) WHERE full_name = 'Kit'"},
        ),
    ],
    # These ids match no marker name, so no test is skipped without its server.
    ids=["sql-server", "my-sql", "sq-lite", "postgres-ql"],
)
def test_an_index_names_each_renamed_column_by_its_stored_name(
    provider_cls, uri, expected, column_form
):
    class ContactModel(
        DatabaseModel, part_of=Contact, database_type=provider_cls.database_type
    ):
        name = column_form("full_name")
        city = column_form("town")

    config = {"provider": provider_cls.database_type, "database_uri": uri}
    if provider_cls is MssqlDatabase:
        config["module"] = stub_dbapi()
    domain = index_domain(Contact, [ContactModel])
    try:
        provider = provider_cls(name="sql", domain=domain, config=config)
        with domain.domain_context():
            table = provider.model_for(Contact, ContactModel).__table__
            offline = render_index_ddl(Contact, provider_cls.database_type)
        built = {
            index.name: str(
                CreateIndex(index).compile(dialect=provider._engine.dialect)
            )
            for index in table.indexes
        }
    finally:
        domain.close()

    assert built.keys() == expected.keys()
    for name, columns in expected.items():
        assert built[name].endswith(f"contact {columns}")
    assert offline == [f"CREATE INDEX ix_name ON contact {expected['ix_name']}"]
