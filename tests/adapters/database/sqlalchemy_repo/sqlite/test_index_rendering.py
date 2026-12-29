import logging
from uuid import UUID

import pytest
from sqlalchemy import inspect, text

from protean import Aggregate, DatabaseModel, Index, Q
from protean.adapters.database.sqlalchemy import (
    _SA_DIALECT_FACTORIES,
    _merge_table_args,
    render_index_ddl,
)
from protean.core.index import RENDERED_INDEX_DIALECTS
from protean.exceptions import IncorrectUsageError
from protean.fields import field
from tests.shared import provider_adapter

JOB_INDEXES = [
    Index(
        "status",
        "priority",
        desc=("priority",),
        where=Q(status__in=["pending", "failed"]),
        name="ix_job_active",
    ),
    Index("message_id", unique=True),
    Index("correlation_id"),
]


class IndexedJob(Aggregate, indexes=JOB_INDEXES):
    status: str = field(max_length=32, default="pending")
    priority: int = 0
    message_id: str | None = field(max_length=64, default=None)
    correlation_id: str | None = field(max_length=64, default=None)


class IndexedJobWithCoveringIndex(
    Aggregate, indexes=[Index("status", include=("priority",), name="ix_cover")]
):
    status: str = field(max_length=32, default="pending")
    priority: int = 0
    message_id: str | None = field(max_length=64, default=None)
    correlation_id: str | None = field(max_length=64, default=None)


class IndexedJobWithPartialIndex(
    Aggregate, indexes=[Index("status", where=Q(status="pending"), name="ix_part")]
):
    status: str = field(max_length=32, default="pending")
    priority: int = 0
    message_id: str | None = field(max_length=64, default=None)
    correlation_id: str | None = field(max_length=64, default=None)


class IndexedJobWithRawIndex(Aggregate):
    status: str = field(max_length=32, default="pending")
    priority: int = 0
    message_id: str | None = field(max_length=64, default=None)
    correlation_id: str | None = field(max_length=64, default=None)


class IndexedJobWithRawIndexModel(
    DatabaseModel,
    part_of=IndexedJobWithRawIndex,
    schema_name="indexed_job",
    indexes=[Index.from_sql("postgresql", "CREATE INDEX gx ON indexed_job (status)")],
):
    pass


class IndexedJobWithAnEntryThatIsNotAnIndex(
    Aggregate,
    indexes=[Index("status", name="ix_status"), "status"],
):
    status: str = field(max_length=32, default="pending")
    priority: int = 0
    message_id: str | None = field(max_length=64, default=None)
    correlation_id: str | None = field(max_length=64, default=None)


def indexed_job_where(predicate) -> type:
    class IndexedJob(Aggregate, indexes=[Index("status", where=predicate)]):
        status: str = field(max_length=32, default="pending")
        priority: int = 0
        message_id: str | None = field(max_length=64, default=None)
        correlation_id: str | None = field(max_length=64, default=None)

    return IndexedJob


class Plain(Aggregate):
    name: str | None = field(max_length=32, default=None)


@pytest.fixture
def indexed_domain(test_domain):
    test_domain.register(IndexedJob)
    test_domain.init(traverse=False)
    # Reading the DAO registers the table in the provider metadata, which has to
    # happen before create_all().
    test_domain.repository_for(IndexedJob)._dao
    provider = provider_adapter(test_domain, "default")
    provider._metadata.create_all(provider._engine)
    yield test_domain


@pytest.mark.sqlite
class TestIndexCreation:
    def test_indexes_created_in_database(self, indexed_domain):
        provider = provider_adapter(indexed_domain, "default")
        indexed_domain.repository_for(IndexedJob)._dao  # Registers the table.
        insp = inspect(provider._engine)
        names = {i["name"] for i in insp.get_indexes("indexed_job")}
        assert {
            "ix_job_active",
            "ix_indexed_job_correlation_id",
            "uq_indexed_job_message_id",
        } <= names

    def test_unique_flag_emitted(self, indexed_domain):
        provider = provider_adapter(indexed_domain, "default")
        insp = inspect(provider._engine)
        by_name = {i["name"]: i for i in insp.get_indexes("indexed_job")}
        assert by_name["uq_indexed_job_message_id"]["unique"] == 1


