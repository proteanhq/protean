from unittest.mock import patch

import pytest

from protean import Domain
from protean.adapters.broker.redis import RedisBroker
from protean.adapters.cache.redis import RedisCache
from tests.shared import REDIS_URI


class TestRedisBrokerPoolConfig:
    def test_pool_keys_extracted_from_conn_info(self, test_domain):
        conn_info = {
            "URI": "redis://localhost:6379/0",
            "max_connections": 20,
            "socket_timeout": 5.0,
            "socket_connect_timeout": 2.0,
            "retry_on_timeout": True,
        }
        with patch("redis.Redis.from_url"):
            broker = RedisBroker("test", test_domain, conn_info)

        assert broker._pool_kwargs == {
            "max_connections": 20,
            "socket_timeout": 5.0,
            "socket_connect_timeout": 2.0,
            "retry_on_timeout": True,
        }

    def test_non_pool_keys_excluded(self, test_domain):
        conn_info = {
            "URI": "redis://localhost:6379/0",
            "max_connections": 10,
        }
        with patch("redis.Redis.from_url"):
            broker = RedisBroker("test", test_domain, conn_info)

        assert "URI" not in broker._pool_kwargs

    def test_pool_kwargs_passed_to_from_url(self, test_domain):
        conn_info = {
            "URI": "redis://localhost:6379/0",
            "max_connections": 15,
            "socket_timeout": 3.0,
        }
        with patch("redis.Redis.from_url") as mock_from_url:
            RedisBroker("test", test_domain, conn_info)

        mock_from_url.assert_called_once_with(
            "redis://localhost:6379/0",
            max_connections=15,
            socket_timeout=3.0,
        )

    def test_no_pool_keys_means_no_extra_kwargs(self, test_domain):
        conn_info = {"URI": "redis://localhost:6379/0"}
        with patch("redis.Redis.from_url") as mock_from_url:
            RedisBroker("test", test_domain, conn_info)

        mock_from_url.assert_called_once_with("redis://localhost:6379/0")

    def test_reconnect_uses_same_pool_kwargs(self, test_domain):
        conn_info = {
            "URI": "redis://localhost:6379/0",
            "max_connections": 25,
        }
        with patch("redis.Redis.from_url") as mock_from_url:
            broker = RedisBroker("test", test_domain, conn_info)

            mock_instance = mock_from_url.return_value
            mock_instance.ping.side_effect = [ConnectionError, True]

            broker.reconnect()

            assert mock_from_url.call_count == 2
            reconnect_call = mock_from_url.call_args_list[1]
            assert reconnect_call.kwargs == {"max_connections": 25}

    @pytest.mark.redis
    @pytest.mark.no_test_domain
    def test_redis_broker_with_max_connections(self, test_domain):
        domain = Domain("Pool Config Broker Test")
        domain.config["brokers"]["default"] = {
            "provider": "redis",
            "URI": f"{REDIS_URI}/2",
            "max_connections": 10,
        }
        domain.init(traverse=False)

        try:
            with domain.domain_context():
                broker = domain.brokers["default"]
                assert broker._adapter._pool_kwargs == {"max_connections": 10}
                assert broker.ping() is True
        finally:
            domain.brokers.close()


class TestRedisCachePoolConfig:
    def test_pool_keys_extracted(self, test_domain):
        conn_info = {
            "URI": "redis://localhost:6379/0",
            "max_connections": 10,
            "socket_timeout": 5.0,
        }
        with patch("redis.Redis.from_url") as mock_from_url:
            RedisCache("test", test_domain, conn_info)

        mock_from_url.assert_called_once_with(
            "redis://localhost:6379/0",
            max_connections=10,
            socket_timeout=5.0,
        )

    def test_no_pool_keys_means_no_extra_kwargs(self, test_domain):
        conn_info = {"URI": "redis://localhost:6379/0"}
        with patch("redis.Redis.from_url") as mock_from_url:
            RedisCache("test", test_domain, conn_info)

        mock_from_url.assert_called_once_with("redis://localhost:6379/0")


