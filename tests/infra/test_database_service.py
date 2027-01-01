import pathlib
import sys
from enum import Enum

import pytest

from protean import Aggregate
from protean.adapters.database.memory import (
    MemoryDatabase,
    MemoryModel,
    MemorySession,
)
from protean.core.unit_of_work import UnitOfWork
from protean.domain import Domain
from protean.exceptions import ConfigurationError, NotSupportedError
from protean.infra.database import Database
from protean.infra.registry import databases as database_registry
from protean.integrations.pytest.query_assertions import (
    _sqlalchemy_engine,
    assert_query_count,
)
from protean.port.database import (
    DatabaseCapabilities,
    DatabaseHealth,
    DatabasePort,
    RawQueryDatabasePort,
)


class Note(Aggregate):
    text: str | None = None


class PlainAdapter(DatabasePort):
    """An adapter that subclasses no capability sub-protocol.

    Only the capability check runs, so each member raises.
    """

    flags = DatabaseCapabilities.BASIC_STORAGE
    database_model_class = MemoryModel

    @property
    def capabilities(self):
        return self.flags

    def _unused(self, *args):
        raise NotImplementedError

    get_session = new_session = commit = rollback = _unused
    get_connection = ping = health = clear = _unused
    dao_for = model_for = get_lookup = _unused
    get_lookups = classmethod(_unused)


class FlushOnlyAdapter(PlainAdapter):
    """Stores rows in a memory database and records each ``flush``."""

    database_type = "memory"

    def __init__(self, name, domain, config):
        self.name = name
        self.domain = domain
        self.config = config
        self.flushed = []
        memory = MemoryDatabase(name, domain, config)
        self.get_session = memory.get_session
        self.commit = memory.commit
        self.rollback = memory.rollback
        self.clear = memory.clear
        self.dao_for = memory.dao_for
        self.model_for = memory.model_for
        self.get_lookup = memory.get_lookup

    def flush(self, session):
        self.flushed.append(session)


class RawFlagAdapter(PlainAdapter):
    """Declares ``RAW_QUERIES`` without subclassing ``RawQueryDatabasePort``."""

    flags = DatabaseCapabilities.BASIC_STORAGE | DatabaseCapabilities.RAW_QUERIES

    def __init__(self, name, domain, config):
        self.name = name
        self.domain = domain
        self.config = config

    get_lookups = MemoryDatabase.get_lookups


def _memory_adapter(domain, config=None):
    return MemoryDatabase("default", domain, config or {"provider": "memory"})


@pytest.fixture
def sqlite_domain():
    domain = Domain(name="Database-Service-SQLite")
    domain.config["databases"]["default"] = {
        "provider": "sqlite",
        "database_uri": "sqlite:///:memory:",
    }
    domain.register(Note)
    domain.init(traverse=False)
    try:
        with domain.domain_context():
            yield domain
    finally:
        domain.close()


class TestTheDomainReturnsServices:
    def test_each_entry_is_a_service_around_its_adapter(self, test_domain):
        database = test_domain.databases["default"]

        assert type(database) is Database
        assert database.name == "default"
        assert database.config is database._adapter.config
        assert type(database._adapter) is database_registry.get(
            database.config["provider"]
        )
        assert database.capabilities == database._adapter.capabilities


