def _in_flight_count(broker, consumer_group, stream):
    return len(broker._adapter._in_flight[f"{stream}:{consumer_group}"])


def _dead_lettered(broker, consumer_group, stream):
    return [
        entry
        for entry in broker.dlq_list([f"{stream}:dlq"])
        if entry.consumer_group == consumer_group
    ]


def test_message_timeout_cleanup(broker, clock):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    message = {"foo": "bar", "timeout_test": True}

    broker._adapter._message_timeout = 0.1
    broker._adapter._enable_dlq = True

    identifier = broker.publish(stream, message)

    retrieved_message = broker.get_next(stream, consumer_group)
    assert retrieved_message is not None
    assert retrieved_message[0] == identifier

    assert _in_flight_count(broker, consumer_group, stream) >= 1

    clock.advance(0.15)

    # A read runs the timeout cleanup.
    broker.get_next(stream, consumer_group)

    [entry] = _dead_lettered(broker, consumer_group, stream)
    assert entry.original_id == identifier
    assert entry.payload["foo"] == "bar"
    assert entry.failure_reason == "timeout"

    assert _in_flight_count(broker, consumer_group, stream) == 0


def test_message_timeout_without_dlq(broker, clock):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    message = {"foo": "bar", "no_dlq_test": True}

    broker._adapter._message_timeout = 0.1
    broker._adapter._enable_dlq = False

    identifier = broker.publish(stream, message)

    retrieved_message = broker.get_next(stream, consumer_group)
    assert retrieved_message is not None
    assert retrieved_message[0] == identifier

    clock.advance(0.15)

    # A read runs the timeout cleanup.
    broker.get_next(stream, consumer_group)

    assert broker.dlq_depth(f"{stream}:dlq") == 0

    assert _in_flight_count(broker, consumer_group, stream) == 0


def test_message_timeout_multiple_messages(broker, clock):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    messages = [{"id": i, "timeout_test": True} for i in range(3)]

    broker._adapter._message_timeout = 0.1
    broker._adapter._enable_dlq = True

    identifiers = [broker.publish(stream, message) for message in messages]

    retrieved_messages = []
    for _ in range(3):
        retrieved_message = broker.get_next(stream, consumer_group)
        if retrieved_message:
            retrieved_messages.append(retrieved_message)

    assert len(retrieved_messages) == 3

    assert _in_flight_count(broker, consumer_group, stream) == 3

    clock.advance(0.15)

    # A read runs the timeout cleanup.
    broker.get_next(stream, consumer_group)

    entries = _dead_lettered(broker, consumer_group, stream)
    assert sorted(entry.original_id for entry in entries) == sorted(identifiers)

    assert _in_flight_count(broker, consumer_group, stream) == 0


def test_message_timeout_cross_consumer_group_isolation(broker, clock):
    stream = "test_stream"
    consumer_group_1 = "group_1"
    consumer_group_2 = "group_2"
    message1 = {"group": 1, "timeout_test": True}
    message2 = {"group": 2, "timeout_test": True}

    broker._adapter._message_timeout = 0.1
    broker._adapter._enable_dlq = True

    id1 = broker.publish(stream, message1)
    broker.publish(stream, message2)

    msg1 = broker.get_next(stream, consumer_group_1)
    assert msg1 is not None
    assert msg1[0] == id1

    # Group 2 reads the same message that group 1 read.
    msg2 = broker.get_next(stream, consumer_group_2)
    assert msg2 is not None
    message_id_for_group2 = msg2[0]

    clock.advance(0.15)

    # A read runs the timeout cleanup.
    broker.get_next(stream, consumer_group_1)
    broker.get_next(stream, consumer_group_2)

    [entry_1] = _dead_lettered(broker, consumer_group_1, stream)
    assert entry_1.original_id == id1

    [entry_2] = _dead_lettered(broker, consumer_group_2, stream)
    assert entry_2.original_id == message_id_for_group2


def test_message_timeout_does_not_affect_acked_messages(broker, clock):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    message1 = {"id": 1, "status": "will_ack"}
    message2 = {"id": 2, "status": "will_timeout"}

    broker._adapter._message_timeout = 0.1
    broker._adapter._enable_dlq = True

    id1 = broker.publish(stream, message1)
    id2 = broker.publish(stream, message2)

    msg1 = broker.get_next(stream, consumer_group)
    msg2 = broker.get_next(stream, consumer_group)

    assert msg1 is not None
    assert msg2 is not None

    ack_result = broker.ack(stream, id1, consumer_group)
    assert ack_result is True

    clock.advance(0.15)

    # A read runs the timeout cleanup.
    broker.get_next(stream, consumer_group)

    [entry] = _dead_lettered(broker, consumer_group, stream)
    assert entry.original_id == id2

    assert _in_flight_count(broker, consumer_group, stream) == 0
