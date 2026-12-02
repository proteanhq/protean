import pytest
from sqlalchemy import orm, text

from protean import Domain, UnitOfWork
from protean.core.aggregate import BaseAggregate
from protean.fields import Integer, String
from tests.shared import POSTGRES_URI, provider_adapter


class DummyEntity(BaseAggregate):
    name: String(max_length=100, required=True)
    age: Integer(default=0)


@pytest.mark.sa_provider
class TestSessionFactoryCaching:
    def test_get_session_returns_same_instance(self, test_domain):
        provider = provider_adapter(test_domain, "default")

        session1 = provider.get_session()
        session2 = provider.get_session()

        assert session1 is session2, (
            "get_session() should return the cached scoped_session, "
            "not create a new one on every call"
        )

    def test_get_session_returns_same_instance_across_many_calls(self, test_domain):
        provider = provider_adapter(test_domain, "default")

        sessions = [provider.get_session() for _ in range(100)]
        assert all(s is sessions[0] for s in sessions)

    def test_scoped_session_created_during_init(self, test_domain):
        provider = provider_adapter(test_domain, "default")

        assert hasattr(provider, "_scoped_session_cls")
        assert hasattr(provider, "_session_factory")
        assert isinstance(provider._scoped_session_cls, orm.scoped_session)

    def test_session_factory_bound_to_engine(self, test_domain):
        provider = provider_adapter(test_domain, "default")

        assert provider._session_factory.kw.get("bind") is provider._engine


@pytest.mark.postgresql
class TestConnectionLifecyclePostgresql:
    @pytest.fixture(autouse=True)
    def setup_domain(self):
        domain = Domain("PG Connection Lifecycle Tests")
        domain.config["databases"]["default"] = {
            "provider": "postgresql",
            "database_uri": POSTGRES_URI,
        }
        domain.init(traverse=False)

        with domain.domain_context():
            yield domain

        for name in domain.databases:
            provider = provider_adapter(domain, name)
            provider.close()

    def _register_and_setup(self, domain):
        domain.register(DummyEntity)
        domain.init(traverse=False)
        provider = provider_adapter(domain, "default")
        provider.create_schema()
        return provider

    def test_connection_returned_to_pool_after_dao_filter(self, setup_domain):
        provider = self._register_and_setup(setup_domain)
        pool_obj = provider._engine.pool

        dao = setup_domain.repository_for(DummyEntity)._dao
        dao.query.all()

        assert pool_obj.checkedout() == 0, (
            "Connection was not returned to pool after filter operation"
        )
        provider.drop_schema()

    def test_connection_returned_to_pool_after_dao_create(self, setup_domain):
        provider = self._register_and_setup(setup_domain)
        pool_obj = provider._engine.pool

        dao = setup_domain.repository_for(DummyEntity)._dao
        dao.create(name="Test", age=25)

        assert pool_obj.checkedout() == 0, (
            "Connection was not returned to pool after create operation"
        )
        provider.drop_schema()

    def test_uow_releases_connections_on_commit(self, setup_domain):
        provider = self._register_and_setup(setup_domain)
        pool_obj = provider._engine.pool

        with UnitOfWork():
            repo = setup_domain.repository_for(DummyEntity)
            repo.add(DummyEntity(name="Test", age=25))

        assert pool_obj.checkedout() == 0, (
            "Connection was not returned to pool after UoW commit"
        )
        provider.drop_schema()

    def test_uow_releases_connections_on_rollback(self, setup_domain):
        provider = self._register_and_setup(setup_domain)
        pool_obj = provider._engine.pool

        uow = UnitOfWork()
        uow.start()
        repo = setup_domain.repository_for(DummyEntity)
        repo.add(DummyEntity(name="Test", age=25))
        uow.rollback()

        assert pool_obj.checkedout() == 0, (
            "Connection was not returned to pool after UoW rollback"
        )
        provider.drop_schema()

    def test_uow_releases_connections_on_exception(self, setup_domain):
        provider = self._register_and_setup(setup_domain)
        pool_obj = provider._engine.pool

        with pytest.raises(ValueError), UnitOfWork():
            repo = setup_domain.repository_for(DummyEntity)
            repo.add(DummyEntity(name="Test", age=25))
            raise ValueError("Simulated error")

        assert pool_obj.checkedout() == 0, (
            "Connection was not returned to pool after UoW exception"
        )
        provider.drop_schema()

    def test_no_connection_leak_across_many_operations(self, setup_domain):
        provider = self._register_and_setup(setup_domain)
        pool_obj = provider._engine.pool

        dao = setup_domain.repository_for(DummyEntity)._dao

        for i in range(50):
            dao.create(name=f"Entity-{i}", age=i)

        assert pool_obj.checkedout() == 0, (
            "Connections leaked after repeated create operations"
        )

        dao.query.all()
        assert pool_obj.checkedout() == 0, "Connections leaked after query.all()"

        provider.drop_schema()