class TestCapabilityPortCheck:
    @pytest.mark.parametrize(
        ("flag", "port"),
        [
            (DatabaseCapabilities.RAW_QUERIES, "RawQueryDatabasePort"),
            (DatabaseCapabilities.SCHEMA_MIGRATIONS, "SchemaMigrationDatabasePort"),
        ],
    )
    def test_a_flag_without_its_port_is_refused(self, test_domain, flag, port):
        class FlaggedAdapter(PlainAdapter):
            flags = DatabaseCapabilities.BASIC_STORAGE | flag

        adapter = FlaggedAdapter("default", test_domain, {})
        adapter.config = {}

        with pytest.raises(ConfigurationError) as exc:
            Database(test_domain, "default", adapter)

        assert str(exc.value) == (
            f"Provider 'default' declares DatabaseCapabilities.{flag.name}, "
            f"but FlaggedAdapter does not subclass {port}."
        )

    @pytest.mark.no_test_domain
    def test_domain_init_refuses_raw_queries_without_the_port(self, monkeypatch):
        monkeypatch.setitem(
            database_registry._paths,
            "raw_without_port",
            f"{__name__}.RawFlagAdapter",
        )
        domain = Domain(name="Raw-Without-Port")
        domain.config["databases"]["default"] = {"provider": "raw_without_port"}

        with pytest.raises(ConfigurationError) as exc:
            domain.init(traverse=False)

        assert str(exc.value) == (
            "Provider 'default' declares DatabaseCapabilities.RAW_QUERIES, "
            "but RawFlagAdapter does not subclass RawQueryDatabasePort."
        )

    def test_a_port_without_its_flag_is_accepted(self, test_domain):
        class NoRawMemoryDatabase(MemoryDatabase):
            capabilities = DatabaseCapabilities.BASIC_STORAGE

        adapter = NoRawMemoryDatabase("default", test_domain, {"provider": "memory"})

        assert RawQueryDatabasePort in type(adapter).__mro__
        assert Database(test_domain, "default", adapter)._adapter is adapter

    def test_an_adapter_without_extra_flags_is_accepted(self, test_domain):
        adapter = _memory_adapter(test_domain)

        assert Database(test_domain, "default", adapter)._adapter is adapter


class TestRawQueries:
    @pytest.mark.no_test_domain
    def test_raw_runs_on_an_adapter_that_declares_raw_queries(self, sqlite_domain):
        database = sqlite_domain.databases["default"]

        assert database.raw("SELECT 1 AS one").scalar() == 1

    def test_raw_is_refused_without_the_flag(self, test_domain):
        class NoRawMemoryDatabase(MemoryDatabase):
            capabilities = DatabaseCapabilities.BASIC_STORAGE

        database = Database(
            test_domain,
            "default",
            NoRawMemoryDatabase("default", test_domain, {"provider": "memory"}),
        )

        with pytest.raises(NotSupportedError) as exc:
            database.raw("{}")

        assert str(exc.value) == (
            "Provider 'default' (NoRawMemoryDatabase) does not support raw queries"
        )

    def test_a_raw_query_port_without_raw_cannot_be_built(self):
        class HalfAdapter(RawQueryDatabasePort):
            pass

        with pytest.raises(TypeError, match="raw"):
            HalfAdapter("default", None, {})


class TestSchemaMigrations:
    @pytest.mark.no_test_domain
    def test_metadata_holds_the_tables_of_a_sql_database(self, sqlite_domain):
        metadata = sqlite_domain.databases["default"].metadata

        assert "note" in metadata.tables

    @pytest.mark.no_test_domain
    def test_schema_migrator_comes_from_a_sql_database(self, sqlite_domain, tmp_path):
        migrator = sqlite_domain.databases["default"].schema_migrator(tmp_path)

        assert migrator is not None

    def test_metadata_is_refused_on_the_memory_database(self, test_domain):
        database = Database(test_domain, "default", _memory_adapter(test_domain))

        with pytest.raises(NotSupportedError, match="does not support schema metadata"):
            database.metadata

    def test_schema_migrator_is_refused_on_the_memory_database(self, test_domain):
        database = Database(test_domain, "default", _memory_adapter(test_domain))

        with pytest.raises(
            NotSupportedError, match="does not support schema migrations"
        ):
            database.schema_migrator(pathlib.Path("migrations"))


class TestManaged:
    def test_a_database_is_managed_by_default(self, test_domain):
        database = Database(test_domain, "default", _memory_adapter(test_domain))

        assert database._managed is True

    def test_managed_false_in_the_config_turns_it_off(self, test_domain):
        adapter = _memory_adapter(test_domain, {"provider": "memory", "managed": False})

        assert Database(test_domain, "default", adapter)._managed is False


class TestTheMapping:
    def test_a_service_stored_next_to_others_is_kept(self, test_domain):
        database = Database(test_domain, "extra", _memory_adapter(test_domain))

        test_domain.databases["extra"] = database

        assert test_domain.databases["extra"] is database
        assert "default" in test_domain.databases

    @pytest.mark.no_test_domain
    def test_a_domain_without_databases_builds_no_service(self):
        domain = Domain(name="No-Databases")
        domain.config["databases"] = {}

        domain.databases._initialize()

        assert len(domain.databases) == 0


