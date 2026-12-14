"""InlineBroker keeps its state and its results when every log record raises.

A real ``logging.Filter`` on the broker's logger raises for each record, so the
log call and the report of its failure both raise.
"""

import logging
from unittest.mock import patch

import pytest

from protean.adapters.broker.inline import OperationState

STREAM = "test_stream"
GROUP = "test_consumer_group"
GROUP_KEY = f"{STREAM}:{GROUP}"
DLQ_STREAM = f"{STREAM}:dlq"


class _RaiseOnEveryRecord(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        raise RuntimeError("logging failed")


@pytest.fixture
def failing_logging():
    broker_logger = logging.getLogger("protean.adapters.broker.inline")
    level = broker_logger.level
    log_filter = _RaiseOnEveryRecord()
    broker_logger.setLevel(logging.DEBUG)
    broker_logger.addFilter(log_filter)
    yield
    broker_logger.removeFilter(log_filter)
    broker_logger.setLevel(level)


def _deliver(broker):
    identifier = broker.publish(STREAM, {"foo": "bar"})
    assert broker.get_next(STREAM, GROUP) is not None
    return identifier


def test_the_filter_raises_for_a_broker_log_call(failing_logging):
    with pytest.raises(RuntimeError, match="logging failed"):
        logging.getLogger("protean.adapters.broker.inline").debug("probe")


def test_ack_returns_true_and_keeps_the_acknowledged_state(broker, failing_logging):
    identifier = _deliver(broker)

    assert broker.ack(STREAM, identifier, GROUP) is True

    assert identifier not in broker._adapter._in_flight[GROUP_KEY]
    assert (
        broker._adapter._get_operation_state(GROUP, identifier)
        == OperationState.ACKNOWLEDGED
    )


def test_a_repeated_ack_keeps_the_acknowledged_state(broker, failing_logging):
    identifier = _deliver(broker)
    assert broker.ack(STREAM, identifier, GROUP) is True

    assert broker.ack(STREAM, identifier, GROUP) is False

    assert (
        broker._adapter._get_operation_state(GROUP, identifier)
        == OperationState.ACKNOWLEDGED
    )


def test_ack_of_a_nacked_message_settles_it(broker, failing_logging):
    broker._adapter._retry_delay = 60.0
    identifier = _deliver(broker)
    assert broker.nack(STREAM, identifier, GROUP) is True

    assert broker.ack(STREAM, identifier, GROUP) is True

    assert identifier not in broker._adapter._in_flight[GROUP_KEY]
    assert broker._adapter._failed_messages[GROUP_KEY] == []
    assert broker.ack(STREAM, identifier, GROUP) is False


def test_nack_past_the_retry_limit_writes_one_dlq_entry(broker, failing_logging):
    broker._adapter._max_retries = 0
    identifier = _deliver(broker)

    assert broker.nack(STREAM, identifier, GROUP) is True

    assert identifier not in broker._adapter._in_flight[GROUP_KEY]
    assert not broker._adapter._validate_message_ownership(identifier, GROUP)
    [entry] = broker.dlq_list([DLQ_STREAM])
    assert entry.original_id == identifier


def test_nack_past_the_retry_limit_without_a_dlq_settles_it(broker, failing_logging):
    broker._adapter._max_retries = 0
    broker._adapter._enable_dlq = False
    identifier = _deliver(broker)

    assert broker.nack(STREAM, identifier, GROUP) is True

    assert identifier not in broker._adapter._in_flight[GROUP_KEY]
    assert (
        broker._adapter._get_operation_state(GROUP, identifier) == OperationState.FAILED
    )


def test_a_timed_out_message_is_dead_lettered_once(broker, failing_logging):
    identifier = _deliver(broker)

    broker._adapter._cleanup_stale_messages(GROUP, -1.0)
    broker._adapter._cleanup_stale_messages(GROUP, -1.0)

    assert identifier not in broker._adapter._in_flight[GROUP_KEY]
    [entry] = broker.dlq_list([DLQ_STREAM])
    assert entry.failure_reason == "timeout"


def test_a_failing_timeout_warning_reports_timeout_log_failed(broker):
    identifier = _deliver(broker)
    broker_logger = logging.getLogger("protean.adapters.broker.inline")

    with (
        patch.object(broker_logger, "warning", side_effect=RuntimeError("failed")),
        patch.object(broker_logger, "exception") as mock_exception,
    ):
        broker._adapter._cleanup_stale_messages(GROUP, -1.0)

    mock_exception.assert_called_once_with(
        "broker.inline.timeout_log_failed", extra={"identifier": identifier}
    )
    assert identifier not in broker._adapter._in_flight[GROUP_KEY]
    [entry] = broker.dlq_list([DLQ_STREAM])
    assert entry.failure_reason == "timeout"


def test_a_successful_timeout_warning_reports_no_failure(broker):
    _deliver(broker)
    broker_logger = logging.getLogger("protean.adapters.broker.inline")

    with patch.object(broker_logger, "exception") as mock_exception:
        broker._adapter._cleanup_stale_messages(GROUP, -1.0)

    mock_exception.assert_not_called()


def test_a_repeated_nack_keeps_the_nacked_state(broker, failing_logging):
    broker._adapter._retry_delay = 60.0
    identifier = _deliver(broker)
    assert broker.nack(STREAM, identifier, GROUP) is True

    assert broker.nack(STREAM, identifier, GROUP) is False

    assert (
        broker._adapter._get_operation_state(GROUP, identifier) == OperationState.NACKED
    )
    assert broker.ack(STREAM, identifier, GROUP) is True


def test_a_nack_after_an_ack_keeps_the_acknowledged_state(broker, failing_logging):
    identifier = _deliver(broker)
    assert broker.ack(STREAM, identifier, GROUP) is True

    assert broker.nack(STREAM, identifier, GROUP) is False

    assert (
        broker._adapter._get_operation_state(GROUP, identifier)
        == OperationState.ACKNOWLEDGED
    )


def test_ack_of_an_undelivered_message_returns_false(broker, failing_logging):
    _deliver(broker)

    assert broker.ack(STREAM, "not-delivered", GROUP) is False
    assert broker.ack(STREAM, "not-delivered", "unknown_group") is False


def test_nack_of_an_undelivered_message_returns_false(broker, failing_logging):
    _deliver(broker)

    assert broker.nack(STREAM, "not-delivered", GROUP) is False
    assert broker.nack(STREAM, "not-delivered", "unknown_group") is False


def test_ack_of_a_dead_lettered_message_keeps_the_failed_state(broker, failing_logging):
    broker._adapter._max_retries = 0
    identifier = _deliver(broker)
    assert broker.nack(STREAM, identifier, GROUP) is True

    assert broker.ack(STREAM, identifier, GROUP) is False

    assert (
        broker._adapter._get_operation_state(GROUP, identifier) == OperationState.FAILED
    )


def test_dlq_replay_returns_true_after_the_replay(broker, failing_logging):
    broker._adapter._max_retries = 0
    identifier = _deliver(broker)
    assert broker.nack(STREAM, identifier, GROUP) is True
    [entry] = broker.dlq_list([DLQ_STREAM])

    assert broker.dlq_replay(DLQ_STREAM, entry.dlq_id, STREAM) is True

    assert broker.dlq_depth(DLQ_STREAM) == 0
    assert broker.dlq_replay(DLQ_STREAM, entry.dlq_id, STREAM) is False


def _raise(*args, **kwargs):
    raise RuntimeError("state update failed")


def test_ack_returns_false_when_a_state_update_raises(broker, failing_logging):
    identifier = _deliver(broker)

    with patch.object(broker._adapter, "_is_in_flight_message", side_effect=_raise):
        assert broker.ack(STREAM, identifier, GROUP) is False

    assert broker._adapter._get_operation_state(GROUP, identifier) is None


def test_ack_of_a_nacked_message_returns_false_when_its_requeue_raises(
    broker, failing_logging
):
    broker._adapter._retry_delay = 60.0
    identifier = _deliver(broker)
    assert broker.nack(STREAM, identifier, GROUP) is True

    with patch.object(broker._adapter, "_store_in_flight_message", side_effect=_raise):
        assert broker.ack(STREAM, identifier, GROUP) is False


def test_nack_returns_false_when_a_state_update_raises(broker, failing_logging):
    identifier = _deliver(broker)

    with patch.object(broker._adapter, "_get_retry_count", side_effect=_raise):
        assert broker.nack(STREAM, identifier, GROUP) is False

    assert broker._adapter._get_operation_state(GROUP, identifier) is None


def test_nack_returns_false_when_the_retry_setup_raises(broker, failing_logging):
    identifier = _deliver(broker)

    with patch.object(broker._adapter, "_store_failed_message", side_effect=_raise):
        assert broker.nack(STREAM, identifier, GROUP) is False

    assert broker._adapter._get_operation_state(GROUP, identifier) is None


def test_nack_returns_false_when_the_dlq_write_raises(broker, failing_logging):
    broker._adapter._max_retries = 0
    identifier = _deliver(broker)

    with patch.object(broker._adapter, "_store_dlq_message", side_effect=_raise):
        assert broker.nack(STREAM, identifier, GROUP) is False

    assert broker._adapter._get_operation_state(GROUP, identifier) is None
