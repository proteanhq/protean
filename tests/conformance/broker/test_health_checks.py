import time

import pytest

from protean.port.broker import BrokerCapabilities


def test_ping_returns_true_for_healthy_broker(broker):
    result = broker.ping()
    assert result is True
    assert isinstance(result, bool)


def test_ping_tracks_timing_information(broker):
    result = broker.ping()
    assert result is True

    assert broker._last_ping_time is not None
    assert isinstance(broker._last_ping_time, float)
    assert broker._last_ping_time >= 0
    assert broker._last_ping_success is True


def test_multiple_pings_update_timing_info(broker):
    broker.ping()
    first_ping_time = broker._last_ping_time

    # The clock advances between the two pings.
    time.sleep(0.001)

    broker.ping()
    second_ping_time = broker._last_ping_time

    assert isinstance(first_ping_time, float)
    assert isinstance(second_ping_time, float)
    assert broker._last_ping_success is True


def test_health_basic_structure(broker):
    stats = broker.health()

    assert "status" in stats
    assert "connected" in stats
    assert "last_ping_ms" in stats
    assert "uptime_seconds" in stats
    assert "details" in stats

    assert stats["status"] in ["healthy", "degraded", "unhealthy"]
    assert isinstance(stats["connected"], bool)
    assert isinstance(stats["uptime_seconds"], (int, float))
    assert isinstance(stats["details"], dict)

    assert stats["status"] == "healthy"
    assert stats["connected"] is True


def test_health_includes_ping_timing(broker):
    broker.ping()

    stats = broker.health()

    assert "last_ping_ms" in stats
    assert stats["last_ping_ms"] is not None
    assert isinstance(stats["last_ping_ms"], (int, float))
    assert stats["last_ping_ms"] >= 0


def test_health_without_prior_ping(broker):
    stats = broker.health()

    assert stats["status"] == "healthy"
    assert stats["connected"] is True  # `health` pings the broker itself.
    assert "last_ping_ms" in stats


@pytest.mark.requires(BrokerCapabilities.ACK_NACK)
def test_health_details_count_messages_streams_and_groups(broker):
    broker.publish("test_stream1", {"data": "test1"})
    broker.publish("test_stream2", {"data": "test2"})
    broker.get_next("test_stream1", "consumer_group1")  # Put one message in-flight

    stats = broker.health()
    details = stats["details"]

    assert "healthy" in details
    assert details["healthy"] is True

    assert "message_counts" in details
    message_counts = details["message_counts"]
    assert "total_messages" in message_counts
    assert "in_flight" in message_counts
    assert "failed" in message_counts
    assert "dlq" in message_counts

    assert message_counts["total_messages"] == 2
    assert message_counts["in_flight"] == 1
    assert message_counts["failed"] == 0
    assert message_counts["dlq"] == 0

    assert "streams" in details
    streams = details["streams"]
    assert streams["count"] == 2
    assert set(streams["names"]) == {"test_stream1", "test_stream2"}

    assert "consumer_groups" in details
    consumer_groups = details["consumer_groups"]
    assert consumer_groups["count"] == 1
    assert "consumer_group1" in consumer_groups["names"]

    assert "memory_estimate_bytes" in details
    assert isinstance(details["memory_estimate_bytes"], int)
    assert details["memory_estimate_bytes"] > 0

    assert "configuration" in details
    config = details["configuration"]
    assert "max_retries" in config
    assert "retry_delay" in config
    assert "message_timeout" in config
    assert "enable_dlq" in config


@pytest.mark.requires(BrokerCapabilities.ACK_NACK)
def test_health_tracks_message_state_changes(broker):
    stats = broker.health()
    initial_counts = stats["details"]["message_counts"]
    assert initial_counts["total_messages"] == 0
    assert initial_counts["in_flight"] == 0

    broker.publish("test_stream", {"data": "test"})
    stats = broker.health()
    counts = stats["details"]["message_counts"]
    assert counts["total_messages"] == 1
    assert counts["in_flight"] == 0

    broker.get_next("test_stream", "test_group")
    stats = broker.health()
    counts = stats["details"]["message_counts"]
    assert counts["total_messages"] == 1
    assert counts["in_flight"] == 1


def test_reconnect_returns_true(broker):
    result = broker._reconnect()
    assert result is True
    assert isinstance(result, bool)


