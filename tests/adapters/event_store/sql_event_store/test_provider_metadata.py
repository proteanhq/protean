"""A shared SQL event store's tables in the ``default`` provider's ``metadata``."""

import sys
import threading
import warnings
from pathlib import Path

import pytest
from sqlalchemy import inspect, text
from sqlalchemy.exc import SAWarning

from protean import Domain
from protean.adapters.database.sqlalchemy import SADatabase
from protean.adapters.event_store.sql.store import SqlEventStore
from protean.core.aggregate import BaseAggregate
from protean.exceptions import ConfigurationError
from protean.fields import String
from tests.shared import POSTGRES_URI, provider_adapter

from .conftest import (
    PG_SCHEMA,
    _create_pg_schema,
    _drop_pg_schema,
    describe_schema,
    shared_database,
    sqlite_uri,
)

STORE_TABLES = {"messages", "snapshots"}
OWN_SCHEMA = f"{PG_SCHEMA}_own"


class Account(BaseAggregate):
    name: String()


def _table_names(provider: SADatabase) -> set[str]:
    return {table.name for table in provider.metadata.tables.values()}


def _database_tables(provider: SADatabase) -> set[str]:
    schema = provider._metadata.schema
    return set(inspect(provider._engine).get_table_names(schema=schema))


@pytest.fixture
def make_domain(backend: str, tmp_path: Path):
    """Build and initialize a domain with ``Account`` and the sql event store.

    ``database`` replaces the ``default`` database config, and ``event_store``
    the event store config. The domain's context stays active until the test
    ends.
    """
    domains: list[Domain] = []
    contexts = []

    def make(database=None, event_store=None) -> Domain:
        if backend == "postgresql":
            _create_pg_schema()
        domain = Domain(name=f"ProviderMetadata{len(domains)}")
        domain.config["databases"]["default"] = database or shared_database(
            backend, tmp_path
        )
        domain.config["event_store"] = event_store or {"provider": "sql"}
        domain.register(Account)
        domain.init(traverse=False)
        context = domain.domain_context()
        context.push()
        contexts.append(context)
        domains.append(domain)
        return domain

    yield make

    for context in reversed(contexts):
        context.pop()
    for domain in domains:
        domain.event_store._require_adapter().close()
        provider_adapter(domain, "default").close()
    if domains and backend == "postgresql":
        _drop_pg_schema()


