import logging

import pytest


@pytest.mark.redis
def test_redis_connection_during_operations(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    message = {"data": "test"}

    identifier = broker.publish(stream, message)
    assert isinstance(identifier, str)
    assert len(identifier) > 0

    retrieved_message = broker.get_next(stream, consumer_group)
    assert retrieved_message is not None
    assert retrieved_message[0] == identifier
    assert retrieved_message[1] == message


@pytest.mark.redis
def test_redis_message_id_uuid_format(broker):
    stream = "test_stream"
    message = {"data": "test"}

    identifier = broker.publish(stream, message)

    assert isinstance(identifier, str)
    assert len(identifier) == 36
    assert identifier.count("-") == 4

    identifier2 = broker.publish(stream, {"data": "test2"})
    assert identifier != identifier2

    retrieved = broker.get_next(stream, "test_group")
    assert retrieved == (identifier, message)


@pytest.mark.redis
def test_ack_nack_not_supported_simple_queuing(broker, caplog):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    message = {"data": "test"}

    identifier = broker.publish(stream, message)
    retrieved_message = broker.get_next(stream, consumer_group)
    assert retrieved_message is not None

    caplog.clear()
    with caplog.at_level(logging.WARNING):
        ack_result = broker.ack(stream, identifier, consumer_group)
        assert ack_result is False

        nack_result = broker.nack(stream, identifier, consumer_group)
        assert nack_result is False

    warnings = [r.getMessage() for r in caplog.records if r.levelname == "WARNING"]
    assert warnings == [
        "Broker default does not support message acknowledgment",
        "Broker default does not support message negative acknowledgment",
    ]


@pytest.mark.redis
def test_adapter_refuses_ack_and_nack(broker, caplog):
    """Called directly, the adapter refuses ACK and NACK and logs why."""
    adapter = broker._adapter

    caplog.clear()
    with caplog.at_level(logging.WARNING):
        assert adapter.ack("test_stream", "msg-1", "test_group") is False
        assert adapter.nack("test_stream", "msg-1", "test_group") is False

    warnings = [r.getMessage() for r in caplog.records if r.levelname == "WARNING"]
    assert warnings == [
        "ACK not supported by RedisPubSubBroker - message msg-1 cannot be acknowledged",
        "NACK not supported by RedisPubSubBroker - message msg-1 cannot be nacked",
    ]


@pytest.mark.redis
def test_redis_consumer_group_internal_tracking(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    message = {"data": "test"}

    broker.publish(stream, message)
    retrieved_message = broker.get_next(stream, consumer_group)
    assert retrieved_message is not None

    group_key = f"{stream}:{consumer_group}"
    assert group_key in broker._adapter._consumer_groups
    assert "created_at" in broker._adapter._consumer_groups[group_key]
    assert "consumers" in broker._adapter._consumer_groups[group_key]
    created_at = broker._adapter._consumer_groups[group_key]["created_at"]

    broker.get_next(stream, consumer_group)
    assert list(broker._adapter._consumer_groups) == [group_key]
    assert broker._adapter._consumer_groups[group_key]["created_at"] == created_at

    broker.get_next(stream, "another_group")
    consumer_groups = broker.health()["details"]["consumer_groups"]
    assert consumer_groups == {
        "count": 2,
        "names": [group_key, f"{stream}:another_group"],
    }


@pytest.mark.redis
def test_redis_position_key_tracking(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    message = {"data": "test"}

    first = broker.publish(stream, message)
    second = broker.publish(stream, {"data": "test2"})
    assert broker.get_next(stream, consumer_group)[0] == first

    position_key = f"position:{stream}:{consumer_group}"
    position = broker._adapter.redis_instance.get(position_key)
    assert position is not None
    assert int(position) == 1

    assert broker.get_next(stream, consumer_group)[0] == second
    assert int(broker._adapter.redis_instance.get(position_key)) == 2


@pytest.mark.redis
def test_redis_clear_removes_internal_state(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    message = {"data": "test"}

    broker.publish(stream, message)
    broker.get_next(stream, consumer_group)
    broker.get_next(stream, "another_group")

    assert broker._adapter.redis_instance.llen(stream) == 1
    assert len(broker._adapter._consumer_groups) == 2

    broker.clear()

    assert broker._adapter.redis_instance.llen(stream) == 0
    assert len(broker._adapter._consumer_groups) == 0


@pytest.mark.redis
def test_redis_independent_consumer_group_positions(broker):
    stream = "test_stream"
    consumer_group1 = "group1"
    consumer_group2 = "group2"

    for i in range(3):
        broker.publish(stream, {"data": f"message_{i}"})

    msg1 = broker.get_next(stream, consumer_group1)
    assert msg1 is not None

    msg2 = broker.get_next(stream, consumer_group2)
    assert msg2 is not None
    assert msg2[0] == msg1[0]

    position_key1 = f"position:{stream}:{consumer_group1}"
    position_key2 = f"position:{stream}:{consumer_group2}"

    position1 = broker._adapter.redis_instance.get(position_key1)
    position2 = broker._adapter.redis_instance.get(position_key2)

    assert int(position1) == 1
    assert int(position2) == 1


@pytest.mark.redis
def test_consumer_groups_report_no_pending_messages(broker):
    """The broker has no acknowledgement, so a read message never counts as pending."""
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    broker.publish(stream, {"data": "first"})
    broker.publish(stream, {"data": "second"})

    assert broker.get_next(stream, consumer_group) is not None

    group = broker._consumer_groups()[consumer_group]
    assert group["name"] == consumer_group
    assert group["pending"] == 0
    assert all(consumer["pending"] == 0 for consumer in group["consumers"])


@pytest.mark.redis
def test_stream_name_with_colons_keeps_group_and_stream_whole(broker):
    stream = "test::order"
    consumer_group = "app.Handler"
    broker.publish(stream, {"data": "first"})
    broker.publish(stream, {"data": "second"})

    assert broker.get_next(stream, consumer_group) is not None

    assert list(broker._adapter.consumer_groups()) == [consumer_group]
    assert broker._adapter._calculate_message_counts() == {"total_messages": 2}