@pytest.fixture
def domain_with_providers():
    """Return a factory for an uninitialized domain with the named memory providers."""
    domain = Domain(name="Database-Connections")

    def build(*names):
        domain.config["databases"] = {name: {"provider": "memory"} for name in names}
        return domain

    yield build
    domain.close()


@pytest.mark.no_test_domain
class TestGetConnection:
    def test_an_unknown_name_is_refused_when_provider_names_mix_types(
        self, domain_with_providers
    ):
        """Names of mixed types are listed in a ``ConfigurationError`` (#2769)."""
        domain = domain_with_providers("default", 1)

        with pytest.raises(ConfigurationError) as exc:
            domain.databases.get_connection("missing")

        assert str(exc.value) == (
            "No provider configured with name 'missing'. "
            "Configured providers: 1, default"
        )

    def test_an_unknown_name_lists_string_provider_names_in_order(
        self, domain_with_providers
    ):
        domain = domain_with_providers("zeta", "default", "alpha")

        with pytest.raises(ConfigurationError) as exc:
            domain.databases.get_connection("missing")

        assert str(exc.value) == (
            "No provider configured with name 'missing'. "
            "Configured providers: alpha, default, zeta"
        )

    def test_an_unknown_name_lists_a_string_enum_provider_name_by_its_value(
        self, domain_with_providers
    ):
        class ProviderName(str, Enum):  # noqa: UP042 - StrEnum changes str()
            REPORTING = "reporting"

        domain = domain_with_providers("default", ProviderName.REPORTING, 1)

        with pytest.raises(ConfigurationError) as exc:
            domain.databases.get_connection("missing")

        assert str(exc.value) == (
            "No provider configured with name 'missing'. "
            "Configured providers: 1, default, reporting"
        )

    def test_an_unknown_name_reports_no_configured_providers(
        self, domain_with_providers
    ):
        domain = domain_with_providers()

        with pytest.raises(ConfigurationError) as exc:
            domain.databases.get_connection("missing")

        assert str(exc.value) == (
            "No provider configured with name 'missing'. Configured providers: none"
        )

    @pytest.mark.parametrize("name", ["default", 1])
    def test_a_configured_provider_returns_its_native_connection(
        self, domain_with_providers, name
    ):
        domain = domain_with_providers("default", 1)

        connection = domain.databases.get_connection(name)

        assert isinstance(connection, MemorySession)
        assert connection._provider is domain.databases[name]._adapter


RESULT = object()

# Each service member, the adapter member it calls and the arguments it passes.
FORWARDED = [
    ("ping", "ping", ()),
    ("health", "health", ()),
    ("get_connection", "get_connection", ()),
    ("clear", "clear", ()),
    ("_get_session", "get_session", ()),
    ("_new_session", "new_session", ()),
    ("_flush", "flush", ("session",)),
    ("_flush_early", "flush_early", ("session",)),
    ("_commit", "commit", ("session",)),
    ("_rollback", "rollback", ("session",)),
    ("_create_schema", "create_schema", ()),
    ("_drop_schema", "drop_schema", ()),
    ("_close", "close", ()),
    ("_get_lookup", "get_lookup", ("exact",)),
    ("_dao_for", "dao_for", ("entity", "model")),
    ("_model_for", "model_for", ("entity", "model")),
]


