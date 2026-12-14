import time

from protean.adapters.broker.inline import InlineBroker


def test_consumer_groups_returns_broker_information(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    message = {"foo": "bar"}

    broker.publish(stream, message)
    broker.get_next(stream, consumer_group)

    groups = broker._consumer_groups()

    assert consumer_group in groups

    group_info = groups[consumer_group]
    assert group_info["name"] == consumer_group
    assert group_info["pending"] == 1
    assert len(broker._adapter._in_flight[f"{stream}:{consumer_group}"]) == 1


def test_consumer_groups_with_multiple_streams_and_groups(broker):
    stream1 = "stream1"
    stream2 = "stream2"
    group1 = "group1"
    group2 = "group2"

    broker._create_group(stream1, group1)
    broker._create_group(stream2, group1)
    broker._create_group(stream1, group2)

    broker._adapter._store_in_flight_message(stream1, group1, "msg1", {"data": "1"})
    broker._adapter._store_in_flight_message(stream1, group1, "msg2", {"data": "2"})
    broker._adapter._store_in_flight_message(stream2, group1, "msg3", {"data": "3"})
    broker._adapter._store_in_flight_message(stream1, group2, "msg4", {"data": "4"})

    group_key1_s1 = f"{stream1}:{group1}"
    group_key1_s2 = f"{stream2}:{group1}"
    broker._adapter._failed_messages[group_key1_s1].append(
        ("fail1", {}, 1, time.time())
    )
    broker._adapter._failed_messages[group_key1_s2].append(
        ("fail2", {}, 1, time.time())
    )

    groups = broker._consumer_groups()

    assert group1 in groups
    assert group2 in groups

    # Pending sums the in-flight messages over each group's streams
    assert groups[group1]["pending"] == 3
    assert groups[group2]["pending"] == 1

    adapter = broker._adapter
    group_key2_s1 = f"{stream1}:{group2}"
    assert len(adapter._in_flight[group_key1_s1]) == 2
    assert len(adapter._in_flight[group_key1_s2]) == 1
    assert len(adapter._failed_messages[group_key1_s1]) == 1
    assert len(adapter._failed_messages[group_key1_s2]) == 1

    assert len(adapter._in_flight[group_key2_s1]) == 1
    assert len(adapter._failed_messages[group_key2_s1]) == 0


def test_adapter_health_basic(broker):
    stats = broker._adapter.health()

    assert stats.healthy is True
    assert "streams" in stats.details
    assert "memory_estimate_bytes" in stats.details
    assert "configuration" in stats.details

    assert stats.message_counts["total_messages"] == 0
    assert stats.message_counts["in_flight"] == 0
    assert stats.message_counts["failed"] == 0
    assert stats.message_counts["dlq"] == 0
    assert stats.consumer_groups["count"] == 0


def test_adapter_health_with_various_states(broker):
    broker._adapter._messages["stream1"] = [("msg1", {}), ("msg2", {})]
    broker._adapter._messages["stream2"] = [("msg3", {})]

    broker._create_group("stream1", "group1")
    broker._create_group("stream2", "group2")

    broker._adapter._in_flight["stream1:group1"] = {"msg1": ("msg1", {}, time.time())}

    broker._adapter._failed_messages["stream1:group1"] = [("fail1", {}, 1, time.time())]

    # Add a DLQ message, which is also a message on a stream
    broker._adapter._messages["stream2:dlq"] = [("dlq1", {}), ("dlq2", {})]

    stats = broker._adapter.health()

    assert stats.message_counts["total_messages"] == 5
    assert stats.message_counts["in_flight"] == 1
    assert stats.message_counts["failed"] == 1
    assert stats.message_counts["dlq"] == 2
    assert stats.details["memory_estimate_bytes"] == 3 * 100 + 150 + 150 + 2 * 150

    assert stats.details["streams"]["count"] == 3
    assert "stream1" in stats.details["streams"]["names"]
    assert "stream2" in stats.details["streams"]["names"]

    assert stats.consumer_groups["count"] == 2
    assert "group1" in stats.consumer_groups["names"]
    assert "group2" in stats.consumer_groups["names"]

    configuration = stats.details["configuration"]
    assert configuration["max_retries"] == broker._adapter._max_retries
    assert configuration["enable_dlq"] == broker._adapter._enable_dlq


def test_adapter_health_reports_configuration_values(test_domain):
    adapter = InlineBroker(
        "custom",
        test_domain,
        {
            "max_retries": 5,
            "retry_delay": 2.5,
            "message_timeout": 60,
            "enable_dlq": False,
        },
    )

    assert adapter.health().details["configuration"] == {
        "max_retries": 5,
        "retry_delay": 2.5,
        "message_timeout": 60.0,
        "enable_dlq": False,
    }


def test_adapter_health_memory_estimation(broker):
    for i in range(10):
        broker.publish("stream1", {"id": i})

    consumer_group = "test_group"

    for _ in range(3):
        broker.get_next("stream1", consumer_group)

    broker._adapter._max_retries = 5
    msg = broker.get_next("stream1", consumer_group)
    if msg:
        broker.nack("stream1", msg[0], consumer_group)

    stats = broker._adapter.health()

    assert stats.details["memory_estimate_bytes"] > 0

    initial_memory = stats.details["memory_estimate_bytes"]

    for i in range(10):
        broker.publish("stream2", {"id": i})

    stats = broker._adapter.health()
    assert stats.details["memory_estimate_bytes"] > initial_memory


def test_ping_always_available(broker):
    result = broker.ping()
    assert result is True

    broker.publish("stream", {"test": "data"})
    result = broker.ping()
    assert result is True


def test_reconnect_always_true(broker):
    result = broker._reconnect()
    assert result is True

    broker.publish("stream", {"test": "data"})
    result = broker._reconnect()
    assert result is True


def test_clear_removes_all_data(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"

    broker.publish(stream, {"test": "data"})
    broker.get_next(stream, consumer_group)
    broker._adapter._failed_messages[f"{stream}:{consumer_group}"] = [
        ("id", {}, 1, time.time())
    ]
    broker._adapter._messages[f"{stream}:dlq"] = [("id", {})]
    broker._adapter._operation_states[consumer_group] = {"id": ("state", time.time())}

    assert len(broker._adapter._messages) > 0
    assert len(broker._adapter._consumer_groups) > 0
    assert len(broker._adapter._in_flight) > 0

    broker.clear()

    assert len(broker._adapter._messages) == 0
    assert len(broker._adapter._consumer_groups) == 0
    assert len(broker._adapter._in_flight) == 0
    assert len(broker._adapter._failed_messages) == 0
    assert len(broker._adapter._retry_counts) == 0
    assert len(broker._adapter._consumer_positions) == 0
    assert len(broker._adapter._message_ownership) == 0
    assert len(broker._adapter._operation_states) == 0


def test_clear_keeps_the_subscription_owned_marks(broker):
    stream = "owned_stream"
    consumer_group = "owned_group"
    broker._mark_subscription_owned(stream, consumer_group)
    broker._adapter._max_retries = 0
    broker._adapter._retry_delay = 0

    broker.clear()

    identifier = broker.publish(stream, {"test": "data"})
    broker.get_next(stream, consumer_group)
    assert broker.nack(stream, identifier, consumer_group) is True
    held = broker._adapter._failed_messages[f"{stream}:{consumer_group}"]
    assert [entry[0] for entry in held] == [identifier]
    assert broker.dlq_list([f"{stream}:dlq"]) == []


def test_broker_capabilities(broker):
    from protean.port.broker import BrokerCapabilities

    capabilities = broker.capabilities
    assert capabilities == (
        BrokerCapabilities.RELIABLE_MESSAGING | BrokerCapabilities.DEAD_LETTER_QUEUE
    )


def test_consumer_group_tracking_with_operations(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"

    assert consumer_group not in broker._consumer_groups()

    identifier = broker.publish(stream, {"test": "data"})
    broker.get_next(stream, consumer_group)

    groups = broker._consumer_groups()
    assert consumer_group in groups
    assert groups[consumer_group]["pending"] == 1

    broker.ack(stream, identifier, consumer_group)

    assert broker._consumer_groups()[consumer_group]["pending"] == 0

    broker._adapter._max_retries = 0
    identifier = broker.publish(stream, {"test": "data2"})
    broker.get_next(stream, consumer_group)
    broker.nack(stream, identifier, consumer_group)

    [entry] = broker.dlq_list([f"{stream}:dlq"])
    assert entry.consumer_group == consumer_group
