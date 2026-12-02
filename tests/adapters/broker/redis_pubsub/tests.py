import logging
from unittest.mock import patch

import pytest
import redis

from protean.adapters.broker.redis_pubsub import RedisPubSubBroker
from tests.shared import REDIS_URI


@pytest.mark.redis
class TestRedisConnectionAndConfiguration:
    def test_that_redis_is_the_configured_broker(self, test_domain):
        assert "default" in test_domain.brokers
        broker = test_domain.brokers["default"]

        assert isinstance(broker._adapter, RedisPubSubBroker)
        assert broker._adapter.broker_type == "redis_pubsub"
        expected_uri = test_domain.config["brokers"]["default"]["URI"]
        assert broker._adapter.config["URI"] == expected_uri
        assert isinstance(broker._adapter.redis_instance, redis.Redis)

    def test_broker_capabilities_simple_queuing(self, broker):
        from protean.port.broker import BrokerCapabilities

        assert broker.capabilities == BrokerCapabilities.SIMPLE_QUEUING

    def test_redis_specific_health_configuration(self, broker):
        stats = broker.health()

        assert "details" in stats
        details = stats["details"]
        assert "configuration" in details

        config = details["configuration"]
        assert config["broker_type"] == "redis_pubsub"
        assert config["native_consumer_groups"] is False
        assert config["native_ack_nack"] is False
        assert config["simple_queuing_only"] is True

    def test_redis_specific_health_redis_info(self, broker):
        stats = broker.health()

        assert "details" in stats
        details = stats["details"]

        assert "used_memory" in details
        assert "used_memory_human" in details
        assert "keyspace_hits" in details
        assert "keyspace_misses" in details
        assert "connected_clients" in details
        assert "hit_rate" in details
        assert isinstance(details["used_memory"], int)
        assert isinstance(details["used_memory_human"], str)


@pytest.mark.redis
class TestRedisSpecificBehavior:
    def test_redis_message_uuid_format(self, broker):
        stream = "test_stream"
        message = {"key": "value"}

        identifier = broker.publish(stream, message)

        assert isinstance(identifier, str)
        assert len(identifier) == 36
        assert identifier.count("-") == 4

    def test_ack_not_supported_returns_false(self, broker):
        stream = "test_stream"
        consumer_group = "test_consumer_group"
        message = {"data": "test"}

        identifier = broker.publish(stream, message)
        retrieved_message = broker.get_next(stream, consumer_group)
        assert retrieved_message is not None

        ack_result = broker.ack(stream, identifier, consumer_group)
        assert ack_result is False

    def test_nack_not_supported_returns_false(self, broker):
        stream = "test_stream"
        consumer_group = "test_consumer_group"
        message = {"data": "test"}

        identifier = broker.publish(stream, message)
        retrieved_message = broker.get_next(stream, consumer_group)
        assert retrieved_message is not None

        nack_result = broker.nack(stream, identifier, consumer_group)
        assert nack_result is False