class TestForwarding:
    @pytest.mark.parametrize(("member", "adapter_member", "args"), FORWARDED)
    def test_the_service_calls_the_adapter(
        self, test_domain, monkeypatch, member, adapter_member, args
    ):
        adapter = _memory_adapter(test_domain)
        calls = []

        def record(*received):
            calls.append(received)
            return RESULT

        monkeypatch.setattr(adapter, adapter_member, record)
        database = Database(test_domain, "default", adapter)

        result = getattr(database, member)(*args)

        assert calls == [args]
        assert result is (RESULT if member not in _RETURNS_NONE else None)

    def test_an_early_flush_runs_the_flush_of_an_adapter_that_implements_only_flush(
        self, test_domain
    ):
        test_domain.register(Note)
        test_domain.init(traverse=False)
        adapter = FlushOnlyAdapter("default", test_domain, {})
        test_domain.databases["default"] = Database(test_domain, "default", adapter)
        repo = test_domain.repository_for(Note)

        with UnitOfWork() as uow:
            repo.add(Note(text="a"))
            assert adapter.flushed == []

            repo._dao.flush()

            # The commit calls ``flush`` too, so the list is read before it.
            assert adapter.flushed == [uow._sessions["default"]]

    def test_database_type_reads_the_adapter(self, test_domain):
        database = Database(test_domain, "default", _memory_adapter(test_domain))

        assert database._database_type == "memory"

    def test_health_returns_the_adapter_record(self, test_domain):
        database = Database(test_domain, "default", _memory_adapter(test_domain))

        assert isinstance(database.health(), DatabaseHealth)


# The members typed to return ``None`` drop whatever the adapter returns.
_RETURNS_NONE = {
    "clear",
    "_flush",
    "_flush_early",
    "_commit",
    "_rollback",
    "_create_schema",
    "_drop_schema",
    "_close",
}


class TestQueryAssertionEngine:
    def test_a_memory_adapter_has_no_engine(self, test_domain):
        assert _sqlalchemy_engine(_memory_adapter(test_domain)) is None

    @pytest.mark.no_test_domain
    def test_a_sql_adapter_returns_its_engine(self, sqlite_domain):
        adapter = sqlite_domain.databases["default"]._adapter

        assert _sqlalchemy_engine(adapter) is adapter._engine

    @pytest.mark.no_test_domain
    def test_without_sqlalchemy_a_sql_adapter_has_no_engine(
        self, sqlite_domain, monkeypatch
    ):
        adapter = sqlite_domain.databases["default"]._adapter
        # A ``None`` entry makes the import raise ImportError, as it does when
        # the sqlalchemy extra is not installed.
        monkeypatch.setitem(sys.modules, "protean.adapters.database.sqlalchemy", None)

        assert _sqlalchemy_engine(adapter) is None

    @pytest.mark.no_test_domain
    def test_a_sql_adapter_without_an_engine_is_refused(
        self, sqlite_domain, monkeypatch
    ):
        adapter = sqlite_domain.databases["default"]._adapter
        monkeypatch.setattr(adapter, "_engine", None)

        with pytest.raises(ConfigurationError) as exc:
            _sqlalchemy_engine(adapter)

        assert str(exc.value) == (
            "Database provider 'default' has no SQLAlchemy engine to observe "
            "queries on."
        )

    def test_a_query_count_on_a_sql_adapter_without_an_engine_is_refused(
        self, sqlite_domain, monkeypatch
    ):
        adapter = sqlite_domain.databases["default"]._adapter
        monkeypatch.setattr(adapter, "_engine", None)

        with pytest.raises(ConfigurationError) as exc:
            with assert_query_count(0):
                pass

        assert str(exc.value) == (
            "Database provider 'default' has no SQLAlchemy engine to observe "
            "queries on."
        )


closed: list[str] = []


class RecordingMemoryDatabase(MemoryDatabase):
    def close(self):
        closed.append(self.name)
        super().close()


class UnreachableMemoryDatabase(RecordingMemoryDatabase):
    def ping(self):
        return False


class UnreachableByErrorMemoryDatabase(RecordingMemoryDatabase):
    def ping(self):
        raise OSError("connection refused")


class FailingConstructorMemoryDatabase(MemoryDatabase):
    def __init__(self, name, domain, config):
        raise ValueError("bad database config")


class FailingCloseMemoryDatabase(MemoryDatabase):
    def close(self):
        raise RuntimeError("close failed")


class RecordingRawFlagAdapter(RawFlagAdapter):
    def close(self):
        closed.append(self.name)


