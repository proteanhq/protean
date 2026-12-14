import pytest

from protean import Domain
from protean.adapters.database.memory import MemoryDatabase, MemorySession
from protean.core.aggregate import BaseAggregate
from protean.exceptions import ConfigurationError
from protean.fields import String
from protean.infra.database import Database, Databases
from protean.infra.registry import databases as database_registry
from protean.port.database import DatabaseCapabilities, DatabaseHealth
from tests.shared import provider_adapter


class User(BaseAggregate):
    name: String(required=True)
    email: String(required=True)


@pytest.fixture
def user_cls():
    return User


@pytest.fixture
def db(test_domain):
    """Register ``User`` before ``create_schema``, so the Elasticsearch index exists."""
    test_domain.register(User)
    test_domain.init(traverse=False)

    provider_adapter(test_domain, "default").create_schema()

    yield

    provider_adapter(test_domain, "default").drop_schema()
    test_domain.registry._reset()


@pytest.mark.requires(DatabaseCapabilities.CRUD)
class TestBasicProvider:
    def test_initialization_of_providers_on_first_call(self, test_domain):
        assert isinstance(test_domain.databases, Databases)
        assert test_domain.databases._databases is not None
        assert "default" in test_domain.databases

    def test_connection_to_db_is_successful(self, test_domain):
        provider = test_domain.databases["default"]
        assert provider.ping()

    def test_provider_name(self, test_domain):
        provider = test_domain.databases["default"]
        assert provider.name == "default"

    def test_provider_has_database_setting(self, test_domain):
        provider = provider_adapter(test_domain, "default")
        assert hasattr(provider.__class__, "database_type")
        assert provider.__class__.database_type is not None

    def test_health_reports_a_pool_only_for_sql_databases(self, test_domain):
        provider = provider_adapter(test_domain, "default")
        health = provider.health()

        assert isinstance(health, DatabaseHealth)
        if provider.database_type in ("postgresql", "sqlite", "mssql", "mysql"):
            assert health.pool is not None
            assert set(health.pool) == {
                "size",
                "checked_out",
                "overflow",
                "checked_in",
            }
            assert all(isinstance(value, int) for value in health.pool.values())
        else:
            assert health.pool is None


@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.FILTER)
class TestLifecycleMethodsIntegration:
    def test_clear_removes_persisted_data(self, test_domain, user_cls):
        test_domain.repository_for(user_cls).add(
            user_cls(name="Alice", email="alice@example.com")
        )
        assert test_domain.repository_for(user_cls)._dao.query.all().total == 1

        provider = test_domain.databases["default"]
        provider.clear()

        assert test_domain.repository_for(user_cls)._dao.query.all().total == 0

    def test_create_schema_is_idempotent(self, test_domain):
        provider = provider_adapter(test_domain, "default")
        provider.create_schema()
        provider.create_schema()

    def test_domain_setup_database_delegates_to_provider(self, test_domain, user_cls):
        test_domain.setup_database()

        test_domain.repository_for(user_cls).add(
            user_cls(name="Bob", email="bob@example.com")
        )
        assert test_domain.repository_for(user_cls)._dao.query.all().total == 1

    def test_domain_truncate_database_delegates_to_provider(
        self, test_domain, user_cls
    ):
        test_domain.repository_for(user_cls).add(
            user_cls(name="Charlie", email="charlie@example.com")
        )
        assert test_domain.repository_for(user_cls)._dao.query.all().total == 1

        test_domain.truncate_database()

        assert test_domain.repository_for(user_cls)._dao.query.all().total == 0

    def test_domain_drop_database_delegates_to_provider(self, test_domain):
        test_domain.drop_database()


