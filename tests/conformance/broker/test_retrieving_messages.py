import pytest

from protean.port.broker import BrokerCapabilities


@pytest.mark.requires(BrokerCapabilities.CONSUMER_GROUPS)
def test_for_no_error_on_no_message(broker):
    message = broker.get_next("test_stream", "test_consumer_group")
    assert message is None


@pytest.mark.requires(BrokerCapabilities.CONSUMER_GROUPS)
def test_get_next_message(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    message1 = {"key1": "value1"}
    message2 = {"key2": "value2"}

    broker.publish(stream, message1)
    broker.publish(stream, message2)

    retrieved_message = broker.get_next(stream, consumer_group)
    assert retrieved_message[1] == message1

    retrieved_message = broker.get_next(stream, consumer_group)
    assert retrieved_message[1] == message2

    retrieved_message = broker.get_next(stream, consumer_group)
    assert retrieved_message is None


@pytest.mark.requires(BrokerCapabilities.CONSUMER_GROUPS)
def test_read_with_no_messages_available(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"

    messages = broker.read(stream, consumer_group, 5)
    assert len(messages) == 0


@pytest.mark.requires(BrokerCapabilities.CONSUMER_GROUPS)
def test_read_fewer_messages_than_requested(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"

    broker.publish(stream, {"data": "msg1"})
    broker.publish(stream, {"data": "msg2"})

    messages = broker.read(stream, consumer_group, 5)
    assert len(messages) == 2


@pytest.mark.requires(BrokerCapabilities.CONSUMER_GROUPS)
def test_read_multiple_messages(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    messages = [{"id": i, "data": f"message_{i}"} for i in range(5)]

    identifiers = []
    for message in messages:
        identifier = broker.publish(stream, message)
        identifiers.append(identifier)

    retrieved_messages = broker.read(stream, consumer_group, 3)

    assert len(retrieved_messages) == 3

    # Each message read is a distinct published message. The order is checked
    # only for brokers that declare MESSAGE_ORDERING.
    published = dict(zip(identifiers, messages, strict=True))
    assert len({identifier for identifier, _ in retrieved_messages}) == 3
    for identifier, message in retrieved_messages:
        assert published[identifier] == message


@pytest.mark.requires(BrokerCapabilities.CONSUMER_GROUPS)
def test_read_more_than_available(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    message = {"data": "single message"}

    identifier = broker.publish(stream, message)

    retrieved_messages = broker.read(stream, consumer_group, 5)

    assert len(retrieved_messages) == 1
    assert retrieved_messages[0][0] == identifier
    assert retrieved_messages[0][1] == message


@pytest.mark.requires(BrokerCapabilities.CONSUMER_GROUPS)
def test_read_from_empty_stream(broker):
    stream = "empty_stream"
    consumer_group = "test_consumer_group"

    retrieved_messages = broker.read(stream, consumer_group, 3)

    assert len(retrieved_messages) == 0


@pytest.mark.requires(BrokerCapabilities.CONSUMER_GROUPS)
def test_get_next_generates_uuid_identifier(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    message = {"data": "test"}

    identifier = broker.publish(stream, message)

    retrieved_message = broker.get_next(stream, consumer_group)
    assert retrieved_message is not None

    retrieved_identifier, _retrieved_payload = retrieved_message

    assert isinstance(retrieved_identifier, str)
    assert len(retrieved_identifier) > 0
    assert retrieved_identifier == identifier


@pytest.mark.requires(BrokerCapabilities.DELIVERY_GUARANTEES)
def test_adapter_read_new_messages_skips_delivered_unacked_messages(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"

    broker.publish(stream, {"key": "first"})

    # Deliver the message to the group and leave it unacknowledged
    delivered = broker.get_next(stream, consumer_group)
    assert delivered is not None
    assert delivered.payload == {"key": "first"}

    # Only the delivered, unacknowledged message remains
    assert broker._adapter.read(stream, consumer_group, 5, new_messages=True) == []

    # A message published after that is returned
    identifier = broker.publish(stream, {"key": "second"})
    messages = broker._adapter.read(stream, consumer_group, 5, new_messages=True)
    assert messages == [(identifier, {"key": "second"})]