@pytest.mark.no_test_domain
@pytest.mark.parametrize(
    "backend",
    [
        pytest.param("sqlite", marks=pytest.mark.sqlite),
        pytest.param("postgresql", marks=pytest.mark.postgresql),
    ],
)
class TestSharedStore:
    def test_metadata_holds_the_store_tables_beside_the_element_table(
        self, make_domain
    ):
        provider = provider_adapter(make_domain(), "default")

        assert _table_names(provider) == {"account"} | STORE_TABLES

    def test_drop_then_read_holds_the_store_tables_again(self, make_domain):
        domain = make_domain()
        provider = provider_adapter(domain, "default")
        domain.setup_database()
        assert _database_tables(provider) == {"account"} | STORE_TABLES

        domain.drop_database()

        assert _database_tables(provider) == set()
        assert _table_names(provider) == {"account"} | STORE_TABLES

    def test_data_reset_after_drop_raises_nothing(self, make_domain):
        domain = make_domain()
        provider = provider_adapter(domain, "default")
        domain.setup_database()
        domain.drop_database()

        provider.clear()

    def test_clear_after_a_metadata_read_keeps_the_stored_events(self, make_domain):
        domain = make_domain()
        store = domain.event_store._require_adapter()
        provider = provider_adapter(domain, "default")
        domain.setup_database()
        store.write_message("account-1", "Opened", {"name": "A"})
        assert _table_names(provider) >= STORE_TABLES

        provider.clear()

        assert len(store.get_stream_messages("account-1")) == 1

    def test_store_tables_take_the_provider_schema(self, make_domain):
        provider = provider_adapter(make_domain(), "default")

        tables = [
            table
            for table in provider.metadata.tables.values()
            if table.name in STORE_TABLES
        ]

        assert {table.name for table in tables} == STORE_TABLES
        assert {table.schema for table in tables} == {provider._metadata.schema}

    def test_two_reads_emit_no_sawarning(self, make_domain):
        provider = provider_adapter(make_domain(), "default")
        # The first read builds the element's model class, which can warn
        # about a model of the same name that another test built.
        first = _table_names(provider)

        with warnings.catch_warnings():
            warnings.simplefilter("error", SAWarning)
            second = _table_names(provider)

        assert first == second == {"account"} | STORE_TABLES

    def test_setup_drop_setup_creates_drops_and_creates_the_store_tables(
        self, make_domain
    ):
        domain = make_domain()
        provider = provider_adapter(domain, "default")

        domain.setup_database()
        assert _database_tables(provider) >= STORE_TABLES
        domain.drop_database()
        assert _database_tables(provider) == set()
        domain.setup_database()

        assert _database_tables(provider) >= STORE_TABLES

    def test_the_copies_build_the_tables_the_store_builds(
        self, make_domain, backend, tmp_path
    ):
        domain = make_domain()
        provider = provider_adapter(domain, "default")
        domain.setup_database()
        if backend == "sqlite":
            own_config = {"provider": "sql", "database_uri": sqlite_uri(tmp_path)}
        else:
            own_config = {
                "provider": "sql",
                "database_uri": POSTGRES_URI,
                "schema": OWN_SCHEMA,
            }
        own = SqlEventStore("own", domain, own_config)
        try:
            if backend == "postgresql":
                with own.get_connection().begin() as conn:
                    conn.execute(text(f'CREATE SCHEMA IF NOT EXISTS "{OWN_SCHEMA}"'))
            own.create_schema()

            shared = describe_schema(provider._engine, provider._metadata.schema)
            expected = describe_schema(own.get_connection(), own_config.get("schema"))
        finally:
            if backend == "postgresql":
                with own.get_connection().begin() as conn:
                    conn.execute(text(f'DROP SCHEMA IF EXISTS "{OWN_SCHEMA}" CASCADE'))
            own.close()

        assert set(expected["tables"]) == STORE_TABLES
        assert {name: shared["tables"][name] for name in STORE_TABLES} == expected[
            "tables"
        ]
        assert shared["sequences"] == expected["sequences"]

    def test_concurrent_reads_after_a_clear_raise_nothing(self, make_domain):
        domain = make_domain()
        provider = provider_adapter(domain, "default")
        errors: list[Exception] = []

        def read(barrier: threading.Barrier) -> None:
            with domain.domain_context():
                barrier.wait()
                try:
                    provider.metadata
                except Exception as exc:
                    errors.append(exc)

        # The first read builds the element's repository, which is not under
        # test here.
        _table_names(provider)
        # A short switch interval makes two reads meet between the check for
        # a table and its copy.
        interval = sys.getswitchinterval()
        sys.setswitchinterval(1e-6)
        try:
            for _ in range(20):
                provider._metadata.clear()
                barrier = threading.Barrier(8)
                threads = [
                    threading.Thread(target=read, args=(barrier,)) for _ in range(8)
                ]
                for thread in threads:
                    thread.start()
                for thread in threads:
                    thread.join()
        finally:
            sys.setswitchinterval(interval)

        assert errors == []
        assert _table_names(provider) == {"account"} | STORE_TABLES

    def test_store_reads_and_writes_after_drop_and_setup(self, make_domain):
        domain = make_domain()
        store = domain.event_store._require_adapter()
        domain.setup_database()
        domain.drop_database()
        domain.setup_database()

        store.write_message("account-1", "Opened", {"name": "A"})

        messages = store.get_stream_messages("account-1")
        assert [m["data"] for m in messages] == [{"name": "A"}]