@pytest.mark.no_test_domain
class TestConfigurationErrorMessages:
    def test_unknown_provider_type_raises_with_available_list(self):
        from protean.domain import Domain

        domain = Domain(name="TestBadProvider")
        domain.config["databases"] = {
            "default": {
                "provider": "postgresqll",
                "database_uri": "postgresql://localhost/test",
            }
        }

        with domain.domain_context():
            with pytest.raises(
                ConfigurationError, match="Unknown database provider"
            ) as exc_info:
                domain.databases._initialize()

            error_msg = str(exc_info.value)
            assert "'postgresqll'" in error_msg
            assert "Available:" in error_msg
            for name in sorted(database_registry.list().keys()):
                assert name in error_msg

    def test_none_provider_type_raises_with_available_list(self):
        from protean.domain import Domain

        domain = Domain(name="TestNoneProvider")
        domain.config["databases"] = {
            "default": {
                "database_uri": "memory://",
            }
        }

        with domain.domain_context():
            with pytest.raises(
                ConfigurationError, match="Unknown database provider"
            ) as exc_info:
                domain.databases._initialize()

            assert "'None'" in str(exc_info.value)

    def test_get_connection_unknown_name_raises_with_configured_list(self):
        from protean.domain import Domain

        domain = Domain(name="TestUnknownConn")
        domain.config["databases"] = {
            "default": {
                "provider": "memory",
                "database_uri": "memory://",
            }
        }
        domain.init(traverse=False)

        with domain.domain_context():
            with pytest.raises(
                ConfigurationError, match="No provider configured"
            ) as exc_info:
                domain.databases.get_connection("nonexistent")

            error_msg = str(exc_info.value)
            assert "'nonexistent'" in error_msg
            assert "Configured providers:" in error_msg
            assert "default" in error_msg

    def test_repository_for_unknown_provider_raises_with_configured_list(self):
        from protean.core.aggregate import BaseAggregate
        from protean.domain import Domain
        from protean.fields import String

        domain = Domain(name="TestRepoProviderMismatch")
        domain.config["databases"] = {
            "default": {
                "provider": "memory",
                "database_uri": "memory://",
            }
        }

        class MismatchedAgg(BaseAggregate):
            name: String(max_length=50)

        domain.register(MismatchedAgg, database="analytics")
        domain.init(traverse=False)

        with domain.domain_context():
            with pytest.raises(
                ConfigurationError, match="No provider configured"
            ) as exc_info:
                domain.databases.repository_for(MismatchedAgg)

            error_msg = str(exc_info.value)
            assert "'analytics'" in error_msg
            assert "Configured providers:" in error_msg
            assert "default" in error_msg

    def test_missing_default_provider_raises_configuration_error(self):
        from protean.domain import Domain

        domain = Domain(name="TestNoDefault")
        domain.config["databases"] = {
            "custom_only": {
                "provider": "memory",
                "database_uri": "memory://",
            }
        }

        with (
            domain.domain_context(),
            pytest.raises(
                ConfigurationError, match="You must define a 'default' provider"
            ),
        ):
            domain.databases._initialize()


@pytest.mark.no_test_domain
class TestProvidersBeforeInit:
    def test_get_connection_before_init_initializes_the_providers(self):
        domain = Domain(name="Test")
        assert len(domain.databases) == 0

        with domain.domain_context():
            conn = domain.databases.get_connection()

        assert isinstance(conn, MemorySession)
        assert list(domain.databases) == ["default", "memory"]

    def test_repository_for_before_init_returns_the_aggregate_repository(self):
        domain = Domain(name="Test")
        domain.register(User)
        assert len(domain.databases) == 0

        with domain.domain_context():
            repository = domain.databases.repository_for(User)

        assert repository.meta_.part_of is User
        assert list(domain.databases) == ["default", "memory"]


@pytest.mark.no_test_domain
class TestProvidersMapping:
    def test_a_provider_set_before_init_can_be_read_back(self):
        domain = Domain(name="Test")
        provider = Database(
            domain, "extra", MemoryDatabase("extra", domain, {"provider": "memory"})
        )

        domain.databases["extra"] = provider

        assert domain.databases["extra"] is provider
        assert len(domain.databases) == 1
        assert "extra" in domain.databases
        assert list(domain.databases) == ["extra"]

    def test_setting_a_bare_adapter_raises_type_error(self):
        domain = Domain(name="Test")
        adapter = MemoryDatabase("extra", domain, {"provider": "memory"})

        with pytest.raises(TypeError) as exc:
            domain.databases["extra"] = adapter

        assert str(exc.value) == (
            "Database provider 'extra' must be a Database, got MemoryDatabase"
        )
        assert "extra" not in domain.databases

    def test_reading_a_missing_provider_before_init_raises_key_error(self):
        domain = Domain(name="Test")

        with pytest.raises(KeyError):
            domain.databases["extra"]

    def test_deleting_before_init_raises_key_error(self):
        """Deleting a name before init raises KeyError naming it (#2019)."""
        domain = Domain(name="Test")

        with pytest.raises(KeyError, match="default"):
            del domain.databases["default"]

    def test_deleting_a_provider_after_init_removes_it(self):
        domain = Domain(name="Test")
        domain.init(traverse=False)

        del domain.databases["default"]

        assert list(domain.databases) == ["memory"]

    def test_deleting_a_missing_provider_after_init_raises_key_error(self):
        """Deleting an unconfigured name raises KeyError and keeps the rest (#2019)."""
        domain = Domain(name="Test")
        domain.init(traverse=False)

        with pytest.raises(KeyError, match="missing"):
            del domain.databases["missing"]

        assert list(domain.databases) == ["default", "memory"]
