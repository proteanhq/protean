from unittest.mock import patch

import pytest

from protean.infra.broker import is_connection_error
from protean.port.broker import BrokerCapabilities


def test_connection_error_detection_common_patterns(broker):
    connection_errors = [
        Exception("Connection refused"),
        Exception("Connection timeout"),
        Exception("Network unreachable"),
        Exception("Connection reset by peer"),
        Exception("Broken pipe"),
        Exception("Socket error"),
        ConnectionError("Connection failed"),
        TimeoutError("Operation timed out"),
    ]

    for error in connection_errors:
        result = is_connection_error(error)
        assert result is True, f"Should detect '{error}' as connection error"


def test_connection_error_detection_non_connection_errors(broker):
    non_connection_errors = [
        Exception("Invalid data format"),
        ValueError("Invalid input"),
        KeyError("Missing key"),
        AttributeError("No such attribute"),
        Exception("Permission denied"),
        Exception("File not found"),
    ]

    for error in non_connection_errors:
        result = is_connection_error(error)
        assert result is False, f"Should not detect '{error}' as connection error"


@pytest.mark.requires(BrokerCapabilities.PUBLISH)
def test_publish_with_connection_error_and_recovery(broker):
    stream = "test_stream"
    message = {"data": "test"}

    original_publish = broker._adapter.publish
    call_count = 0

    def mock_publish(stream, message):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            raise ConnectionError("Connection lost")
        else:
            return original_publish(stream, message)

    with (
        patch.object(broker._adapter, "publish", side_effect=mock_publish),
        patch.object(broker._adapter, "reconnect", return_value=True),
    ):
        identifier = broker.publish(stream, message)
        assert identifier is not None
        assert isinstance(identifier, str)
        assert call_count == 2  # The failed call, then the retry.


@pytest.mark.requires(BrokerCapabilities.PUBLISH)
def test_publish_with_connection_error_recovery_fails(broker):
    stream = "test_stream"
    message = {"data": "test"}

    with (
        patch.object(
            broker._adapter, "publish", side_effect=ConnectionError("Connection lost")
        ),
        patch.object(broker._adapter, "reconnect", return_value=False),
    ):
        with pytest.raises(ConnectionError, match="Connection lost"):
            broker.publish(stream, message)


@pytest.mark.requires(BrokerCapabilities.PUBLISH)
def test_publish_with_non_connection_error_no_retry(broker):
    stream = "test_stream"
    message = {"data": "test"}

    call_count = 0

    def mock_publish(stream, message):
        nonlocal call_count
        call_count += 1
        raise ValueError("Invalid data format")

    with patch.object(broker._adapter, "publish", side_effect=mock_publish):
        with pytest.raises(ValueError, match="Invalid data format"):
            broker.publish(stream, message)

        assert call_count == 1


@pytest.mark.requires(BrokerCapabilities.CONSUMER_GROUPS)
def test_get_next_with_connection_error_and_recovery(broker):
    stream = "test_stream"
    consumer_group = "test_group"

    broker.publish(stream, {"data": "test"})

    # `get_next` calls the adapter's `read`. The patch raises on the first call
    # and returns the real result on the retry.
    original_read = broker._adapter.read
    call_count = 0

    def mock_read(stream, consumer_group, limit, *, new_messages=False):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            raise ConnectionError("Connection lost")
        else:
            return original_read(
                stream, consumer_group, limit, new_messages=new_messages
            )

    with (
        patch.object(broker._adapter, "read", side_effect=mock_read),
        patch.object(broker._adapter, "reconnect", return_value=True),
    ):
        result = broker.get_next(stream, consumer_group)
        assert result is not None
        assert call_count == 2  # The failed call, then the retry.


@pytest.mark.requires(BrokerCapabilities.CONSUMER_GROUPS)
def test_get_next_with_connection_error_recovery_fails(broker):
    stream = "test_stream"
    consumer_group = "test_group"

    with (
        patch.object(
            broker._adapter, "read", side_effect=ConnectionError("Connection lost")
        ),
        patch.object(broker._adapter, "reconnect", return_value=False),
    ):
        with pytest.raises(ConnectionError, match="Connection lost"):
            broker.get_next(stream, consumer_group)


@pytest.mark.requires(BrokerCapabilities.CONSUMER_GROUPS)
def test_get_next_with_non_connection_error_no_retry(broker):
    stream = "test_stream"
    consumer_group = "test_group"

    call_count = 0

    def mock_read(stream, consumer_group, limit, *, new_messages=False):
        nonlocal call_count
        call_count += 1
        raise ValueError("Invalid consumer group")

    with patch.object(broker._adapter, "read", side_effect=mock_read):
        with pytest.raises(ValueError, match="Invalid consumer group"):
            broker.get_next(stream, consumer_group)

        assert call_count == 1


def test_reconnect_called_explicitly(broker):
    result = broker._reconnect()
    assert result is True
    assert isinstance(result, bool)


def test_reconnect_on_service_and_adapter(broker):
    result = broker._reconnect()
    assert result is True

    assert broker._adapter.reconnect() is True


