import contextlib
import logging
from unittest.mock import call, patch

from protean.adapters.broker.inline import OperationState


def test_exception_during_ack_returns_false(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    message = {"foo": "bar"}

    identifier = broker.publish(stream, message)
    broker.get_next(stream, consumer_group)

    with patch.object(
        broker._adapter,
        "_is_in_flight_message",
        side_effect=Exception("Test exception"),
    ):
        result = broker.ack(stream, identifier, consumer_group)
        assert result is False


def test_exception_during_ack_cleanup_message_ownership_returns_false(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    message = {"foo": "bar"}

    identifier = broker.publish(stream, message)
    broker.get_next(stream, consumer_group)

    with patch.object(
        broker._adapter,
        "_cleanup_message_ownership",
        side_effect=Exception("Cleanup failed"),
    ):
        result = broker.ack(stream, identifier, consumer_group)
        assert result is False


def test_ack_operation_state_cleanup_on_exception(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    message = {"foo": "bar"}

    identifier = broker.publish(stream, message)
    broker.get_next(stream, consumer_group)

    with patch.object(
        broker._adapter,
        "_remove_in_flight_message",
        side_effect=Exception("Test exception"),
    ):
        result = broker.ack(stream, identifier, consumer_group)
        assert result is False

        state = broker._adapter._get_operation_state(consumer_group, identifier)
        assert state is None


def test_exception_during_ack_logger_error_still_returns_true(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    message = {"foo": "bar"}

    identifier = broker.publish(stream, message)
    broker.get_next(stream, consumer_group)

    with patch.object(
        logging.getLogger("protean.adapters.broker.inline"),
        "debug",
        side_effect=Exception("Logger failed"),
    ):
        with patch.object(
            logging.getLogger("protean.adapters.broker.inline"), "exception"
        ) as mock_exception:
            result = broker.ack(stream, identifier, consumer_group)
            assert result is True
            mock_exception.assert_called_once_with(
                "broker.inline.ack_log_failed", extra={"identifier": identifier}
            )


def test_timeout_warning_failure_is_reported_and_dead_letters_once(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"

    identifier = broker.publish(stream, {"foo": "bar"})
    assert broker.get_next(stream, consumer_group) is not None

    broker_logger = logging.getLogger("protean.adapters.broker.inline")
    with patch.object(broker_logger, "warning", side_effect=Exception("Logger failed")):
        with patch.object(broker_logger, "exception") as mock_exception:
            broker._adapter._cleanup_stale_messages(consumer_group, -1.0)

    mock_exception.assert_called_once_with(
        "broker.inline.timeout_log_failed", extra={"identifier": identifier}
    )
    assert identifier not in broker._adapter._in_flight[f"{stream}:{consumer_group}"]
    [entry] = broker.dlq_list([f"{stream}:dlq"])
    assert entry.original_id == identifier
    assert entry.failure_reason == "timeout"


def test_timeout_with_working_warning_reports_no_log_failure(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"

    broker.publish(stream, {"foo": "bar"})
    assert broker.get_next(stream, consumer_group) is not None

    with patch.object(
        logging.getLogger("protean.adapters.broker.inline"), "exception"
    ) as mock_exception:
        broker._adapter._cleanup_stale_messages(consumer_group, -1.0)

    assert [
        c
        for c in mock_exception.call_args_list
        if c.args and c.args[0] == "broker.inline.timeout_log_failed"
    ] == []
    assert len(broker.dlq_list([f"{stream}:dlq"])) == 1


def test_exception_during_nack_returns_false(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    message = {"foo": "bar"}

    identifier = broker.publish(stream, message)
    broker.get_next(stream, consumer_group)

    with patch.object(
        broker._adapter,
        "_get_in_flight_message",
        side_effect=Exception("Test exception"),
    ):
        result = broker.nack(stream, identifier, consumer_group)
        assert result is False


def test_exception_during_nack_operation_state_cleanup_on_exception(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    message = {"foo": "bar"}

    identifier = broker.publish(stream, message)
    broker.get_next(stream, consumer_group)

    with patch.object(
        broker._adapter, "_get_retry_count", side_effect=Exception("Test exception")
    ):
        result = broker.nack(stream, identifier, consumer_group)
        assert result is False

        state = broker._adapter._get_operation_state(consumer_group, identifier)
        assert state is None


def test_exception_during_nack_with_retry_returns_false(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    message = {"foo": "bar"}

    identifier = broker.publish(stream, message)
    broker.get_next(stream, consumer_group)

    with patch.object(
        broker._adapter,
        "_handle_nack_with_retry",
        side_effect=Exception("Retry failed"),
    ):
        # Ensure we trigger the retry path
        broker._adapter._max_retries = 3
        result = broker.nack(stream, identifier, consumer_group)
        assert result is False


def test_exception_during_nack_with_retry_store_failed_message_returns_false(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    message = {"foo": "bar"}

    identifier = broker.publish(stream, message)
    broker.get_next(stream, consumer_group)

    with patch.object(
        broker._adapter, "_store_failed_message", side_effect=Exception("Store failed")
    ):
        result = broker.nack(stream, identifier, consumer_group)
        assert result is False


def test_exception_during_nack_max_retries_exceeded_with_retry_message(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    message = {"foo": "bar"}

    broker._adapter._max_retries = 0
    broker._adapter._retry_delay = 0.01

    identifier = broker.publish(stream, message)
    broker.get_next(stream, consumer_group)

    with patch.object(
        broker._adapter,
        "_handle_nack_max_retries_exceeded",
        side_effect=Exception("Max retries failed"),
    ):
        result = broker.nack(stream, identifier, consumer_group)
        assert result is False


def test_exception_during_nack_max_retries_exceeded_with_simulated_condition(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    message = {"foo": "bar"}

    broker._adapter._max_retries = 0

    identifier = broker.publish(stream, message)
    broker.get_next(stream, consumer_group)

    with patch.object(
        broker._adapter, "_store_dlq_message", side_effect=Exception("DLQ failed")
    ):
        result = broker.nack(stream, identifier, consumer_group)
        assert result is False


def test_exception_during_nack_with_retry_logger_error_returns_false(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    message = {"foo": "bar"}

    identifier = broker.publish(stream, message)
    broker.get_next(stream, consumer_group)

    with patch.object(
        logging.getLogger("protean.adapters.broker.inline"),
        "debug",
        side_effect=Exception("Logger failed"),
    ):
        result = broker.nack(stream, identifier, consumer_group)
        assert result is True


def test_exception_during_requeue_failed_messages_returns_none(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"

    with patch.object(
        broker._adapter,
        "_get_retry_ready_messages",
        side_effect=Exception("Get ready failed"),
    ):
        with patch.object(
            logging.getLogger("protean.adapters.broker.inline"), "error"
        ) as mock_error:
            broker._adapter._requeue_failed_messages(stream, consumer_group)
            mock_error.assert_called()


def test_exception_during_requeue_messages_returns_none(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"

    broker._adapter._failed_messages[f"{stream}:{consumer_group}"] = [
        ("id1", {"data": 1}, 1, 0)  # Past retry time
    ]

    with patch.object(
        broker._adapter, "_requeue_messages", side_effect=Exception("Requeue failed")
    ):
        with patch.object(
            logging.getLogger("protean.adapters.broker.inline"), "error"
        ) as mock_error:
            broker._adapter._requeue_failed_messages(stream, consumer_group)
            mock_error.assert_called()


def test_exception_during_mixed_scenarios(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    message = {"foo": "bar"}

    identifier = broker.publish(stream, message)
    broker.get_next(stream, consumer_group)

    fake_group = "fake_group"
    result = broker.ack(stream, identifier, fake_group)
    assert result is False

    fake_id = "fake_id"
    result = broker.nack(stream, fake_id, consumer_group)
    assert result is False


def test_validate_message_ownership_exception_handling(broker):
    result = broker._adapter._validate_message_ownership(None, None)
    assert result is False

    result = broker._adapter._validate_message_ownership("", "")
    assert result is False

    result = broker._adapter._validate_message_ownership("valid_id", "consumer_group")
    assert result is False


def test_get_retry_count_exception_handling(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    identifier = "test_id"

    count = broker._adapter._get_retry_count(stream, consumer_group, identifier)
    assert count == 0

    count = broker._adapter._get_retry_count(None, None, None)
    assert count == 0


def test_cleanup_stale_messages_exception_in_processing(broker):
    consumer_group = "test_consumer_group"

    broker._adapter._in_flight["invalid:group"] = "not_a_dict"

    broker._adapter._cleanup_stale_messages(consumer_group, 1.0)


def test_requeue_messages_exception_handling(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"

    broker._adapter._requeue_messages(stream, consumer_group, [])

    with contextlib.suppress(Exception):
        broker._adapter._requeue_messages(stream, consumer_group, None)


def test_remove_failed_message_exception_handling(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    identifier = "test_id"

    broker._adapter._remove_failed_message(stream, consumer_group, identifier)

    group_key = f"{stream}:{consumer_group}"
    broker._adapter._failed_messages[group_key] = None

    with contextlib.suppress(Exception):
        broker._adapter._remove_failed_message(stream, consumer_group, identifier)


def test_get_in_flight_message_nonexistent(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    identifier = "non_existent"

    result = broker._adapter._get_in_flight_message(stream, consumer_group, identifier)
    assert result is None


def test_handle_nacked_message_for_ack_not_found(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    identifier = "test_msg"

    result = broker._adapter._handle_nacked_message_for_ack(
        stream, consumer_group, identifier
    )
    assert result is False

    group_key = f"{stream}:{consumer_group}"
    broker._adapter._failed_messages[group_key] = None  # Invalid data to cause error

    with patch.object(logging.getLogger("protean.adapters.broker.inline"), "error"):
        result = broker._adapter._handle_nacked_message_for_ack(
            stream, consumer_group, identifier
        )
        assert result is False


def test_error_handling_invalid_stream(broker):
    consumer_group = "test_consumer_group"

    result = broker.get_next(None, consumer_group)
    assert result is None

    result = broker.get_next("", consumer_group)
    assert result is None

    result = broker.ack(None, "id", consumer_group)
    assert result is False

    result = broker.nack("", "id", consumer_group)
    assert result is False


def test_stream_cleanup_behavior(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"

    identifier = broker.publish(stream, {"test": "data"})
    broker.get_next(stream, consumer_group)
    broker.ack(stream, identifier, consumer_group)

    assert stream in broker._adapter._messages

    group_key = f"{stream}:{consumer_group}"
    assert group_key in broker._adapter._consumer_groups


BROKER_LOGGER = logging.getLogger("protean.adapters.broker.inline")


def _deliver(broker, stream="test_stream", consumer_group="test_consumer_group"):
    identifier = broker.publish(stream, {"foo": "bar"})
    assert broker.get_next(stream, consumer_group) is not None
    return identifier


def test_nack_retry_debug_failure_is_reported_as_nack_log_failed(broker):
    identifier = _deliver(broker)

    with patch.object(BROKER_LOGGER, "debug", side_effect=Exception("Logger failed")):
        with patch.object(BROKER_LOGGER, "exception") as mock_exception:
            assert broker.nack("test_stream", identifier, "test_consumer_group")

    mock_exception.assert_called_once_with(
        "broker.inline.nack_log_failed", extra={"identifier": identifier}
    )


def test_dead_letter_warning_failure_is_reported_as_nack_log_failed(broker):
    broker._adapter._max_retries = 0
    identifier = _deliver(broker)

    with patch.object(BROKER_LOGGER, "warning", side_effect=Exception("Logger failed")):
        with patch.object(BROKER_LOGGER, "exception") as mock_exception:
            assert broker.nack("test_stream", identifier, "test_consumer_group")

    mock_exception.assert_called_once_with(
        "broker.inline.nack_log_failed", extra={"identifier": identifier}
    )
    assert len(broker.dlq_list(["test_stream:dlq"])) == 1


def test_discard_warning_failure_is_reported_as_nack_log_failed(broker):
    broker._adapter._max_retries = 0
    broker._adapter._enable_dlq = False
    identifier = _deliver(broker)

    with patch.object(BROKER_LOGGER, "warning", side_effect=Exception("Logger failed")):
        with patch.object(BROKER_LOGGER, "exception") as mock_exception:
            assert broker.nack("test_stream", identifier, "test_consumer_group")

    mock_exception.assert_called_once_with(
        "broker.inline.nack_log_failed", extra={"identifier": identifier}
    )


def test_repeated_nack_debug_failure_is_reported_and_keeps_the_nacked_state(broker):
    broker._adapter._retry_delay = 60.0
    identifier = _deliver(broker)
    assert broker.nack("test_stream", identifier, "test_consumer_group") is True

    with patch.object(BROKER_LOGGER, "debug", side_effect=Exception("Logger failed")):
        with patch.object(BROKER_LOGGER, "exception") as mock_exception:
            assert (
                broker.nack("test_stream", identifier, "test_consumer_group") is False
            )

    mock_exception.assert_called_once_with(
        "broker.inline.nack_log_failed", extra={"identifier": identifier}
    )
    assert (
        broker._adapter._get_operation_state("test_consumer_group", identifier)
        == OperationState.NACKED
    )


def test_repeated_ack_debug_failure_is_reported_as_ack_log_failed(broker):
    identifier = _deliver(broker)
    assert broker.ack("test_stream", identifier, "test_consumer_group") is True

    with patch.object(BROKER_LOGGER, "debug", side_effect=Exception("Logger failed")):
        with patch.object(BROKER_LOGGER, "exception") as mock_exception:
            assert broker.ack("test_stream", identifier, "test_consumer_group") is False

    mock_exception.assert_called_once_with(
        "broker.inline.ack_log_failed", extra={"identifier": identifier}
    )


def test_ack_of_a_nacked_message_reports_each_failed_debug_as_ack_log_failed(broker):
    broker._adapter._retry_delay = 60.0
    identifier = _deliver(broker)
    assert broker.nack("test_stream", identifier, "test_consumer_group") is True

    with patch.object(BROKER_LOGGER, "debug", side_effect=Exception("Logger failed")):
        with patch.object(BROKER_LOGGER, "exception") as mock_exception:
            assert broker.ack("test_stream", identifier, "test_consumer_group") is True

    # The "previously nacked", "moved back to in-flight" and "acknowledged" logs.
    assert (
        mock_exception.call_args_list
        == [call("broker.inline.ack_log_failed", extra={"identifier": identifier})] * 3
    )


def test_ack_warning_failure_on_an_undelivered_message_returns_false(broker):
    _deliver(broker)

    with patch.object(BROKER_LOGGER, "warning", side_effect=Exception("Logger failed")):
        with patch.object(BROKER_LOGGER, "exception") as mock_exception:
            assert broker.ack("test_stream", "missing", "test_consumer_group") is False

    mock_exception.assert_called_once_with(
        "broker.inline.ack_log_failed", extra={"identifier": "missing"}
    )


def test_dlq_replay_info_failure_is_reported_and_returns_true(broker):
    broker._adapter._max_retries = 0
    identifier = _deliver(broker)
    assert broker.nack("test_stream", identifier, "test_consumer_group") is True
    [entry] = broker.dlq_list(["test_stream:dlq"])

    with patch.object(BROKER_LOGGER, "info", side_effect=Exception("Logger failed")):
        with patch.object(BROKER_LOGGER, "exception") as mock_exception:
            assert broker.dlq_replay("test_stream:dlq", entry.dlq_id, "test_stream")

    mock_exception.assert_called_once_with(
        "broker.inline.dlq_replay_log_failed", extra={"identifier": entry.dlq_id}
    )
    assert broker.dlq_depth("test_stream:dlq") == 0


def test_retry_and_dead_letter_messages_render_their_arguments(broker, caplog):
    broker._adapter._max_retries = 1
    broker._adapter._retry_delay = 0
    identifier = _deliver(broker)

    with caplog.at_level(logging.DEBUG, logger=BROKER_LOGGER.name):
        assert broker.nack("test_stream", identifier, "test_consumer_group") is True
        assert broker.get_next("test_stream", "test_consumer_group") is not None
        assert broker.nack("test_stream", identifier, "test_consumer_group") is True

    messages = [record.getMessage() for record in caplog.records]
    assert f"Message '{identifier}' nacked, retry 1/1 in 0.00s" in messages
    assert f"Message '{identifier}' moved to DLQ after 1 retries" in messages
