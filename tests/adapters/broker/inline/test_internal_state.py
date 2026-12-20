from datetime import datetime

from protean.adapters.broker.inline import OperationState


class TestInlineBrokerInternalState:
    def test_message_ownership_tracking(self, broker):
        stream = "test_stream"
        consumer_group1 = "group1"
        consumer_group2 = "group2"
        message = {"test": "data"}

        identifier = broker.publish(stream, message)

        result = broker.get_next(stream, consumer_group1)
        assert result is not None

        assert broker._adapter._validate_message_ownership(identifier, consumer_group1)
        assert not broker._adapter._validate_message_ownership(
            identifier, consumer_group2
        )

        result = broker.get_next(stream, consumer_group2)
        assert result is not None

        assert broker._adapter._validate_message_ownership(identifier, consumer_group1)
        assert broker._adapter._validate_message_ownership(identifier, consumer_group2)

    def test_retry_count_tracking(self, broker, clock):
        stream = "test_stream"
        consumer_group = "test_consumer_group"
        message = {"test": "data"}

        broker._adapter._retry_delay = 0.01

        identifier = broker.publish(stream, message)
        broker.get_next(stream, consumer_group)

        count = broker._adapter._get_retry_count(stream, consumer_group, identifier)
        assert count == 0

        broker.nack(stream, identifier, consumer_group)
        count = broker._adapter._get_retry_count(stream, consumer_group, identifier)
        assert count == 1

        clock.advance(0.02)
        broker.get_next(stream, consumer_group)
        broker.nack(stream, identifier, consumer_group)
        count = broker._adapter._get_retry_count(stream, consumer_group, identifier)
        assert count == 2

    def test_consumer_position_tracking(self, broker):
        stream = "test_stream"
        consumer_group = "test_consumer_group"
        messages = [{"id": i} for i in range(5)]

        for msg in messages:
            broker.publish(stream, msg)

        group_key = f"{stream}:{consumer_group}"
        assert broker._adapter._consumer_positions.get(group_key, 0) == 0

        for i in range(3):
            broker.get_next(stream, consumer_group)
            assert broker._adapter._consumer_positions[group_key] == i + 1

    def test_failed_messages_structure(self, broker):
        stream = "test_stream"
        consumer_group = "test_consumer_group"
        message = {"test": "data"}

        broker._adapter._retry_delay = 0.01

        identifier = broker.publish(stream, message)
        broker.get_next(stream, consumer_group)
        broker.nack(stream, identifier, consumer_group)

        group_key = f"{stream}:{consumer_group}"
        assert group_key in broker._adapter._failed_messages
        assert len(broker._adapter._failed_messages[group_key]) == 1

        failed_entry = broker._adapter._failed_messages[group_key][0]
        assert failed_entry[0] == identifier  # Message ID
        assert failed_entry[1] == message  # Message content
        assert failed_entry[2] == 1  # Retry count
        assert isinstance(failed_entry[3], float)  # Next retry time

    def test_dlq_structure(self, broker):
        stream = "test_stream"
        consumer_group = "test_consumer_group"
        message = {"test": "data"}

        broker._adapter._max_retries = 0

        identifier = broker.publish(stream, message)
        broker.get_next(stream, consumer_group)
        broker.nack(stream, identifier, consumer_group)

        [(_, dlq_message)] = broker._adapter._messages[f"{stream}:dlq"]
        assert dlq_message["test"] == "data"
        metadata = dlq_message["_dlq_metadata"]
        assert metadata["original_id"] == identifier
        assert metadata["original_stream"] == stream
        assert metadata["consumer_group"] == consumer_group
        assert metadata["failure_reason"] == "max_retries_exceeded"
        assert metadata["retry_count"] == 1
        assert datetime.fromisoformat(metadata["failed_at"]).utcoffset() is not None

    def test_remove_stale_consumers_default_is_noop(self, broker):
        assert broker._remove_stale_consumers("stream", "group", "consumer") == 0

    def test_stale_message_cleanup(self, broker, clock):
        stream = "test_stream"
        consumer_group = "test_consumer_group"
        message = {"test": "data"}

        broker._adapter._message_timeout = 0.01
        broker._adapter._enable_dlq = True

        identifier = broker.publish(stream, message)
        broker.get_next(stream, consumer_group)

        clock.advance(0.02)

        broker._adapter._cleanup_stale_messages(
            consumer_group, broker._adapter._message_timeout
        )

        group_key = f"{stream}:{consumer_group}"
        assert identifier not in broker._adapter._in_flight.get(group_key, {})
        [entry] = broker.dlq_list([f"{stream}:dlq"])
        assert entry.original_id == identifier
        assert entry.failure_reason == "timeout"

    def test_requeue_failed_messages_logic(self, broker, clock):
        stream = "test_stream"
        consumer_group = "test_consumer_group"
        message = {"test": "data"}

        broker._adapter._retry_delay = 0.01

        identifier = broker.publish(stream, message)
        broker.get_next(stream, consumer_group)
        broker.nack(stream, identifier, consumer_group)

        ready = broker._adapter._get_retry_ready_messages(stream, consumer_group)
        assert len(ready) == 0

        clock.advance(0.02)

        ready = broker._adapter._get_retry_ready_messages(stream, consumer_group)
        assert len(ready) == 1
        assert ready[0] == (identifier, message)

    def test_multiple_consumer_group_position_adjustment(self, broker):
        stream = "test_stream"
        consumer_group1 = "group1"
        consumer_group2 = "group2"

        broker.publish(stream, {"id": 1})
        broker.publish(stream, {"id": 2})

        broker.get_next(stream, consumer_group1)
        broker.get_next(stream, consumer_group2)

        assert broker._adapter._consumer_positions[f"{stream}:{consumer_group1}"] == 1
        assert broker._adapter._consumer_positions[f"{stream}:{consumer_group2}"] == 1

        broker._adapter._messages[stream].insert(1, ("new_id", {"new": "data"}))

        # Manually adjust positions as would happen in requeue
        for group_key in broker._adapter._consumer_positions:
            if (
                group_key.startswith(f"{stream}:")
                and group_key != f"{stream}:{consumer_group1}"
            ) and broker._adapter._consumer_positions[group_key] >= 1:
                broker._adapter._consumer_positions[group_key] += 1

        assert broker._adapter._consumer_positions[f"{stream}:{consumer_group1}"] == 1
        assert broker._adapter._consumer_positions[f"{stream}:{consumer_group2}"] == 2


