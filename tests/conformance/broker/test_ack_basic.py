import pytest

from protean.port.broker import BrokerCapabilities


@pytest.mark.requires(BrokerCapabilities.ACK_NACK)
def test_ack_successful_message_processing(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    message = {"foo": "bar"}

    identifier = broker.publish(stream, message)

    # `get_next` puts the message in flight, so the group can acknowledge it.
    retrieved_message = broker.get_next(stream, consumer_group)
    assert retrieved_message is not None
    retrieved_identifier, retrieved_payload = retrieved_message
    assert retrieved_identifier == identifier
    assert retrieved_payload == message

    ack_result = broker.ack(stream, identifier, consumer_group)
    assert ack_result is True

    next_message = broker.get_next(stream, consumer_group)
    assert next_message is None


@pytest.mark.requires(BrokerCapabilities.ACK_NACK)
def test_ack_unknown_message(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    unknown_identifier = "unknown-message-id"

    broker._create_group(stream, consumer_group)

    ack_result = broker.ack(stream, unknown_identifier, consumer_group)
    assert ack_result is False


@pytest.mark.requires(BrokerCapabilities.ACK_NACK)
def test_ack_already_processed_message(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    message = {"foo": "bar"}

    identifier = broker.publish(stream, message)
    retrieved_message = broker.get_next(stream, consumer_group)
    assert retrieved_message is not None

    ack_result = broker.ack(stream, identifier, consumer_group)
    assert ack_result is True

    ack_result_second = broker.ack(stream, identifier, consumer_group)
    assert ack_result_second is False


@pytest.mark.requires(BrokerCapabilities.ACK_NACK)
def test_multiple_consumers_different_groups(broker):
    stream = "test_stream"
    consumer_group_1 = "group_1"
    consumer_group_2 = "group_2"
    message = {"foo": "bar"}

    identifier = broker.publish(stream, message)

    # Each consumer group gets its own copy of the message
    retrieved_message_1 = broker.get_next(stream, consumer_group_1)
    retrieved_message_2 = broker.get_next(stream, consumer_group_2)

    assert retrieved_message_1 is not None
    assert retrieved_message_2 is not None
    assert retrieved_message_1[0] == identifier
    assert retrieved_message_2[0] == identifier

    ack_result_1 = broker.ack(stream, identifier, consumer_group_1)
    assert ack_result_1 is True

    ack_result_2 = broker.ack(stream, identifier, consumer_group_2)
    assert ack_result_2 is True


@pytest.mark.requires(BrokerCapabilities.ACK_NACK)
def test_ack_nonexistent_consumer_group(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    nonexistent_group = "nonexistent_group"
    message = {"foo": "bar"}

    identifier = broker.publish(stream, message)
    retrieved_message = broker.get_next(stream, consumer_group)
    assert retrieved_message is not None

    ack_result = broker.ack(stream, identifier, nonexistent_group)
    assert ack_result is False


@pytest.mark.requires(BrokerCapabilities.ACK_NACK)
def test_ack_message_ownership_validation(broker):
    stream = "test_stream"
    consumer_group_1 = "group_1"
    consumer_group_2 = "group_2"
    message = {"foo": "bar"}

    identifier = broker.publish(stream, message)

    retrieved_message = broker.get_next(stream, consumer_group_1)
    assert retrieved_message is not None
    assert retrieved_message[0] == identifier

    ack_result = broker.ack(stream, identifier, consumer_group_2)
    assert ack_result is False

    ack_result = broker.ack(stream, identifier, consumer_group_1)
    assert ack_result is True


@pytest.mark.requires(BrokerCapabilities.ACK_NACK)
def test_ack_cross_stream_isolation(broker):
    stream1 = "test_stream_1"
    stream2 = "test_stream_2"
    consumer_group = "test_consumer_group"
    message1 = {"stream": 1}
    message2 = {"stream": 2}

    id1 = broker.publish(stream1, message1)
    id2 = broker.publish(stream2, message2)

    msg1 = broker.get_next(stream1, consumer_group)
    msg2 = broker.get_next(stream2, consumer_group)

    assert msg1 is not None
    assert msg2 is not None
    assert msg1[0] == id1
    assert msg2[0] == id2

    ack_result1 = broker.ack(stream1, id1, consumer_group)
    ack_result2 = broker.ack(stream2, id2, consumer_group)

    assert ack_result1 is True
    assert ack_result2 is True


@pytest.mark.requires(BrokerCapabilities.ACK_NACK)
def test_ack_with_invalid_consumer_group(broker):
    stream = "test_stream"
    identifier = "test-id"
    consumer_group = "non-existent-group"

    result = broker.ack(stream, identifier, consumer_group)
    assert result is False


@pytest.mark.requires(BrokerCapabilities.ACK_NACK)
def test_ack_with_wrong_message_ownership(broker):
    stream = "test_stream"
    consumer_group = "test_group"
    other_group = "other_group"
    message = {"data": "test"}

    identifier = broker.publish(stream, message)
    broker.get_next(stream, other_group)

    result = broker.ack(stream, identifier, consumer_group)
    assert result is False