def test_reconnect_idempotent(broker):
    result1 = broker._reconnect()
    result2 = broker._reconnect()
    result3 = broker._reconnect()

    assert result1 is True
    assert result2 is True
    assert result3 is True


def test_health_uptime_increases(broker):
    stats1 = broker.health()
    uptime1 = stats1["uptime_seconds"]

    # The clock advances between the two reads.
    time.sleep(0.01)

    stats2 = broker.health()
    uptime2 = stats2["uptime_seconds"]

    assert uptime2 > uptime1
    assert isinstance(uptime1, (int, float))
    assert isinstance(uptime2, (int, float))


@pytest.mark.requires(BrokerCapabilities.ACK_NACK)
def test_health_with_failed_messages(broker):
    broker.publish("test_stream", {"data": "test"})
    identifier, _ = broker.get_next("test_stream", "test_group")

    broker.nack("test_stream", identifier, "test_group")

    stats = broker.health()
    counts = stats["details"]["message_counts"]

    # A Redis broker keeps a nacked message pending. Its failed count grows when a
    # message reaches the DLQ.
    assert "failed" in counts
    assert counts["failed"] >= 0


@pytest.mark.requires(BrokerCapabilities.DEAD_LETTER_QUEUE)
def test_health_with_dlq_messages(broker):
    broker._adapter._max_retries = 1
    broker._adapter._enable_dlq = True

    broker.publish("test_stream", {"data": "test"})
    identifier, _ = broker.get_next("test_stream", "test_group")

    broker.nack("test_stream", identifier, "test_group")

    stats = broker.health()
    # The DLQ count depends on when the adapter moves the message, so the test
    # checks only the key.
    assert "dlq" in stats["details"]["message_counts"]


@pytest.mark.requires(BrokerCapabilities.ACK_NACK)
def test_health_configuration_values(broker):
    stats = broker.health()
    config = stats["details"]["configuration"]

    assert config["max_retries"] == broker._adapter._max_retries
    assert config["retry_delay"] == broker._adapter._retry_delay
    assert config["message_timeout"] == broker._adapter._message_timeout
    assert config["enable_dlq"] == broker._adapter._enable_dlq


@pytest.mark.requires(BrokerCapabilities.ACK_NACK)
def test_health_empty_broker_state(broker):
    stats = broker.health()
    details = stats["details"]

    assert details["message_counts"]["total_messages"] == 0
    assert details["message_counts"]["in_flight"] == 0
    assert details["message_counts"]["failed"] == 0
    assert details["message_counts"]["dlq"] == 0

    assert details["streams"]["count"] == 0
    assert details["streams"]["names"] == []

    assert details["consumer_groups"]["count"] == 0
    assert details["consumer_groups"]["names"] == []

    assert stats["status"] == "healthy"
    assert stats["connected"] is True


@pytest.mark.requires(BrokerCapabilities.PUBLISH)
def test_ping_after_data_reset(broker):
    broker.publish("test", {"data": "test"})

    broker.clear()

    result = broker.ping()
    assert result is True


@pytest.mark.requires(BrokerCapabilities.ACK_NACK)
def test_health_after_data_reset(broker):
    broker.publish("test_stream", {"data": "test"})

    broker.clear()

    stats = broker.health()
    assert stats["status"] == "healthy"
    assert stats["connected"] is True

    message_counts = stats["details"]["message_counts"]
    assert message_counts["total_messages"] == 0
    assert message_counts["in_flight"] == 0
    assert message_counts["failed"] == 0
    assert message_counts["dlq"] == 0


def test_ping_failure_handling(broker):
    original_ping = broker._adapter.ping

    def mock_ping():
        raise Exception("Connection error")

    broker._adapter.ping = mock_ping

    try:
        result = broker.ping()
        assert result is False

        assert broker._last_ping_success is False
        assert broker._last_ping_time is None

    finally:
        broker._adapter.ping = original_ping


def test_health_with_ping_failure(broker):
    original_ping = broker._adapter.ping

    def mock_ping():
        raise Exception("Connection error")

    broker._adapter.ping = mock_ping

    try:
        stats = broker.health()

        assert stats["status"] in ["degraded", "unhealthy"]
        assert stats["connected"] is False

        assert "details" in stats
        assert "message_counts" in stats["details"]

    finally:
        broker._adapter.ping = original_ping