def test_remove_in_flight_message_when_not_exists(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    identifier = "non_existent"

    broker._adapter._remove_in_flight_message(stream, consumer_group, identifier)

    group_key = f"{stream}:{consumer_group}"
    assert (
        group_key not in broker._adapter._in_flight
        or len(broker._adapter._in_flight[group_key]) == 0
    )


def test_get_in_flight_message_not_exists(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    identifier = "non_existent"

    result = broker._adapter._get_in_flight_message(stream, consumer_group, identifier)
    assert result is None


def test_cleanup_message_ownership_full_cleanup(broker):
    identifier = "test_id"
    consumer_group = "test_group"

    broker._adapter._message_ownership[identifier] = {consumer_group: True}

    broker._adapter._cleanup_message_ownership(identifier, consumer_group)

    assert identifier not in broker._adapter._message_ownership


def test_cleanup_message_ownership_partial_cleanup(broker):
    identifier = "test_id"
    consumer_group1 = "group1"
    consumer_group2 = "group2"

    broker._adapter._message_ownership[identifier] = {
        consumer_group1: True,
        consumer_group2: True,
    }

    broker._adapter._cleanup_message_ownership(identifier, consumer_group1)

    assert identifier in broker._adapter._message_ownership
    assert consumer_group1 not in broker._adapter._message_ownership[identifier]
    assert consumer_group2 in broker._adapter._message_ownership[identifier]


def test_cleanup_message_ownership_edge_cases(broker):
    identifier = "test_msg"
    consumer_group1 = "group1"
    consumer_group2 = "group2"

    broker._adapter._message_ownership[identifier] = {
        consumer_group1: True,
        consumer_group2: True,
    }

    broker._adapter._cleanup_message_ownership(identifier, consumer_group1)
    assert consumer_group1 not in broker._adapter._message_ownership[identifier]
    assert consumer_group2 in broker._adapter._message_ownership[identifier]

    broker._adapter._cleanup_message_ownership(identifier, consumer_group2)
    assert identifier not in broker._adapter._message_ownership

    broker._adapter._cleanup_message_ownership("non_existent", "group")
    broker._adapter._cleanup_message_ownership(identifier, "non_existent_group")


def test_remove_retry_count_when_not_exists(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    identifier = "non_existent"

    broker._adapter._remove_retry_count(stream, consumer_group, identifier)


def test_stale_message_cleanup_with_dlq_disabled(broker, clock):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    message = {"test": "data"}

    broker._adapter._message_timeout = 0.01
    broker._adapter._enable_dlq = False

    identifier = broker.publish(stream, message)
    broker.get_next(stream, consumer_group)

    clock.advance(0.02)

    broker._adapter._cleanup_stale_messages(
        consumer_group, broker._adapter._message_timeout
    )

    group_key = f"{stream}:{consumer_group}"
    assert identifier not in broker._adapter._in_flight.get(group_key, {})
    assert broker.dlq_depth(f"{stream}:dlq") == 0


def test_clear_operation_state_when_not_exists(broker):
    consumer_group = "test_consumer_group"
    identifier = "non_existent"

    broker._adapter._clear_operation_state(consumer_group, identifier)


def test_requeue_messages_empty_list(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"

    broker._adapter._requeue_messages(stream, consumer_group, [])


def test_expired_operation_state_cleanup(broker, clock):
    consumer_group = "test_consumer_group"
    identifier1 = "msg1"
    identifier2 = "msg2"

    broker._adapter._operation_state_ttl = 0.01

    broker._adapter._store_operation_state(
        consumer_group, identifier1, OperationState.ACKNOWLEDGED
    )
    clock.advance(0.02)
    broker._adapter._store_operation_state(
        consumer_group, identifier2, OperationState.NACKED
    )

    state1 = broker._adapter._get_operation_state(consumer_group, identifier1)
    assert state1 is None
    assert identifier1 not in broker._adapter._operation_states[consumer_group]

    state2 = broker._adapter._get_operation_state(consumer_group, identifier2)
    assert state2 == OperationState.NACKED

    clock.advance(0.02)
    broker._adapter._cleanup_expired_operation_states()

    assert consumer_group not in broker._adapter._operation_states


def test_validate_message_ownership_not_exists(broker):
    identifier = "non_existent"
    consumer_group = "test_consumer_group"

    result = broker._adapter._validate_message_ownership(identifier, consumer_group)
    assert result is False


def test_validate_message_ownership_wrong_group(broker):
    identifier = "test_id"
    consumer_group1 = "group1"
    consumer_group2 = "group2"

    broker._adapter._message_ownership[identifier] = {consumer_group1: True}

    assert (
        broker._adapter._validate_message_ownership(identifier, consumer_group1) is True
    )

    assert (
        broker._adapter._validate_message_ownership(identifier, consumer_group2)
        is False
    )


def test_inline_broker_consumer_position_tracking(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"

    for i in range(5):
        broker.publish(stream, {"id": i})

    group_key = f"{stream}:{consumer_group}"
    for expected_pos in range(1, 4):
        broker.get_next(stream, consumer_group)
        assert broker._adapter._consumer_positions[group_key] == expected_pos