class TestMessageDBPoolConfig:
    def test_pool_kwargs_extracted(self, test_domain):
        from protean.adapters.event_store.message_db import MessageDBStore

        store = MessageDBStore(
            "default",
            test_domain,
            {
                "database_uri": "postgresql://message_store@localhost:55433/message_store",
                "max_connections": 50,
            },
        )
        assert store._pool_kwargs == {"max_connections": 50}

    def test_non_pool_keys_excluded(self, test_domain):
        from protean.adapters.event_store.message_db import MessageDBStore

        store = MessageDBStore(
            "default",
            test_domain,
            {
                "database_uri": "postgresql://localhost/message_store",
                "max_connections": 50,
            },
        )
        assert "database_uri" not in store._pool_kwargs

    @pytest.mark.message_db
    def test_message_db_with_max_connections(self, test_domain):
        from protean.adapters.event_store.message_db import MessageDBStore

        store = MessageDBStore(
            "default",
            test_domain,
            {
                "database_uri": "postgresql://message_store@localhost:55433/message_store",
                "max_connections": 20,
            },
        )
        # The client is created lazily, on the first ``get_connection`` call.
        client = store.get_connection()
        assert client is not None
        store.close()


class TestSQLAlchemyPoolDefaults:
    def test_postgresql_default_pool_size(self, test_domain):
        from protean.adapters.database.sqlalchemy import PostgresqlDatabase

        args = PostgresqlDatabase._get_database_specific_engine_args(None)
        assert args["pool_size"] == 5

    def test_postgresql_default_max_overflow(self, test_domain):
        from protean.adapters.database.sqlalchemy import PostgresqlDatabase

        args = PostgresqlDatabase._get_database_specific_engine_args(None)
        assert args["max_overflow"] == 10

    def test_mssql_default_pool_size(self, test_domain):
        from protean.adapters.database.sqlalchemy import MssqlDatabase

        args = MssqlDatabase._get_database_specific_engine_args(None)
        assert args["pool_size"] == 5

    def test_mssql_default_max_overflow(self, test_domain):
        from protean.adapters.database.sqlalchemy import MssqlDatabase

        args = MssqlDatabase._get_database_specific_engine_args(None)
        assert args["max_overflow"] == 10

    def test_pool_pre_ping_enabled_by_default(self, test_domain):
        from protean.adapters.database.sqlalchemy import (
            MssqlDatabase,
            PostgresqlDatabase,
        )

        assert (
            PostgresqlDatabase._get_database_specific_engine_args(None)["pool_pre_ping"]
            is True
        )
        assert (
            MssqlDatabase._get_database_specific_engine_args(None)["pool_pre_ping"]
            is True
        )


