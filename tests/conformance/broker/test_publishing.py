from unittest.mock import Mock

import pytest

from protean.core.unit_of_work import UnitOfWork
from protean.port.broker import BrokerCapabilities
from protean.utils import Processing
from tests.conformance.broker.elements import Person, PersonAdded


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Person)
    test_domain.register(PersonAdded, part_of=Person)
    test_domain.init(traverse=False)


@pytest.mark.requires(BrokerCapabilities.PUBLISH)
def test_publish_generic_message_to_stream(broker):
    stream = "test_stream"
    message = {"foo": "bar"}

    identifier = broker.publish(stream, message)

    assert identifier is not None
    assert isinstance(identifier, str)
    assert len(identifier) > 0


@pytest.mark.requires(BrokerCapabilities.PUBLISH)
def test_event_message_to_stream(broker):
    person = Person.add_newcomer(
        {"id": "1", "first_name": "John", "last_name": "Doe", "age": 21}
    )
    event = person._events[0]

    identifier = broker.publish("test_stream", event.to_dict())

    assert identifier is not None
    assert isinstance(identifier, str)
    assert len(identifier) > 0


@pytest.mark.requires(BrokerCapabilities.PUBLISH)
def test_multiple_messages_unique_identifiers(broker):
    stream = "test_stream"
    message1 = {"foo": "bar1"}
    message2 = {"foo": "bar2"}

    identifier1 = broker.publish(stream, message1)
    identifier2 = broker.publish(stream, message2)

    assert identifier1 is not None
    assert identifier2 is not None
    assert isinstance(identifier1, str)
    assert isinstance(identifier2, str)
    assert identifier1 != identifier2


@pytest.mark.requires(BrokerCapabilities.PUBLISH)
def test_message_content_unchanged_after_publishing(broker):
    stream = "test_stream"
    original_message = {"foo": "bar", "nested": {"key": "value"}}

    message_copy = original_message.copy()

    identifier = broker.publish(stream, original_message)

    assert identifier is not None
    assert isinstance(identifier, str)

    assert original_message == message_copy
    assert "_identifier" not in original_message


@pytest.mark.requires(BrokerCapabilities.CONSUMER_GROUPS)
def test_retrieved_message_unchanged(broker):
    stream = "test_stream"
    original_message = {"foo": "bar", "data": {"count": 42}}

    broker.publish(stream, original_message)
    identifier, retrieved_message = broker.get_next(stream, "test_consumer_group")

    assert retrieved_message == original_message

    assert isinstance(identifier, str)
    assert len(identifier) > 0


@pytest.mark.requires(BrokerCapabilities.CONSUMER_GROUPS)
def test_message_push_after_uow_exit(test_domain, broker):
    with UnitOfWork():
        person = Person.add_newcomer(
            {"id": "1", "first_name": "John", "last_name": "Doe", "age": 25}
        )

        test_domain.repository_for(Person).add(person)
        test_domain.brokers["default"].publish(
            "person_added", person._events[0].to_dict()
        )

        assert broker.get_next("person_added", "test_consumer_group") is None

    _, message = broker.get_next("person_added", "test_consumer_group")
    assert message is not None
    assert message["id"] == "1"
    assert message["first_name"] == "John"
    assert message["last_name"] == "Doe"
    assert message["age"] == 25
    assert "_metadata" in message


@pytest.mark.requires(BrokerCapabilities.SUBSCRIBE)
def test_sync_message_processing_after_uow_exit(test_domain, broker):

    test_domain.config["message_processing"] = Processing.SYNC.value

    mock_subscriber = Mock()
    mock_subscriber_instance = Mock()
    mock_subscriber.return_value = mock_subscriber_instance
    mock_subscriber.meta_.idempotent = False

    broker._subscribers["person_added"] = [mock_subscriber]

    with UnitOfWork():
        person = Person.add_newcomer(
            {"id": "1", "first_name": "John", "last_name": "Doe", "age": 25}
        )

        test_domain.repository_for(Person).add(person)
        test_domain.brokers["default"].publish(
            "person_added", person._events[0].to_dict()
        )

        mock_subscriber.assert_not_called()
        mock_subscriber_instance.assert_not_called()

    mock_subscriber.assert_called_once()
    mock_subscriber_instance.assert_called_once()

    call_args = mock_subscriber_instance.call_args[0]
    message_data = call_args[0]
    assert message_data["id"] == "1"
    assert message_data["first_name"] == "John"
    assert message_data["last_name"] == "Doe"
    assert message_data["age"] == 25
    assert "_metadata" in message_data


