import pytest

from protean.port.broker import BrokerCapabilities


@pytest.mark.requires(BrokerCapabilities.ACK_NACK)
def test_nack_unknown_message(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    unknown_identifier = "unknown-message-id"

    broker._create_group(stream, consumer_group)

    nack_result = broker.nack(stream, unknown_identifier, consumer_group)
    assert nack_result is False


@pytest.mark.requires(BrokerCapabilities.ACK_NACK)
def test_nack_already_processed_message(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    message = {"foo": "bar"}

    identifier = broker.publish(stream, message)
    retrieved_message = broker.get_next(stream, consumer_group)
    assert retrieved_message is not None

    ack_result = broker.ack(stream, identifier, consumer_group)
    assert ack_result is True

    nack_result = broker.nack(stream, identifier, consumer_group)
    assert nack_result is False


@pytest.mark.requires(BrokerCapabilities.ACK_NACK)
def test_mixed_ack_nack_workflow(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    message1 = {"id": 1}
    message2 = {"id": 2}

    id1 = broker.publish(stream, message1)
    id2 = broker.publish(stream, message2)

    msg1 = broker.get_next(stream, consumer_group)
    msg2 = broker.get_next(stream, consumer_group)

    assert msg1 is not None
    assert msg2 is not None

    ack_result = broker.ack(stream, id1, consumer_group)
    assert ack_result is True

    nack_result = broker.nack(stream, id2, consumer_group)
    assert nack_result is True


@pytest.mark.requires(BrokerCapabilities.ACK_NACK)
def test_nack_nonexistent_consumer_group(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    nonexistent_group = "nonexistent_group"
    message = {"foo": "bar"}

    identifier = broker.publish(stream, message)
    retrieved_message = broker.get_next(stream, consumer_group)
    assert retrieved_message is not None

    nack_result = broker.nack(stream, identifier, nonexistent_group)
    assert nack_result is False


@pytest.mark.requires(BrokerCapabilities.ACK_NACK)
def test_nack_message_ownership_validation(broker):
    stream = "test_stream"
    consumer_group_1 = "group_1"
    consumer_group_2 = "group_2"
    message = {"foo": "bar"}

    identifier = broker.publish(stream, message)

    retrieved_message = broker.get_next(stream, consumer_group_1)
    assert retrieved_message is not None
    assert retrieved_message[0] == identifier

    nack_result = broker.nack(stream, identifier, consumer_group_2)
    assert nack_result is False

    nack_result = broker.nack(stream, identifier, consumer_group_1)
    assert nack_result is True


@pytest.mark.requires(BrokerCapabilities.ACK_NACK)
def test_nack_with_invalid_consumer_group(broker):
    stream = "test_stream"
    identifier = "test-id"
    consumer_group = "non-existent-group"

    result = broker.nack(stream, identifier, consumer_group)
    assert result is False


@pytest.mark.requires(BrokerCapabilities.ACK_NACK)
def test_nack_with_wrong_message_ownership(broker):
    stream = "test_stream"
    consumer_group = "test_group"
    other_group = "other_group"
    message = {"data": "test"}

    identifier = broker.publish(stream, message)
    broker.get_next(stream, other_group)

    result = broker.nack(stream, identifier, consumer_group)
    assert result is False


@pytest.mark.requires(BrokerCapabilities.ACK_NACK)
def test_ack_message_already_nacked(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    message = {"data": "test"}

    identifier = broker.publish(stream, message)
    broker.get_next(stream, consumer_group)

    nack_result = broker.nack(stream, identifier, consumer_group)
    assert nack_result is True

    # A nacked message stays pending, as in Redis Streams, so the group can still
    # acknowledge it.
    ack_result = broker.ack(stream, identifier, consumer_group)
    assert ack_result is True


@pytest.mark.requires(BrokerCapabilities.ACK_NACK)
def test_nack_message_already_acknowledged(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    message = {"data": "test"}

    identifier = broker.publish(stream, message)
    broker.get_next(stream, consumer_group)

    ack_result = broker.ack(stream, identifier, consumer_group)
    assert ack_result is True

    nack_result = broker.nack(stream, identifier, consumer_group)
    assert nack_result is False