@pytest.mark.sqlite
class TestRenderIndexDDL:
    def test_sqlite_emits_partial_and_desc(self, test_domain):
        test_domain.register(IndexedJob)
        test_domain.init(traverse=False)
        ddl = "\n".join(render_index_ddl(IndexedJob, "sqlite"))
        assert "priority DESC" in ddl
        assert "WHERE status IN ('pending', 'failed')" in ddl
        assert "CREATE UNIQUE INDEX uq_indexed_job_message_id" in ddl

    def test_postgresql_emits_partial_and_include(self, test_domain):
        test_domain.register(IndexedJobWithCoveringIndex)
        test_domain.init(traverse=False)
        ddl = "\n".join(render_index_ddl(IndexedJobWithCoveringIndex, "postgresql"))
        assert "INCLUDE (priority)" in ddl

    def test_mssql_falls_back_for_partial(self, test_domain, caplog):
        test_domain.register(IndexedJobWithPartialIndex)
        test_domain.init(traverse=False)
        with caplog.at_level(logging.WARNING):
            ddl = "\n".join(render_index_ddl(IndexedJobWithPartialIndex, "mssql"))
        assert "WHERE" not in ddl
        assert "ix_part" in ddl
        assert any("does not support" in r.message for r in caplog.records)

    def test_raw_index_only_for_matching_dialect(self, test_domain):
        test_domain.register(IndexedJobWithRawIndex)
        test_domain.register(IndexedJobWithRawIndexModel)
        test_domain.init(traverse=False)
        assert render_index_ddl(IndexedJobWithRawIndex, "postgresql") == [
            "CREATE INDEX gx ON indexed_job (status)"
        ]
        assert render_index_ddl(IndexedJobWithRawIndex, "sqlite") == []

    def test_an_entry_that_is_not_an_index_renders_nothing(self, test_domain):
        """``domain.init()`` rejects such an entry, so the test renders before ``init()``."""
        test_domain.register(IndexedJobWithAnEntryThatIsNotAnIndex)

        table = "indexed_job_with_an_entry_that_is_not_an_index"
        assert render_index_ddl(IndexedJobWithAnEntryThatIsNotAnIndex, "sqlite") == [
            f"CREATE INDEX ix_status ON {table} (status)"
        ]

    def test_no_indexes_returns_empty(self, test_domain):
        test_domain.register(Plain)
        test_domain.init(traverse=False)
        assert render_index_ddl(Plain, "postgresql") == []


class TestRenderUnknownDialect:
    """No compiler exists for a dialect outside ``RENDERED_INDEX_DIALECTS``.

    Compiling with another dialect's compiler would write that dialect's DDL under
    the requested name, so the renderer raises.
    """

    def test_unknown_dialect_raises(self, test_domain):
        test_domain.register(IndexedJob)
        test_domain.init(traverse=False)

        with pytest.raises(IncorrectUsageError) as exc:
            render_index_ddl(IndexedJob, "oracle")

        assert "Unknown index DDL dialect 'oracle'" in str(exc.value)

    def test_unknown_dialect_raises_before_the_no_indexes_shortcut(self, test_domain):
        # The check runs ahead of the empty-declarations early return, so an
        # element with no indexes reports the bad dialect rather than [].
        test_domain.register(Plain)
        test_domain.init(traverse=False)

        with pytest.raises(IncorrectUsageError):
            render_index_ddl(Plain, "oracle")

    def test_factory_map_covers_every_rendered_dialect(self):
        # ``render_index_ddl`` looks up the factory map with any name that the core
        # constant accepts. A dialect added to only one of the two raises KeyError
        # at render time.
        assert set(_SA_DIALECT_FACTORIES) == set(RENDERED_INDEX_DIALECTS)


