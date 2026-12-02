import uuid

import pytest

from ..elements import Person, PersonAdded


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Person)
    test_domain.register(PersonAdded, part_of=Person)
    test_domain.init(traverse=False)


def test_publish_generic_message_to_stream(test_domain):
    stream = "test_stream"
    message = {"foo": "bar"}

    identifier = test_domain.brokers["default"].publish(stream, message)

    assert identifier is not None
    assert isinstance(identifier, str)
    assert len(identifier) > 0

    assert len(test_domain.brokers["default"]._adapter._messages[stream]) == 1
    stored_tuple = test_domain.brokers["default"]._adapter._messages[stream][0]
    assert isinstance(stored_tuple, tuple)
    assert len(stored_tuple) == 2
    assert stored_tuple[0] == identifier
    assert stored_tuple[1] == message


def test_event_message_to_stream(test_domain):
    person = Person.add_newcomer(
        {"id": "1", "first_name": "John", "last_name": "Doe", "age": 21}
    )
    event = person._events[0]

    identifier = test_domain.brokers["default"].publish("test_stream", event.to_dict())

    assert identifier is not None
    assert isinstance(identifier, str)
    assert len(identifier) > 0

    assert len(test_domain.brokers["default"]._adapter._messages["test_stream"]) == 1
    stored_tuple = test_domain.brokers["default"]._adapter._messages["test_stream"][0]
    assert isinstance(stored_tuple, tuple)
    assert len(stored_tuple) == 2
    assert stored_tuple[0] == identifier
    assert stored_tuple[1] == event.to_dict()


def test_uuid_generation_in_publish(broker):
    stream = "test_stream"
    message = {"foo": "bar"}

    identifier = broker.publish(stream, message)

    try:
        uuid_obj = uuid.UUID(identifier)
        assert str(uuid_obj) == identifier
    except ValueError:
        pytest.fail(f"Identifier '{identifier}' is not a valid UUID")


def test_reliable_messaging_broker_publish_generates_uuid_format(broker):
    stream = "test_stream"
    message = {"test": "data"}

    identifier = broker.publish(stream, message)

    assert identifier is not None
    assert isinstance(identifier, str)
    assert len(identifier) == 36

    try:
        uuid_obj = uuid.UUID(identifier)
        assert str(uuid_obj) == identifier
    except ValueError:
        pytest.fail(f"Identifier '{identifier}' is not a valid UUID")


def test_reliable_messaging_broker_retrieved_message_has_uuid_identifier(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    message = {"test": "data"}

    published_id = broker.publish(stream, message)

    retrieved_message = broker.get_next(stream, consumer_group)
    assert retrieved_message is not None
    retrieved_id, _retrieved_payload = retrieved_message

    assert retrieved_id == published_id
    try:
        uuid_obj = uuid.UUID(retrieved_id)
        assert str(uuid_obj) == retrieved_id
    except ValueError:
        pytest.fail(f"Retrieved identifier '{retrieved_id}' is not a valid UUID")


def test_reliable_messaging_broker_get_next_generates_uuid_identifier(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"

    messages = [{"data": i} for i in range(3)]
    published_ids = [broker.publish(stream, msg) for msg in messages]

    for i, expected_msg in enumerate(messages):
        result = broker.get_next(stream, consumer_group)
        assert result is not None
        retrieved_id, retrieved_msg = result

        try:
            uuid_obj = uuid.UUID(retrieved_id)
            assert str(uuid_obj) == retrieved_id
        except ValueError:
            pytest.fail(f"Retrieved identifier '{retrieved_id}' is not a valid UUID")

        assert retrieved_id == published_ids[i]
        assert retrieved_msg == expected_msg


def test_message_deduplication_within_consumer_group(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"

    messages = [{"id": i} for i in range(5)]
    for msg in messages:
        broker.publish(stream, msg)

    consumed = []
    while True:
        result = broker.get_next(stream, consumer_group)
        if result is None:
            break
        _, msg = result
        consumed.append(msg)

    assert len(consumed) == len(messages)
    for msg in messages:
        assert msg in consumed


def test_inline_broker_message_storage_format(broker):
    stream = "test_stream"
    message = {"test": "data"}

    identifier = broker.publish(stream, message)

    assert stream in broker._adapter._messages
    assert len(broker._adapter._messages[stream]) == 1

    stored_tuple = broker._adapter._messages[stream][0]
    assert isinstance(stored_tuple, tuple)
    assert len(stored_tuple) == 2
    assert stored_tuple[0] == identifier
    assert stored_tuple[1] == message