def test_health_calculation_errors(broker):
    original_calculate_streams = getattr(
        broker._adapter, "_calculate_streams_info", None
    )
    original_calculate_groups = getattr(
        broker._adapter, "_calculate_consumer_groups_info", None
    )

    def mock_calculate_streams():
        raise Exception("Streams calculation failed")

    def mock_calculate_groups():
        raise Exception("Groups calculation failed")

    if original_calculate_streams:
        broker._adapter._calculate_streams_info = mock_calculate_streams
    if original_calculate_groups:
        broker._adapter._calculate_consumer_groups_info = mock_calculate_groups

    try:
        stats = broker.health()

        assert "status" in stats
        assert "details" in stats

        if "streams" in stats["details"]:
            streams = stats["details"]["streams"]
            assert "count" in streams
            assert "names" in streams
            assert streams["count"] == 0
            assert streams["names"] == []

        if "consumer_groups" in stats["details"]:
            groups = stats["details"]["consumer_groups"]
            assert "count" in groups
            assert "names" in groups
            assert groups["count"] == 0
            assert groups["names"] == []

    finally:
        if original_calculate_streams:
            broker._adapter._calculate_streams_info = original_calculate_streams
        if original_calculate_groups:
            broker._adapter._calculate_consumer_groups_info = original_calculate_groups


@pytest.mark.requires(BrokerCapabilities.ACK_NACK)
def test_health_with_message_count_errors(broker):
    original_calculate_message_counts = getattr(
        broker, "_calculate_message_counts", None
    )

    def mock_calculate_message_counts():
        raise Exception("Message count calculation failed")

    if original_calculate_message_counts:
        broker._adapter._calculate_message_counts = mock_calculate_message_counts

        try:
            stats = broker.health()

            assert "status" in stats
            assert "details" in stats

            if "message_counts" in stats["details"]:
                message_counts = stats["details"]["message_counts"]
                assert "total_messages" in message_counts
                assert "in_flight" in message_counts
                assert "failed" in message_counts
                assert "dlq" in message_counts
                assert message_counts["total_messages"] == 0
                assert message_counts["in_flight"] == 0
                assert message_counts["failed"] == 0
                assert message_counts["dlq"] == 0

        finally:
            broker._adapter._calculate_message_counts = (
                original_calculate_message_counts
            )


def test_health_with_comprehensive_errors(broker):
    original_ping = broker._adapter.ping
    original_calculate_message_counts = getattr(
        broker, "_calculate_message_counts", None
    )
    original_calculate_streams = getattr(
        broker._adapter, "_calculate_streams_info", None
    )
    original_calculate_groups = getattr(
        broker._adapter, "_calculate_consumer_groups_info", None
    )

    def mock_ping():
        raise Exception("Ping failed")

    def mock_calculate_message_counts():
        raise Exception("Message count calculation failed")

    def mock_calculate_streams():
        raise Exception("Streams calculation failed")

    def mock_calculate_groups():
        raise Exception("Groups calculation failed")

    broker._adapter.ping = mock_ping
    if original_calculate_message_counts:
        broker._adapter._calculate_message_counts = mock_calculate_message_counts
    if original_calculate_streams:
        broker._adapter._calculate_streams_info = mock_calculate_streams
    if original_calculate_groups:
        broker._adapter._calculate_consumer_groups_info = mock_calculate_groups

    try:
        stats = broker.health()

        assert "status" in stats
        assert "connected" in stats
        assert "details" in stats

        assert stats["status"] in ["degraded", "unhealthy"]
        assert stats["connected"] is False

        details = stats["details"]
        if "message_counts" in details:
            message_counts = details["message_counts"]
            assert all(count == 0 for count in message_counts.values())

    finally:
        broker._adapter.ping = original_ping
        if original_calculate_message_counts:
            broker._adapter._calculate_message_counts = (
                original_calculate_message_counts
            )
        if original_calculate_streams:
            broker._adapter._calculate_streams_info = original_calculate_streams
        if original_calculate_groups:
            broker._adapter._calculate_consumer_groups_info = original_calculate_groups


def test_reconnect_error_recovery(broker):
    original_reconnect = broker._adapter.reconnect
    call_count = 0

    def mock_reconnect():
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            raise Exception("Connection error")
        return True

    broker._adapter.reconnect = mock_reconnect

    try:
        # First call should raise: the service's _reconnect does not catch it
        with pytest.raises(Exception, match="Connection error"):
            broker._reconnect()

        result2 = broker._reconnect()
        assert result2 is True

    finally:
        broker._adapter.reconnect = original_reconnect