@pytest.mark.requires(BrokerCapabilities.CONSUMER_GROUPS)
def test_connection_resilience_preserves_message_integrity(broker):
    stream = "test_stream"
    consumer_group = "test_group"
    original_message = {"data": "test", "id": 123, "complex": {"nested": "value"}}

    original_publish = broker._adapter.publish
    call_count = 0

    def mock_publish(stream, message):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            assert message == original_message
            raise ConnectionError("Connection lost")
        else:
            assert message == original_message
            return original_publish(stream, message)

    with (
        patch.object(broker._adapter, "publish", side_effect=mock_publish),
        patch.object(broker._adapter, "reconnect", return_value=True),
    ):
        identifier = broker.publish(stream, original_message)
        assert identifier is not None

        _retrieved_id, retrieved_message = broker.get_next(stream, consumer_group)
        assert retrieved_message == original_message


def test_connection_error_detection_case_insensitive(broker):
    case_variations = [
        Exception("CONNECTION REFUSED"),
        Exception("Connection TIMEOUT"),
        Exception("network UNREACHABLE"),
        Exception("SOCKET ERROR"),
        Exception("Broken PIPE"),
    ]

    for error in case_variations:
        result = is_connection_error(error)
        assert result is True, (
            f"Should detect '{error}' as connection error (case insensitive)"
        )


@pytest.mark.requires(BrokerCapabilities.PUBLISH)
def test_multiple_connection_errors_handled_gracefully(broker):
    stream = "test_stream"
    message1 = {"id": 1}
    message2 = {"id": 2}

    call_count = 0

    def mock_publish(stream, message):
        nonlocal call_count
        call_count += 1
        if message["id"] == 1 and call_count == 1:
            raise ConnectionError("First connection error")
        else:
            return f"id-{message['id']}"

    with (
        patch.object(broker._adapter, "publish", side_effect=mock_publish),
        patch.object(broker._adapter, "reconnect", return_value=True),
    ):
        id1 = broker.publish(stream, message1)
        assert id1 == "id-1"

        id2 = broker.publish(stream, message2)
        assert id2 == "id-2"

        # The failed call and the retry for message1, then one call for message2.
        assert call_count == 3


@pytest.mark.requires(BrokerCapabilities.PUBLISH)
def test_connection_error_logging(broker):
    with pytest.raises(Exception):
        original_publish = broker._adapter.publish
        original_reconnect = broker._adapter.reconnect

        def mock_publish(stream, message):
            raise ConnectionError("Connection lost")

        broker._adapter.publish = mock_publish

        broker._adapter.reconnect = lambda: False

        try:
            broker.publish("test_stream", {"data": "test"})
        finally:
            broker._adapter.publish = original_publish
            broker._adapter.reconnect = original_reconnect


def test_ping_with_connection_error(broker):
    original_ping = broker._adapter.ping

    def mock_ping():
        raise ConnectionError("Connection refused")

    broker._adapter.ping = mock_ping

    try:
        result = broker.ping()
        assert result is False
    finally:
        broker._adapter.ping = original_ping


@pytest.mark.requires(BrokerCapabilities.ACK_NACK)
def test_health_stats_with_calculation_errors(broker):
    original_calculate_message_counts = getattr(
        broker._adapter, "_calculate_message_counts", None
    )

    def mock_calculate_message_counts():
        raise Exception("Calculation failed")

    if original_calculate_message_counts:
        broker._adapter._calculate_message_counts = mock_calculate_message_counts

        try:
            stats = broker.health()
            assert "status" in stats
            assert "connected" in stats
            assert "details" in stats

            if "message_counts" in stats["details"]:
                message_counts = stats["details"]["message_counts"]
                assert "total_messages" in message_counts
                assert "in_flight" in message_counts
                assert "failed" in message_counts
                assert "dlq" in message_counts

        finally:
            broker._adapter._calculate_message_counts = (
                original_calculate_message_counts
            )


@pytest.mark.requires(BrokerCapabilities.CONSUMER_GROUPS)
def test_message_deserialization_errors(broker):
    stream = "test_stream"
    consumer_group = "test_group"

    broker.publish(stream, {"data": "test"})

    original_deserialize = getattr(broker._adapter, "_deserialize_message", None)

    # The inline broker has no `_deserialize_message`, so it runs only the plain
    # `get_next` branch.
    if original_deserialize:
        call_count = 0

        def mock_deserialize(fields):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                raise ValueError("Deserialization failed")
            return original_deserialize(fields)

        broker._adapter._deserialize_message = mock_deserialize

        try:
            result = broker.get_next(stream, consumer_group)
            assert result is None or isinstance(result, tuple)
        finally:
            broker._adapter._deserialize_message = original_deserialize
    else:
        result = broker.get_next(stream, consumer_group)
        assert result is not None


def test_data_reset_error_handling(broker):
    # On the inline broker this test only calls `clear()`. On Redis the test also
    # covers the error handling inside `clear()`.
    try:
        broker.clear()
        assert True
    except Exception as e:
        pytest.fail(f"clear() should handle exceptions internally, but got: {e}")


def test_reconnect_with_multiple_failures(broker):
    original_reconnect = broker._adapter.reconnect
    call_count = 0

    def mock_reconnect():
        nonlocal call_count
        call_count += 1
        return not call_count <= 2

    broker._adapter.reconnect = mock_reconnect

    try:
        result1 = broker._reconnect()
        assert result1 is False

        result2 = broker._reconnect()
        assert result2 is False

        result3 = broker._reconnect()
        assert result3 is True

    finally:
        broker._adapter.reconnect = original_reconnect