@pytest.mark.redis
class TestRedisHealthAndStats:
    def test_message_count_calculation_uses_redis_llen(self, broker):
        broker.get_next("test_stream", "test_group")
        broker.get_next("another_stream", "another_group")

        broker.publish("test_stream", {"message": "test1"})
        broker.publish("test_stream", {"message": "test2"})
        broker.publish("another_stream", {"message": "test3"})

        stats = broker.health()

        assert "details" in stats
        details = stats["details"]
        assert "message_counts" in details

        message_counts = details["message_counts"]
        assert "total_messages" in message_counts
        assert message_counts["total_messages"] == 3

    def test_health_hit_rate_calculation_with_hits_and_misses(self, broker):
        mock_redis_info = {
            "connected_clients": 1,
            "used_memory": 1024,
            "used_memory_human": "1K",
            "keyspace_hits": 100,
            "keyspace_misses": 50,
            "loading": 0,
            "rejected_connections": 0,
        }

        with patch.object(
            broker._adapter.redis_instance, "info", return_value=mock_redis_info
        ):
            stats = broker.health()

            assert "details" in stats
            details = stats["details"]
            assert "hit_rate" in details

            expected_hit_rate = 100 / (100 + 50)
            assert abs(details["hit_rate"] - expected_hit_rate) < 0.0001

    def test_health_hit_rate_calculation_with_no_hits_or_misses(self, broker):
        mock_redis_info = {
            "connected_clients": 1,
            "used_memory": 1024,
            "used_memory_human": "1K",
            "keyspace_hits": 0,
            "keyspace_misses": 0,
            "loading": 0,
            "rejected_connections": 0,
        }

        with patch.object(
            broker._adapter.redis_instance, "info", return_value=mock_redis_info
        ):
            stats = broker.health()

            assert "details" in stats
            details = stats["details"]
            assert "hit_rate" in details
            assert details["hit_rate"] == 0.0

    def test_health_detects_loading_state(self, broker):
        mock_redis_info = {
            "connected_clients": 1,
            "used_memory": 1024,
            "used_memory_human": "1K",
            "keyspace_hits": 10,
            "keyspace_misses": 5,
            "loading": 1,
            "rejected_connections": 0,
        }

        with patch.object(
            broker._adapter.redis_instance, "info", return_value=mock_redis_info
        ):
            stats = broker.health()

            assert "details" in stats
            details = stats["details"]
            assert details["healthy"] is False
            assert "warning" in details
            assert "Redis is loading data from disk" in details["warning"]

    def test_health_detects_rejected_connections(self, broker):
        mock_redis_info = {
            "connected_clients": 1,
            "used_memory": 1024,
            "used_memory_human": "1K",
            "keyspace_hits": 10,
            "keyspace_misses": 5,
            "loading": 0,
            "rejected_connections": 5,
        }

        with patch.object(
            broker._adapter.redis_instance, "info", return_value=mock_redis_info
        ):
            stats = broker.health()

            assert "details" in stats
            details = stats["details"]
            assert details["healthy"] is False
            assert "warning" in details
            assert "Redis has rejected connections" in details["warning"]

    def test_health_exception_handling(self, broker, caplog):
        with patch.object(broker._adapter.redis_instance, "info") as mock_info:
            mock_info.side_effect = redis.ConnectionError("Connection failed")

            caplog.clear()

            with caplog.at_level(logging.ERROR):
                stats = broker.health()

                assert "details" in stats
                details = stats["details"]
                assert details["healthy"] is False
                assert "error" in details
                assert "Connection failed" in details["error"]
                assert "message_counts" in details
                assert details["message_counts"]["total_messages"] == 0
                assert "consumer_groups" in details
                assert details["consumer_groups"]["count"] == 0
                assert details["consumer_groups"]["names"] == []
                assert "configuration" in details
                assert details["configuration"]["broker_type"] == "redis_pubsub"
                assert "error" in details["configuration"]
                assert (
                    "Failed to get configuration" in details["configuration"]["error"]
                )
                assert details["configuration"]["simple_queuing_only"] is True

                assert len(caplog.records) == 1
                assert caplog.records[0].levelname == "ERROR"
                assert (
                    "broker.redis_pubsub.health_check_failed"
                    in caplog.records[0].message
                )