class TestMergeTableArgs:
    """`__table_args__` may be a dict or a tuple that ends in a dict of table kwargs.

    The trailing dict has to stay last when indexes are appended.
    """

    def test_empty_returns_indexes(self):
        assert _merge_table_args(None, ["i1", "i2"]) == ("i1", "i2")

    def test_dict_kept_last(self):
        opts = {"schema": "reporting"}
        assert _merge_table_args(opts, ["i1"]) == ("i1", opts)

    def test_tuple_ending_in_dict_keeps_dict_last(self):
        opts = {"schema": "reporting"}
        assert _merge_table_args(("existing", opts), ["i1"]) == (
            "existing",
            "i1",
            opts,
        )

    def test_plain_tuple_appends(self):
        assert _merge_table_args(("existing",), ["i1"]) == ("existing", "i1")

    def test_table_kwargs_merge_into_the_trailing_dict(self):
        """The MySQL provider passes charset and collation this way."""
        extra = {"mysql_charset": "utf8mb4"}

        assert _merge_table_args(None, [], extra) == (extra,)
        assert _merge_table_args(None, ["i1"], extra) == ("i1", extra)
        assert _merge_table_args(("existing",), ["i1"], extra) == (
            "existing",
            "i1",
            extra,
        )

    def test_the_provider_s_charset_and_collation_win(self):
        """The provider overrides only the charset and collation in a model's kwargs.

        The pair has to agree. Suppose a model sets only `mysql_charset`. It would
        then get the provider's collation over a different character set, and MySQL
        rejects that pair with error 1253. If a model set both, it would drop the
        case-sensitive collation. Every string lookup depends on that collation.
        """
        declared = {"mysql_charset": "latin1", "schema": "reporting"}
        extra = {"mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_bin"}
        merged = {
            "mysql_charset": "utf8mb4",
            "mysql_collate": "utf8mb4_bin",
            "schema": "reporting",
        }

        assert _merge_table_args(declared, ["i1"], extra) == ("i1", merged)
        assert _merge_table_args(("existing", declared), [], extra) == (
            "existing",
            merged,
        )


@pytest.mark.sqlite
class TestPartialIndexPredicate:
    """The ``where=`` predicate reuses ``Q``."""

    def _ddl(self, test_domain, predicate):
        job_cls = indexed_job_where(predicate)
        test_domain.register(job_cls)
        test_domain.init(traverse=False)
        return "\n".join(render_index_ddl(job_cls, "sqlite"))

    def test_or_predicate(self, test_domain):
        ddl = self._ddl(test_domain, Q(status="active") | Q(status="pending"))
        assert "WHERE status = 'active' OR status = 'pending'" in ddl

    def test_negated_predicate(self, test_domain):
        ddl = self._ddl(test_domain, ~Q(status="done"))
        assert "WHERE status != 'done'" in ddl

    def test_comparison_lookup(self, test_domain):
        ddl = self._ddl(test_domain, Q(priority__gte=5))
        assert "WHERE priority >= 5" in ddl

    def test_a_uuid_on_a_string_column_renders_as_its_string(self, test_domain):
        ddl = self._ddl(test_domain, Q(status__in=[UUID(int=1)]))
        assert f"WHERE status IN ('{UUID(int=1)}')" in ddl

    def test_isnull_lookup(self, test_domain):
        ddl = self._ddl(test_domain, Q(message_id__isnull=True))
        assert "message_id IS NULL" in ddl

    def test_unsupported_lookup_raises(self, test_domain):
        from protean.exceptions import IncorrectUsageError

        job_cls = indexed_job_where(Q(status__icontains="x"))
        test_domain.register(job_cls)
        test_domain.init(traverse=False)
        with pytest.raises(
            IncorrectUsageError, match="not supported in a partial-index"
        ):
            render_index_ddl(job_cls, "sqlite")

    def test_sqlite_include_falls_back(self, test_domain, caplog):
        test_domain.register(IndexedJobWithCoveringIndex)
        test_domain.init(traverse=False)
        with caplog.at_level(logging.WARNING):
            ddl = "\n".join(render_index_ddl(IndexedJobWithCoveringIndex, "sqlite"))
        assert "INCLUDE" not in ddl
        assert any("does not support" in r.message for r in caplog.records)


class Customer(Aggregate, indexes=[Index("email")]):
    email: str | None = field(max_length=100, default=None)


class CustomerModel(DatabaseModel, part_of=Customer, schema_name="crm_customers"):
    pass


class PostgresqlCustomerModel(
    DatabaseModel,
    part_of=Customer,
    schema_name="crm_customers",
    database_type="postgresql",
):
    pass


