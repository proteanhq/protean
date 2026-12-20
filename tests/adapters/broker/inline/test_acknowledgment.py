import logging
from unittest.mock import patch

from protean.adapters.broker.inline import OperationState
from tests.adapters.broker.inline.retry_queue import make_retry_due


def test_ack_removes_from_in_flight_tracking(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    message = {"foo": "bar"}

    identifier = broker.publish(stream, message)
    retrieved_message = broker.get_next(stream, consumer_group)
    assert retrieved_message is not None

    assert broker._adapter._is_in_flight_message(stream, consumer_group, identifier)

    ack_result = broker.ack(stream, identifier, consumer_group)
    assert ack_result is True

    assert not broker._adapter._is_in_flight_message(stream, consumer_group, identifier)


def test_ack_cleans_up_message_ownership(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    message = {"foo": "bar"}

    identifier = broker.publish(stream, message)
    retrieved_message = broker.get_next(stream, consumer_group)
    assert retrieved_message is not None

    assert broker._adapter._validate_message_ownership(identifier, consumer_group)

    ack_result = broker.ack(stream, identifier, consumer_group)
    assert ack_result is True


def test_ack_message_already_acknowledged_idempotent(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    message = {"foo": "bar"}

    identifier = broker.publish(stream, message)
    retrieved_message = broker.get_next(stream, consumer_group)
    assert retrieved_message is not None

    ack_result = broker.ack(stream, identifier, consumer_group)
    assert ack_result is True

    ack_result_2 = broker.ack(stream, identifier, consumer_group)
    assert ack_result_2 is False


def test_ack_previously_nacked_message(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    message = {"foo": "bar"}

    broker._adapter._retry_delay = 0.01

    identifier = broker.publish(stream, message)
    retrieved = broker.get_next(stream, consumer_group)
    assert retrieved is not None

    nack_result = broker.nack(stream, identifier, consumer_group)
    assert nack_result is True

    group_key = f"{stream}:{consumer_group}"
    assert len(broker._adapter._failed_messages[group_key]) == 1

    ack_result = broker.ack(stream, identifier, consumer_group)
    assert ack_result is True

    assert len(broker._adapter._failed_messages[group_key]) == 0

    state = broker._adapter._get_operation_state(consumer_group, identifier)
    assert state == OperationState.ACKNOWLEDGED


def test_ack_nacked_message_not_in_failed_queue(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    message = {"foo": "bar"}

    identifier = broker.publish(stream, message)
    retrieved = broker.get_next(stream, consumer_group)
    assert retrieved is not None

    broker._adapter._store_operation_state(
        consumer_group, identifier, OperationState.NACKED
    )

    broker._adapter._remove_in_flight_message(stream, consumer_group, identifier)

    ack_result = broker.ack(stream, identifier, consumer_group)
    assert ack_result is False


def test_nack_moves_message_to_retry_queue(broker, clock):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    message = {"foo": "bar"}

    broker._adapter._retry_delay = 0.1

    identifier = broker.publish(stream, message)

    retrieved_message = broker.get_next(stream, consumer_group)
    assert retrieved_message is not None
    retrieved_identifier, retrieved_payload = retrieved_message
    assert retrieved_identifier == identifier
    assert retrieved_payload == message

    group_key = f"{stream}:{consumer_group}"
    assert len(broker._adapter._in_flight[group_key]) >= 1

    nack_result = broker.nack(stream, identifier, consumer_group)
    assert nack_result is True

    immediate_retry = broker.get_next(stream, consumer_group)
    assert immediate_retry is None

    assert len(broker._adapter._in_flight[group_key]) == 0

    clock.advance(0.15)

    retry_message = broker.get_next(stream, consumer_group)
    assert retry_message is not None
    retry_identifier, retry_payload = retry_message
    assert retry_identifier == identifier
    assert retry_payload == message


def test_nack_with_retry_mechanism(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    message = {"foo": "bar"}

    broker._adapter._retry_delay = 0.1

    identifier = broker.publish(stream, message)

    retrieved_message = broker.get_next(stream, consumer_group)
    assert retrieved_message is not None

    nack_result = broker.nack(stream, identifier, consumer_group)
    assert nack_result is True

    immediate_retry = broker.get_next(stream, consumer_group)
    assert immediate_retry is None

    make_retry_due(broker, stream, consumer_group, identifier)

    retry_message = broker.get_next(stream, consumer_group)
    assert retry_message is not None
    retry_identifier, _ = retry_message
    assert retry_identifier == identifier

    nack_result = broker.nack(stream, identifier, consumer_group)
    assert nack_result is True

    immediate_retry = broker.get_next(stream, consumer_group)
    assert immediate_retry is None

    make_retry_due(broker, stream, consumer_group, identifier)

    retry_message_2 = broker.get_next(stream, consumer_group)
    assert retry_message_2 is not None
    retry_identifier_2, _ = retry_message_2
    assert retry_identifier_2 == identifier


def test_nack_max_retries_exceeded(broker, clock):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    message = {"foo": "bar"}

    broker._adapter._retry_delay = 0.01
    broker._adapter._max_retries = 2

    identifier = broker.publish(stream, message)

    retrieved_message = broker.get_next(stream, consumer_group)
    assert retrieved_message is not None
    nack_result = broker.nack(stream, identifier, consumer_group)
    assert nack_result is True

    clock.advance(0.02)
    retrieved_message = broker.get_next(stream, consumer_group)
    assert retrieved_message is not None
    nack_result = broker.nack(stream, identifier, consumer_group)
    assert nack_result is True

    # Exponential backoff makes the second retry wait longer than the first.
    clock.advance(0.04)
    retrieved_message = broker.get_next(stream, consumer_group)
    assert retrieved_message is not None
    nack_result = broker.nack(stream, identifier, consumer_group)
    assert nack_result is True

    [entry] = broker.dlq_list([f"{stream}:dlq"])
    assert entry.original_id == identifier
    assert entry.consumer_group == consumer_group
    assert entry.payload["foo"] == "bar"
    assert entry.failure_reason == "max_retries_exceeded"
    assert entry.retry_count == 3


def test_nack_removes_from_in_flight_tracking(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    message = {"foo": "bar"}

    identifier = broker.publish(stream, message)
    retrieved_message = broker.get_next(stream, consumer_group)
    assert retrieved_message is not None

    assert broker._adapter._is_in_flight_message(stream, consumer_group, identifier)

    nack_result = broker.nack(stream, identifier, consumer_group)
    assert nack_result is True

    assert not broker._adapter._is_in_flight_message(stream, consumer_group, identifier)


def test_nack_retry_count_tracking(broker, clock):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    message = {"foo": "bar"}

    broker._adapter._retry_delay = 0.01

    identifier = broker.publish(stream, message)

    for expected_retry_count in range(1, 4):
        if expected_retry_count > 1:
            clock.advance(0.02 * (2 ** (expected_retry_count - 2)))
        retrieved_message = broker.get_next(stream, consumer_group)
        assert retrieved_message is not None

        retry_count = broker._adapter._get_retry_count(
            stream, consumer_group, identifier
        )
        assert retry_count == expected_retry_count - 1

        nack_result = broker.nack(stream, identifier, consumer_group)
        assert nack_result is True

        retry_count = broker._adapter._get_retry_count(
            stream, consumer_group, identifier
        )
        assert retry_count == expected_retry_count


def test_nack_message_already_nacked_idempotent(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    message = {"foo": "bar"}

    identifier = broker.publish(stream, message)
    retrieved_message = broker.get_next(stream, consumer_group)
    assert retrieved_message is not None

    nack_result = broker.nack(stream, identifier, consumer_group)
    assert nack_result is True

    nack_result_2 = broker.nack(stream, identifier, consumer_group)
    assert nack_result_2 is False


def test_nack_message_not_in_flight(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    message = {"foo": "bar"}

    identifier = broker.publish(stream, message)

    retrieved = broker.get_next(stream, consumer_group)
    assert retrieved is not None

    broker._adapter._remove_in_flight_message(stream, consumer_group, identifier)

    nack_result = broker.nack(stream, identifier, consumer_group)
    assert nack_result is False


def test_ack_with_logging_failure(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    message = {"foo": "bar"}

    identifier = broker.publish(stream, message)
    retrieved = broker.get_next(stream, consumer_group)
    assert retrieved is not None

    with patch.object(
        logging.getLogger("protean.adapters.broker.inline"), "debug"
    ) as mock_debug:
        mock_debug.side_effect = Exception("Logging failed")

        ack_result = broker.ack(stream, identifier, consumer_group)
        assert ack_result is True

    group_key = f"{stream}:{consumer_group}"
    assert identifier not in broker._adapter._in_flight.get(group_key, {})
    assert (
        broker._adapter._get_operation_state(consumer_group, identifier)
        == OperationState.ACKNOWLEDGED
    )
    assert broker.ack(stream, identifier, consumer_group) is False


def test_nack_with_logging_failure(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    message = {"foo": "bar"}

    identifier = broker.publish(stream, message)
    retrieved = broker.get_next(stream, consumer_group)
    assert retrieved is not None

    with patch.object(
        logging.getLogger("protean.adapters.broker.inline"), "debug"
    ) as mock_debug:
        mock_debug.side_effect = Exception("Logging failed")

        nack_result = broker.nack(stream, identifier, consumer_group)
        assert nack_result is True

        group_key = f"{stream}:{consumer_group}"
        assert len(broker._adapter._failed_messages[group_key]) == 1