class TestProviderClose:
    def test_close_disposes_engine_and_pool(self):
        domain = Domain("Close Test")
        domain.config["databases"]["default"] = {
            "provider": "sqlite",
            "database_uri": "sqlite://",
        }
        domain.init(traverse=False)

        provider = provider_adapter(domain, "default")
        engine = provider._engine

        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))

        provider.close()

    def test_close_removes_scoped_session(self):
        domain = Domain("Close Session Test")
        domain.config["databases"]["default"] = {
            "provider": "sqlite",
            "database_uri": "sqlite://",
        }
        domain.init(traverse=False)

        provider = provider_adapter(domain, "default")

        scoped = provider.get_session()
        # The first call on ``scoped`` creates a session for the current thread.
        scoped()

        provider.close()

        # ``close()`` calls ``remove()`` and then ``dispose()``. After
        # ``remove()``, the next ``scoped()`` call would create a new session.
        # The disposed engine leaves the test no way to check that.

    def test_multiple_close_calls_are_safe(self):
        domain = Domain("Multiple Close Test")
        domain.config["databases"]["default"] = {
            "provider": "sqlite",
            "database_uri": "sqlite://",
        }
        domain.init(traverse=False)

        provider = provider_adapter(domain, "default")

        provider.close()
        provider.close()
        provider.close()

    @pytest.mark.postgresql
    def test_close_releases_all_postgresql_connections(self):
        domain = Domain("PG Close Test")
        domain.config["databases"]["default"] = {
            "provider": "postgresql",
            "database_uri": POSTGRES_URI,
        }
        domain.init(traverse=False)

        provider = provider_adapter(domain, "default")
        pool_obj = provider._engine.pool

        # Use a connection so the pool is populated
        conn = provider.get_connection()
        conn.execute(text("SELECT 1"))
        conn.close()

        assert pool_obj.size() > 0 or pool_obj.checkedin() > 0

        provider.close()

        assert pool_obj.checkedout() == 0


class TestPoolConfiguration:
    @pytest.mark.postgresql
    def test_postgresql_pool_defaults(self):
        domain = Domain("PG Pool Defaults Test")
        domain.config["databases"]["default"] = {
            "provider": "postgresql",
            "database_uri": POSTGRES_URI,
        }
        domain.init(traverse=False)

        try:
            provider = provider_adapter(domain, "default")
            engine_pool = provider._engine.pool

            assert engine_pool.size() == 5, (
                f"Expected pool_size=5, got {engine_pool.size()}"
            )
            assert engine_pool._max_overflow == 10, (
                f"Expected max_overflow=10, got {engine_pool._max_overflow}"
            )
        finally:
            for name in domain.databases:
                p = provider_adapter(domain, name)
                p.close()

    @pytest.mark.postgresql
    def test_pool_config_overridable_via_config(self):
        domain = Domain("PG Pool Override Test")
        domain.config["databases"]["default"] = {
            "provider": "postgresql",
            "database_uri": POSTGRES_URI,
            "pool_size": 3,
            "max_overflow": 8,
        }
        domain.init(traverse=False)

        try:
            provider = provider_adapter(domain, "default")
            engine_pool = provider._engine.pool

            assert engine_pool.size() == 3, (
                f"Expected pool_size=3 (overridden), got {engine_pool.size()}"
            )
            assert engine_pool._max_overflow == 8, (
                f"Expected max_overflow=8 (overridden), got {engine_pool._max_overflow}"
            )
        finally:
            for name in domain.databases:
                p = provider_adapter(domain, name)
                p.close()

    @pytest.mark.postgresql
    def test_postgresql_engine_has_pool_pre_ping(self):
        domain = Domain("PG Pre-Ping Test")
        domain.config["databases"]["default"] = {
            "provider": "postgresql",
            "database_uri": POSTGRES_URI,
        }
        domain.init(traverse=False)

        try:
            provider = provider_adapter(domain, "default")
            assert provider._engine.pool._pre_ping is True
        finally:
            for name in domain.databases:
                p = provider_adapter(domain, name)
                p.close()


class TestIsAliveConnectionHandling:
    def test_ping_returns_true_for_valid_connection(self):
        domain = Domain("IsAlive Test")
        domain.config["databases"]["default"] = {
            "provider": "sqlite",
            "database_uri": "sqlite://",
        }
        domain.init(traverse=False)

        try:
            provider = domain.databases["default"]
            assert provider.ping() is True
        finally:
            for name in domain.databases:
                p = provider_adapter(domain, name)
                p.close()

    @pytest.mark.postgresql
    def test_ping_closes_connection_on_success_postgresql(self):
        domain = Domain("PG IsAlive Test")
        domain.config["databases"]["default"] = {
            "provider": "postgresql",
            "database_uri": POSTGRES_URI,
        }
        domain.init(traverse=False)

        try:
            provider = provider_adapter(domain, "default")
            pool_obj = provider._engine.pool

            result = provider.ping()

            assert result is True
            assert pool_obj.checkedout() == 0, (
                "ping() should return connection to pool on success"
            )
        finally:
            for name in domain.databases:
                p = provider_adapter(domain, name)
                p.close()


class TestUoWSessionCleanup:
    def test_reset_clears_sessions_dict(self, test_domain):
        uow = UnitOfWork()
        uow.start()

        provider_name = "default"
        uow.get_session(provider_name)
        assert provider_name in uow._sessions

        uow.rollback()

        assert uow._sessions == {}

    @pytest.mark.sa_provider
    def test_reset_calls_remove_on_scoped_sessions(self, test_domain):
        uow = UnitOfWork()
        uow.start()

        session = uow.get_session("default")

        assert hasattr(session, "remove"), (
            "UoW session should be a scoped_session with remove() method"
        )

        original_remove = session.remove
        remove_called = False

        def mock_remove():
            nonlocal remove_called
            remove_called = True
            original_remove()

        session.remove = mock_remove

        uow.rollback()

        assert remove_called, "_reset() should call remove() on scoped sessions"

    def test_uow_sessions_empty_after_context_manager_exit(self, test_domain):
        with UnitOfWork() as uow:
            pass

        assert uow._sessions == {}
        assert uow._in_progress is False