@pytest.fixture
def cleanup_domain(monkeypatch):
    """Return a factory for a domain whose providers follow ``default`` in order."""
    closed.clear()
    for provider, cls in [
        ("recording", RecordingMemoryDatabase),
        ("unreachable", UnreachableMemoryDatabase),
        ("unreachable_by_error", UnreachableByErrorMemoryDatabase),
        ("failing_constructor", FailingConstructorMemoryDatabase),
        ("failing_close", FailingCloseMemoryDatabase),
        ("raw_without_port", RecordingRawFlagAdapter),
    ]:
        monkeypatch.setitem(
            database_registry._paths, provider, f"{__name__}.{cls.__name__}"
        )

    def build(second_provider):
        domain = Domain(name="Database-Cleanup")
        domain.config["databases"] = {
            "default": {"provider": "recording"},
            "second": {
                "provider": second_provider,
                "database_uri": "memory://second",
            },
        }
        return domain

    return build


@pytest.mark.no_test_domain
class TestInitClosesAdaptersOnRefusal:
    def test_a_flag_refusal_closes_the_refused_and_the_built_adapters(
        self, cleanup_domain
    ):
        domain = cleanup_domain("raw_without_port")

        with pytest.raises(ConfigurationError) as exc:
            domain.init(traverse=False)

        assert str(exc.value) == (
            "Provider 'second' declares DatabaseCapabilities.RAW_QUERIES, "
            "but RecordingRawFlagAdapter does not subclass RawQueryDatabasePort."
        )
        assert closed == ["second", "default"]

    def test_a_failed_ping_closes_the_unreachable_and_the_built_adapters(
        self, cleanup_domain
    ):
        domain = cleanup_domain("unreachable")

        with pytest.raises(ConfigurationError) as exc:
            domain.init(traverse=False)

        assert str(exc.value) == "Could not connect to database at memory://second"
        assert closed == ["second", "default"]

    def test_a_failed_ping_without_a_uri_closes_the_adapters(self, cleanup_domain):
        domain = cleanup_domain("unreachable")
        del domain.config["databases"]["second"]["database_uri"]

        with pytest.raises(ConfigurationError) as exc:
            domain.init(traverse=False)

        assert str(exc.value) == "Could not connect to database at <not shown>"
        assert closed == ["second", "default"]

    def test_a_ping_that_raises_closes_the_unreachable_and_the_built_adapters(
        self, cleanup_domain
    ):
        domain = cleanup_domain("unreachable_by_error")

        with pytest.raises(OSError, match="connection refused"):
            domain.init(traverse=False)

        assert closed == ["second", "default"]

    def test_a_failing_adapter_constructor_closes_the_built_adapters(
        self, cleanup_domain
    ):
        domain = cleanup_domain("failing_constructor")

        with pytest.raises(ValueError, match="bad database config"):
            domain.init(traverse=False)

        assert closed == ["default"]

    def test_a_refused_reinit_leaves_no_closed_provider_behind(self, cleanup_domain):
        domain = cleanup_domain("recording")
        domain.init(traverse=False)
        domain.config["databases"]["second"]["provider"] = "raw_without_port"

        with pytest.raises(ConfigurationError, match="RAW_QUERIES"):
            domain.init(traverse=False)

        assert list(domain.databases) == []
        domain.close()
        assert closed == ["default", "second", "second", "default"]

    def test_an_unknown_provider_closes_the_built_adapters(self, cleanup_domain):
        domain = cleanup_domain("not_registered")

        with pytest.raises(ConfigurationError, match="Unknown database"):
            domain.init(traverse=False)

        assert closed == ["default"]

    def test_a_failing_close_keeps_the_original_error(self, cleanup_domain, caplog):
        domain = cleanup_domain("raw_without_port")
        domain.config["databases"]["default"]["provider"] = "failing_close"

        with pytest.raises(ConfigurationError, match="RAW_QUERIES"):
            domain.init(traverse=False)

        assert closed == ["second"]
        errors = [r for r in caplog.records if r.levelname == "ERROR"]
        assert [r.getMessage() for r in errors] == ["Error closing provider 'default'"]
        assert str(errors[0].exc_info[1]) == "close failed"

    def test_providers_that_pass_are_kept_open(self, cleanup_domain):
        domain = cleanup_domain("recording")

        domain.init(traverse=False)
        try:
            assert closed == []
            assert list(domain.databases) == ["default", "second"]
        finally:
            domain.close()

        assert sorted(closed) == ["default", "second"]
