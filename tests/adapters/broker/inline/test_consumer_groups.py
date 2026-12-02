import time


def test_consumer_group_creation_during_operations(broker):
    stream = "test_stream"
    consumer_group = "new_consumer_group"
    message = {"foo": "bar"}

    assert not broker._adapter._validate_consumer_group(consumer_group)

    broker.publish(stream, message)

    retrieved = broker.get_next(stream, consumer_group)
    assert retrieved is not None

    assert broker._adapter._validate_consumer_group(consumer_group)

    group_key = f"{stream}:{consumer_group}"
    assert group_key in broker._adapter._consumer_groups


def test_multiple_consumer_groups_independent_processing(broker):
    stream = "test_stream"
    consumer_group1 = "group1"
    consumer_group2 = "group2"
    messages = [{"id": i} for i in range(3)]

    identifiers = [broker.publish(stream, msg) for msg in messages]

    for i in range(2):
        result = broker.get_next(stream, consumer_group1)
        assert result is not None
        msg_id, msg = result
        assert msg_id == identifiers[i]
        assert msg == messages[i]
        broker.ack(stream, msg_id, consumer_group1)

    for i in range(3):
        result = broker.get_next(stream, consumer_group2)
        assert result is not None
        msg_id, msg = result
        assert msg_id == identifiers[i]
        assert msg == messages[i]
        broker.ack(stream, msg_id, consumer_group2)

    result = broker.get_next(stream, consumer_group1)
    assert result is not None
    msg_id, msg = result
    assert msg_id == identifiers[2]
    assert msg == messages[2]


def test_consumer_position_tracking(broker):
    stream = "test_stream"
    consumer_group1 = "group1"
    consumer_group2 = "group2"
    messages = [{"id": i} for i in range(5)]

    for msg in messages:
        broker.publish(stream, msg)

    for _ in range(3):
        result = broker.get_next(stream, consumer_group1)
        assert result is not None

    result = broker.get_next(stream, consumer_group2)
    assert result is not None

    group_key1 = f"{stream}:{consumer_group1}"
    group_key2 = f"{stream}:{consumer_group2}"
    assert broker._adapter._consumer_positions[group_key1] == 3
    assert broker._adapter._consumer_positions[group_key2] == 1


def test_validate_consumer_group_not_exists(broker):
    non_existent_group = "non_existent_group"

    result = broker._adapter._validate_consumer_group(non_existent_group)
    assert result is False

    stream = "test_stream"
    existing_group = "existing_group"
    broker._create_group(stream, existing_group)

    result = broker._adapter._validate_consumer_group(existing_group)
    assert result is True

    result = broker._adapter._validate_consumer_group(non_existent_group)
    assert result is False


def test_consumer_group_isolation_for_ack_nack(broker):
    stream = "test_stream"
    consumer_group1 = "group1"
    consumer_group2 = "group2"
    message = {"foo": "bar"}

    identifier = broker.publish(stream, message)

    result1 = broker.get_next(stream, consumer_group1)
    assert result1 is not None

    result2 = broker.get_next(stream, consumer_group2)
    assert result2 is not None

    ack_result = broker.ack(stream, identifier, consumer_group1)
    assert ack_result is True

    nack_result = broker.nack(stream, identifier, consumer_group2)
    assert nack_result is True

    ack_result = broker.ack(stream, identifier, consumer_group1)
    assert ack_result is False

    nack_result = broker.nack(stream, identifier, consumer_group2)
    assert nack_result is False


def test_requeue_leaves_the_stream_and_other_groups_unchanged(broker):
    stream = "test_stream"

    for i in range(3):
        broker.publish(stream, {"id": i})
    for group in ["group1", "group2"]:
        assert broker.get_next(stream, group) is not None

    broker._adapter._requeue_messages(stream, "group1", [("retry1", {"retry": 1})])

    assert len(broker._adapter._messages[stream]) == 3
    assert broker._adapter._consumer_positions[f"{stream}:group1"] == 1
    assert broker._adapter._consumer_positions[f"{stream}:group2"] == 1
    assert broker.get_next(stream, "group1")[0] == "retry1"
    assert broker.get_next(stream, "group2")[1] == {"id": 1}


def test_requeued_messages_are_redelivered_in_order_before_new_ones(broker):
    stream = "test_stream"
    broker.publish(stream, {"id": 1})
    broker.publish(stream, {"id": 2})
    broker.get_next(stream, "group1")

    broker._adapter._requeue_messages(
        stream, "group1", [("retry1", {"retry": 1}), ("retry2", {"retry": 2})]
    )

    assert broker.get_next(stream, "group1")[0] == "retry1"
    assert broker.get_next(stream, "group1")[0] == "retry2"
    assert broker.get_next(stream, "group1")[1] == {"id": 2}


def test_empty_consumer_group_cleanup(broker):
    consumer_group = "test_consumer_group"
    identifier1 = "msg1"
    identifier2 = "msg2"

    broker._adapter._operation_state_ttl = 0.01

    broker._adapter._store_operation_state(consumer_group, identifier1, "ACKNOWLEDGED")
    broker._adapter._store_operation_state(consumer_group, identifier2, "NACKED")

    time.sleep(0.02)

    broker._adapter._cleanup_expired_operation_states()

    assert consumer_group not in broker._adapter._operation_states


def test_consumer_group_info_tracking(broker):
    stream1 = "stream1"
    stream2 = "stream2"
    consumer_group = "test_group"

    broker._create_group(stream1, consumer_group)
    broker._create_group(stream2, consumer_group)

    broker.publish(stream1, {"stream": 1})
    broker.publish(stream2, {"stream": 2})

    broker.get_next(stream1, consumer_group)
    broker.get_next(stream2, consumer_group)

    groups = broker._consumer_groups()

    assert consumer_group in groups
    assert groups[consumer_group]["pending"] == 2
    assert len(broker._adapter._in_flight[f"{stream1}:{consumer_group}"]) == 1
    assert len(broker._adapter._in_flight[f"{stream2}:{consumer_group}"]) == 1