@pytest.mark.redis
class TestRedisDataReset:
    def test_clear_leaves_other_databases_alone(self, broker):
        # Redis database 14 is outside every domain and adapter config in the
        # suite, so no reset or teardown flushes it while this test runs under
        # xdist. The tests that share it each use their own key.
        other_db = redis.Redis.from_url(f"{REDIS_URI}/14")
        other_key = "protean-test:redis-pubsub-reset-survivor"
        try:
            other_db.set(other_key, "kept")
            broker.publish("reset_stream", {"message": "test"})
            assert broker._adapter.redis_instance.llen("reset_stream") == 1

            broker.clear()

            assert broker._adapter.redis_instance.llen("reset_stream") == 0
            assert other_db.get(other_key) == b"kept"
        finally:
            other_db.delete(other_key)
            other_db.close()

    def test_clear_exception_handling(self, broker, caplog):
        broker.get_next("test_stream", "test_group")

        with patch.object(broker._adapter.redis_instance, "flushdb") as mock_flushdb:
            mock_flushdb.side_effect = redis.ConnectionError("Connection failed")

            caplog.clear()

            with caplog.at_level(logging.ERROR):
                broker.clear()

                # Consumer groups should NOT be cleared if Redis flushdb fails,
                # because the adapter clears them in the try block after flushdb()
                assert len(broker._adapter._consumer_groups) == 1

                assert len(caplog.records) == 1
                assert caplog.records[0].levelname == "ERROR"
                assert (
                    "broker.redis_pubsub.data_reset_failed" in caplog.records[0].message
                )


@pytest.mark.redis
class TestRedisErrorHandling:
    def test_redis_response_error_handling(self, broker):
        with patch.object(broker._adapter.redis_instance, "lindex") as mock_lindex:
            mock_lindex.side_effect = redis.ResponseError("Invalid operation")

            with pytest.raises(redis.ResponseError, match="Invalid operation"):
                broker.get_next("test_stream", "test_group")

    def test_redis_timeout_error_handling(self, broker):
        with patch.object(broker._adapter.redis_instance, "lindex") as mock_lindex:
            mock_lindex.side_effect = redis.TimeoutError("Operation timed out")

            with pytest.raises(redis.TimeoutError, match="Operation timed out"):
                broker.get_next("test_stream", "test_group")

    def test_ping_exception_handling(self, broker, caplog):
        with patch.object(broker._adapter.redis_instance, "ping") as mock_ping:
            mock_ping.side_effect = redis.ConnectionError("Connection failed")

            caplog.clear()

            with caplog.at_level(logging.DEBUG):
                result = broker._adapter.ping()

                assert result is False

                assert len(caplog.records) == 1
                assert caplog.records[0].levelname == "DEBUG"
                assert "Redis PubSub ping failed" in caplog.records[0].message
                assert "Connection failed" in caplog.records[0].message

    def test_calculate_message_counts_exception_handling(self, broker, caplog):
        broker.get_next("test_stream", "test_group")
        broker.get_next("another_stream", "another_group")
        broker._adapter.redis_instance.rpush("test_stream", "m1")

        with patch.object(broker._adapter.redis_instance, "llen") as mock_llen:
            mock_llen.side_effect = redis.ConnectionError("Connection failed")

            caplog.clear()

            with caplog.at_level(logging.DEBUG):
                result = broker._adapter._calculate_message_counts()

                assert result == {"total_messages": 0}

                assert len(caplog.records) == 1
                assert caplog.records[0].levelname == "DEBUG"
                assert "Error calculating message counts" in caplog.records[0].message
                assert "Connection failed" in caplog.records[0].message

    def test_ping_lets_other_errors_through(self, broker):
        with patch.object(broker._adapter.redis_instance, "ping") as mock_ping:
            mock_ping.side_effect = RuntimeError("bug in ping")

            with pytest.raises(RuntimeError, match="bug in ping"):
                broker._adapter.ping()

    def test_calculate_message_counts_lets_other_errors_through(self, broker):
        broker.get_next("test_stream", "test_group")
        broker._adapter.redis_instance.rpush("test_stream", "m1")

        with patch.object(broker._adapter.redis_instance, "llen") as mock_llen:
            mock_llen.side_effect = TypeError("bad length")

            with pytest.raises(TypeError, match="bad length"):
                broker._adapter._calculate_message_counts()

    def test_reconnect_logs_a_bad_reconnect_uri(self, broker, caplog):
        """A failed ping starts the reconnect."""
        with (
            patch.object(broker._adapter.redis_instance, "ping") as mock_ping,
            patch("redis.Redis.from_url", side_effect=ValueError("bad URI scheme")),
            caplog.at_level(logging.DEBUG),
        ):
            mock_ping.side_effect = redis.ConnectionError("Connection refused")
            assert broker._adapter.reconnect() is False

        assert "Redis connection attempt 1 failed: Connection refused" in caplog.text
        assert "Failed to create new Redis connection: bad URI scheme" in caplog.text

    @pytest.mark.parametrize(
        "error",
        [OSError("socket closed"), ValueError("malformed reply")],
        ids=["socket-error", "malformed-reply"],
    )
    def test_ping_returns_false_on_a_socket_error_or_a_malformed_reply(
        self, broker, error
    ):
        with patch.object(broker._adapter.redis_instance, "ping", side_effect=error):
            assert broker._adapter.ping() is False

    def test_reconnect_retries_after_a_malformed_reply(self, broker):
        with (
            patch.object(
                broker._adapter.redis_instance,
                "ping",
                side_effect=[ValueError("malformed reply"), True],
            ),
            patch("redis.Redis.from_url", return_value=broker._adapter.redis_instance),
        ):
            assert broker._adapter.reconnect() is True

    def test_reconnect_lets_other_reconnect_errors_through(self, broker):
        """Reconnect catches only the ValueError `from_url()` raises for a bad URI."""
        with (
            patch.object(
                broker._adapter.redis_instance,
                "ping",
                side_effect=redis.ConnectionError("Connection refused"),
            ),
            patch(
                "redis.Redis.from_url",
                side_effect=redis.ConnectionError("from_url connected"),
            ),
        ):
            with pytest.raises(redis.ConnectionError, match="from_url connected"):
                broker._adapter.reconnect()

    def test_reconnect_lets_other_errors_through(self, broker):
        with patch.object(broker._adapter.redis_instance, "ping") as mock_ping:
            mock_ping.side_effect = RuntimeError("bug in ping")

            with pytest.raises(RuntimeError, match="bug in ping"):
                broker._adapter.reconnect()

    def test_calculate_message_counts_skips_keys_that_are_not_lists(
        self, broker, caplog
    ):
        broker.get_next("test_stream", "test_group")
        broker.get_next("another_stream", "another_group")
        broker.get_next("missing_stream", "missing_group")
        broker._adapter.redis_instance.set("test_stream", "not-a-list")
        broker._adapter.redis_instance.rpush("another_stream", "m1", "m2", "m3")

        caplog.clear()
        with caplog.at_level(logging.DEBUG):
            result = broker._adapter._calculate_message_counts()

        assert result == {"total_messages": 3}
        assert not [r for r in caplog.records if r.levelname == "DEBUG"]