@pytest.mark.postgresql
@pytest.mark.no_test_domain
def test_store_tables_take_a_custom_schema():
    domain = Domain(name="ProviderMetadataCustomSchema")
    domain.config["databases"]["default"] = {
        "provider": "postgresql",
        "database_uri": POSTGRES_URI,
        "schema": "custom",
    }
    domain.config["event_store"] = {"provider": "sql"}
    domain.register(Account)
    domain.init(traverse=False)

    with domain.domain_context():
        provider = provider_adapter(domain, "default")
        try:
            tables = {
                table.name: table.schema
                for table in provider.metadata.tables.values()
                if table.name in STORE_TABLES
            }

            assert tables == {"messages": "custom", "snapshots": "custom"}
        finally:
            domain.event_store._require_adapter().close()
            provider.close()


@pytest.mark.no_test_domain
@pytest.mark.parametrize(
    "backend",
    [
        pytest.param("sqlite", marks=pytest.mark.sqlite),
        pytest.param("postgresql", marks=pytest.mark.postgresql),
    ],
)
def test_store_on_its_own_database_adds_no_table(make_domain, backend, tmp_path):
    if backend == "sqlite":
        store_config = {"provider": "sql", "database_uri": sqlite_uri(tmp_path)}
    else:
        store_config = {
            "provider": "sql",
            "database_uri": POSTGRES_URI,
            "schema": PG_SCHEMA,
        }
    provider = provider_adapter(make_domain(event_store=store_config), "default")

    assert provider._table_sources == []
    assert _table_names(provider) == {"account"}


@pytest.mark.sqlite
@pytest.mark.no_test_domain
def test_store_beside_a_memory_default_database_writes_and_reads(tmp_path):
    domain = Domain(name="MemoryDefault")
    domain.config["event_store"] = {
        "provider": "sql",
        "database_uri": sqlite_uri(tmp_path),
    }
    domain.init(traverse=False)
    store = domain.event_store._require_adapter()

    try:
        with domain.domain_context():
            domain.setup_database()
            store.write_message("account-1", "Opened", {"name": "A"})

            messages = store.get_stream_messages("account-1")
        assert [m["data"] for m in messages] == [{"name": "A"}]
    finally:
        store.close()


@pytest.mark.no_test_domain
@pytest.mark.parametrize(
    "backend",
    [
        pytest.param("sqlite", marks=pytest.mark.sqlite),
        pytest.param("postgresql", marks=pytest.mark.postgresql),
    ],
)
def test_an_element_table_named_like_a_store_table_raises(backend, tmp_path):
    class Message(BaseAggregate):
        body: String()

    domain = Domain(name="ProviderMetadataClash")
    domain.config["databases"]["default"] = shared_database(backend, tmp_path)
    domain.config["event_store"] = {"provider": "sql"}
    domain.register(Message, schema_name="messages")
    domain.init(traverse=False)

    with domain.domain_context():
        provider = provider_adapter(domain, "default")
        try:
            with pytest.raises(ConfigurationError) as exc_info:
                provider.metadata
        finally:
            domain.event_store._require_adapter().close()
            provider.close()

    message = str(exc_info.value)
    assert "element table named" in message
    assert "messages" in message
    assert "`schema_name`" in message


@pytest.mark.sqlite
@pytest.mark.no_test_domain
class TestAddTableSource:
    @pytest.fixture
    def domain(self, tmp_path):
        domain = Domain(name="TableSources")
        domain.config["databases"]["default"] = shared_database("sqlite", tmp_path)
        domain.config["event_store"] = {"provider": "sql"}
        domain.init(traverse=False)
        with domain.domain_context():
            yield domain
        domain.event_store._require_adapter().close()
        provider_adapter(domain, "default").close()

    def test_adding_the_same_source_twice_keeps_one(self, domain):
        provider = provider_adapter(domain, "default")
        store = domain.event_store._require_adapter()

        provider._add_table_source(store._tables)

        assert provider._table_sources == [store._tables]

    def test_a_second_store_adds_a_second_source(self, domain):
        provider = provider_adapter(domain, "default")
        first = domain.event_store._require_adapter()
        second = type(first)("second", domain, {"provider": "sql"})

        assert provider._table_sources == [first._tables, second._tables]
        # Both stores copy tables with the same keys, so the second adds none.
        assert _table_names(provider) == STORE_TABLES