@pytest.mark.sqlite
class TestRenderUsesTheDatabaseModelTable:
    def test_the_model_schema_name_names_the_table_and_index(self, test_domain):
        test_domain.register(Customer)
        test_domain.register(CustomerModel)
        test_domain.init(traverse=False)

        assert render_index_ddl(Customer, "sqlite") == [
            "CREATE INDEX ix_crm_customers_email ON crm_customers (email)"
        ]

    def test_the_live_index_matches_the_rendered_one(self, test_domain):
        test_domain.register(Customer)
        test_domain.register(CustomerModel)
        test_domain.init(traverse=False)
        [statement] = render_index_ddl(Customer, "sqlite")
        rendered_name = statement.split()[2]
        dao = test_domain.repository_for(Customer)._dao
        provider = provider_adapter(test_domain, "default")
        provider.create_schema()
        try:
            assert dao.has_table() is True
            tables = inspect(provider._engine).get_table_names()
            indexes = inspect(provider._engine).get_indexes("crm_customers")
        finally:
            provider.drop_schema()

        assert [index["name"] for index in indexes] == [rendered_name]
        assert "crm_customers" in tables
        assert "customer" not in tables

    def test_an_aggregate_with_no_model_renders_against_its_own_name(self, test_domain):
        test_domain.register(Customer)
        test_domain.init(traverse=False)

        assert render_index_ddl(Customer, "sqlite") == [
            "CREATE INDEX ix_customer_email ON customer (email)"
        ]

    def test_a_model_for_another_database_type_is_ignored(self, test_domain):
        test_domain.register(Customer)
        test_domain.register(PostgresqlCustomerModel)
        test_domain.init(traverse=False)

        assert render_index_ddl(Customer, "sqlite") == [
            "CREATE INDEX ix_customer_email ON customer (email)"
        ]
        assert render_index_ddl(Customer, "postgresql") == [
            "CREATE INDEX ix_crm_customers_email ON crm_customers (email)"
        ]


class SqliteCustomerModelWithRawIndex(
    DatabaseModel,
    part_of=Customer,
    schema_name="customers",
    database_type="sqlite",
    indexes=[
        Index.from_sql(
            "sqlite",
            "CREATE INDEX ix_customers_email_lower ON customers (lower(email))",
        )
    ],
):
    pass


class CustomerModelWithPostgresqlRawIndex(
    DatabaseModel,
    part_of=Customer,
    schema_name="customers",
    indexes=[
        Index.from_sql(
            "postgresql",
            "CREATE INDEX ix_customers_gin ON customers USING gin (email)",
        )
    ],
):
    pass


# A model for another database type leaves SQLite to generate its own model,
# which takes neither this model's table name nor its raw index.
class PostgresqlCustomerModelWithRawIndex(
    DatabaseModel,
    part_of=Customer,
    schema_name="customers",
    database_type="postgresql",
    indexes=[
        Index.from_sql(
            "postgresql",
            "CREATE INDEX ix_customers_gin ON customers USING gin (email)",
        )
    ],
):
    pass


@pytest.mark.sqlite
class TestCreateSchemaAppliesModelRawIndexes:
    """``create_schema()`` applies the raw SQL indexes of a user-declared model."""

    def _live_index_names(self, test_domain, table):
        dao = test_domain.repository_for(Customer)._dao
        provider = provider_adapter(test_domain, "default")
        provider.create_schema()
        try:
            assert dao.has_table() is True
            # ``inspect().get_indexes()`` skips expression indexes on SQLite.
            with provider._engine.connect() as conn:
                rows = conn.execute(
                    text(
                        "SELECT name FROM sqlite_master WHERE type = 'index' "
                        "AND tbl_name = :table AND sql IS NOT NULL"
                    ),
                    {"table": table},
                )
                return sorted(row[0] for row in rows)
        finally:
            provider.drop_schema()

    def test_a_sqlite_model_s_raw_index_is_created(self, test_domain):
        test_domain.register(Customer)
        test_domain.register(SqliteCustomerModelWithRawIndex)
        test_domain.init(traverse=False)

        assert self._live_index_names(test_domain, "customers") == [
            "ix_customers_email",
            "ix_customers_email_lower",
            "ix_customers_email_nl",
        ]

    def test_a_raw_index_for_another_dialect_is_not_created(self, test_domain):
        test_domain.register(Customer)
        test_domain.register(CustomerModelWithPostgresqlRawIndex)
        test_domain.init(traverse=False)

        assert self._live_index_names(test_domain, "customers") == [
            "ix_customers_email",
            "ix_customers_email_nl",
        ]

    def test_a_generated_model_creates_only_portable_indexes(self, test_domain):
        test_domain.register(Customer)
        test_domain.register(PostgresqlCustomerModelWithRawIndex)
        test_domain.init(traverse=False)

        assert self._live_index_names(test_domain, "customer") == [
            "ix_customer_email",
            "ix_customer_email_nl",
        ]