@pytest.mark.redis
class TestRedisConsumerGroupInfo:
    def test_consumer_groups_aggregates_groups_across_streams(self, broker):
        broker.get_next("stream1", "shared_group")
        broker.get_next("stream2", "shared_group")
        broker.get_next("stream1", "unique_group")

        consumer_groups = broker._consumer_groups()

        assert sorted(consumer_groups) == ["shared_group", "unique_group"]

        shared_group_info = consumer_groups["shared_group"]
        assert "consumers" in shared_group_info
        assert "created_at" in shared_group_info
        assert "consumer_count" in shared_group_info
        assert isinstance(shared_group_info["consumers"], list)
        assert isinstance(shared_group_info["created_at"], float)
        assert shared_group_info["consumer_count"] == 0

        unique_group_info = consumer_groups["unique_group"]
        assert "consumers" in unique_group_info
        assert "created_at" in unique_group_info
        assert "consumer_count" in unique_group_info


@pytest.mark.redis
def test_redis_pubsub_broker_stores_name_domain_and_a_copy_of_config(test_domain):
    config = {"provider": "redis_pubsub", "URI": REDIS_URI}
    broker = RedisPubSubBroker("primary", test_domain, config)

    assert broker.name == "primary"
    assert broker.domain is test_domain
    assert broker.config == {"provider": "redis_pubsub", "URI": REDIS_URI}

    config["URI"] = "redis://elsewhere:6379/0"
    assert broker.config["URI"] == REDIS_URI