@pytest.mark.requires(BrokerCapabilities.CONSUMER_GROUPS)
def test_get_next_from_empty_stream(broker):
    assert broker.get_next("person_added", "test_consumer_group") is None


@pytest.mark.requires(BrokerCapabilities.PUBLISH)
def test_default_publish_generates_uuid(broker):
    stream = "test_stream"
    message = {"data": "test"}

    identifier = broker.publish(stream, message)

    assert isinstance(identifier, str)
    assert len(identifier) > 0


@pytest.mark.requires(BrokerCapabilities.CONSUMER_GROUPS)
def test_publish_to_multiple_streams(broker):
    stream1 = "stream1"
    stream2 = "stream2"
    consumer_group = "test_consumer_group"
    message1 = {"stream": 1, "data": "message1"}
    message2 = {"stream": 2, "data": "message2"}

    id1 = broker.publish(stream1, message1)

    # The pause gives the two Redis Streams entries different timestamps.
    import time

    time.sleep(0.001)

    id2 = broker.publish(stream2, message2)

    assert id1 != id2

    msg1 = broker.get_next(stream1, consumer_group)
    assert msg1 is not None
    assert msg1[0] == id1
    assert msg1[1] == message1

    msg2 = broker.get_next(stream2, consumer_group)
    assert msg2 is not None
    assert msg2[0] == id2
    assert msg2[1] == message2

    assert broker.get_next(stream1, consumer_group) is None
    assert broker.get_next(stream2, consumer_group) is None


@pytest.mark.requires(BrokerCapabilities.PUBLISH)
def test_publish_empty_dict_raises_validation_error(broker):
    from protean.exceptions import ValidationError

    stream = "test_stream"
    empty_message = {}

    with pytest.raises(ValidationError) as exc_info:
        broker.publish(stream, empty_message)

    assert exc_info.value.messages == {"message": ["Message cannot be empty"]}


@pytest.mark.requires(BrokerCapabilities.PUBLISH)
def test_publish_none_as_dict_raises_validation_error(broker):
    from protean.exceptions import ValidationError

    stream = "test_stream"

    # `None` is falsy, and the broker rejects a falsy message as empty.
    with pytest.raises(ValidationError) as exc_info:
        broker.publish(stream, None)

    assert exc_info.value.messages == {"message": ["Message cannot be empty"]}


@pytest.mark.requires(BrokerCapabilities.PUBLISH)
def test_publish_valid_non_empty_dict_succeeds(broker):
    stream = "test_stream"
    message = {"key": "value"}

    identifier = broker.publish(stream, message)

    assert identifier is not None
    assert isinstance(identifier, str)
    assert len(identifier) > 0


@pytest.mark.requires(BrokerCapabilities.PUBLISH)
def test_publish_dict_with_false_values_succeeds(broker):
    stream = "test_stream"
    message = {"key": None, "another_key": False, "number": 0}

    identifier = broker.publish(stream, message)

    assert identifier is not None
    assert isinstance(identifier, str)
    assert len(identifier) > 0


@pytest.mark.requires(BrokerCapabilities.PUBLISH)
def test_publish_dict_with_empty_string_succeeds(broker):
    stream = "test_stream"
    message = {"key": ""}

    identifier = broker.publish(stream, message)

    assert identifier is not None
    assert isinstance(identifier, str)
    assert len(identifier) > 0


@pytest.mark.requires(BrokerCapabilities.PUBLISH)
def test_publish_nested_empty_dict_succeeds(broker):
    stream = "test_stream"
    message = {"nested": {}}

    identifier = broker.publish(stream, message)

    assert identifier is not None
    assert isinstance(identifier, str)
    assert len(identifier) > 0


@pytest.mark.requires(BrokerCapabilities.CONSUMER_GROUPS)
def test_publish_complex_nested_message(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    complex_message = {
        "level1": {
            "level2": {"level3": ["item1", "item2", {"nested": True}]},
            "array": [1, 2, 3, {"key": "value"}],
        },
        "boolean": True,
        "null_value": None,
        "number": 42.5,
    }

    identifier = broker.publish(stream, complex_message)

    retrieved = broker.get_next(stream, consumer_group)
    assert retrieved is not None
    assert retrieved[0] == identifier
    assert retrieved[1] == complex_message