@pytest.mark.no_test_domain
class TestLowPoolSizeWarning:
    @pytest.fixture(autouse=True)
    def _production_environment(self, monkeypatch):
        # The pytest plugin sets ``PROTEAN_ENV=test``, which turns the warning off.
        monkeypatch.setenv("PROTEAN_ENV", "production")

    @pytest.mark.parametrize("env", ["production", "staging", ""])
    def test_warning_emitted_for_low_pool_size(self, monkeypatch, env):
        monkeypatch.setenv("PROTEAN_ENV", env)
        domain = Domain("Low Pool Warning Test")
        domain.config["databases"]["default"] = {
            "provider": "postgresql",
            "database_uri": "postgresql://user:pass@localhost/testdb",
            "pool_size": 2,
        }
        # Calling the check directly skips ``init()``, which needs a database.
        domain._validator._warn_low_pool_size()

        warnings = domain._validator.warnings
        assert any(w["code"] == "LOW_POOL_SIZE" for w in warnings)

    def test_no_warning_for_default_pool_size(self):
        domain = Domain("Default Pool Test")
        domain.config["databases"]["default"] = {
            "provider": "postgresql",
            "database_uri": "postgresql://user:pass@localhost/testdb",
            "pool_size": 5,
        }
        domain._validator._warn_low_pool_size()

        warnings = domain._validator.warnings
        assert not any(w["code"] == "LOW_POOL_SIZE" for w in warnings)

    def test_no_warning_for_memory_provider(self):
        domain = Domain("Memory Pool Test")
        domain.config["databases"]["default"] = {
            "provider": "memory",
            "pool_size": 1,
        }
        domain._validator._warn_low_pool_size()

        warnings = domain._validator.warnings
        assert not any(w["code"] == "LOW_POOL_SIZE" for w in warnings)

    def test_no_warning_when_pool_size_not_specified(self):
        domain = Domain("No Pool Size Test")
        domain.config["databases"]["default"] = {
            "provider": "postgresql",
            "database_uri": "postgresql://user:pass@localhost/testdb",
        }
        domain._validator._warn_low_pool_size()

        warnings = domain._validator.warnings
        assert not any(w["code"] == "LOW_POOL_SIZE" for w in warnings)

    def test_warning_message_includes_db_name(self):
        domain = Domain("Named DB Test")
        domain.config["databases"]["analytics"] = {
            "provider": "postgresql",
            "database_uri": "postgresql://user:pass@localhost/analytics",
            "pool_size": 1,
        }
        domain._validator._warn_low_pool_size()

        warnings = [
            w for w in domain._validator.warnings if w["code"] == "LOW_POOL_SIZE"
        ]
        assert len(warnings) == 1
        assert "analytics" in warnings[0]["message"]

    def test_non_dict_database_config_skipped(self):
        domain = Domain("Non-Dict DB Test")
        domain.config["databases"]["broken"] = "not-a-dict"
        domain._validator._warn_low_pool_size()

        warnings = domain._validator.warnings
        assert not any(w["code"] == "LOW_POOL_SIZE" for w in warnings)

    def test_string_pool_size_coerced_to_int(self):
        """Env-var substitution gives ``pool_size`` as a string."""
        domain = Domain("String Pool Size Test")
        domain.config["databases"]["default"] = {
            "provider": "postgresql",
            "database_uri": "postgresql://user:pass@localhost/testdb",
            "pool_size": "2",
        }
        domain._validator._warn_low_pool_size()

        warnings = [
            w for w in domain._validator.warnings if w["code"] == "LOW_POOL_SIZE"
        ]
        assert len(warnings) == 1

    def test_bool_pool_size_ignored(self):
        domain = Domain("Bool Pool Size Test")
        domain.config["databases"]["default"] = {
            "provider": "postgresql",
            "database_uri": "postgresql://user:pass@localhost/testdb",
            "pool_size": True,
        }
        domain._validator._warn_low_pool_size()

        warnings = domain._validator.warnings
        assert not any(w["code"] == "LOW_POOL_SIZE" for w in warnings)

    def test_non_numeric_string_pool_size_ignored(self):
        domain = Domain("Bad Pool Size Test")
        domain.config["databases"]["default"] = {
            "provider": "postgresql",
            "database_uri": "postgresql://user:pass@localhost/testdb",
            "pool_size": "abc",
        }
        domain._validator._warn_low_pool_size()

        warnings = domain._validator.warnings
        assert not any(w["code"] == "LOW_POOL_SIZE" for w in warnings)

    @pytest.mark.parametrize("env", ["development", "test", "testing"])
    def test_no_warning_in_development_and_test_environments(
        self, monkeypatch, caplog, env
    ):
        """The warning stays off in ``test``, the environment the pytest plugin sets (#2950)."""
        monkeypatch.setenv("PROTEAN_ENV", env)
        domain = Domain("Small Pool Test")
        domain.config["databases"]["default"] = {
            "provider": "postgresql",
            "database_uri": "postgresql://user:pass@localhost/testdb",
            "pool_size": 1,
        }
        domain._validator._warn_low_pool_size()

        warnings = domain._validator.warnings
        assert not any(w["code"] == "LOW_POOL_SIZE" for w in warnings)
        assert "pool_size" not in caplog.text
