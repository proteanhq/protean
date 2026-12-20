import time

from tests.adapters.broker.inline.retry_queue import (
    make_retry_due,
    retry_group_key,
    scheduled_retry_time,
)

# `nack` stores `time.time() + delay`. A wall-clock timestamp is around 1.8e9,
# where a float carries only about 2e-7 seconds of absolute precision, so that
# addition rounds and the bracket below cannot be asserted exactly. One
# microsecond covers the rounding and is still five orders of magnitude under
# the smallest delay under test, so a real backoff error cannot hide in it.
_CLOCK_EPSILON = 1e-6


def test_basic_retry_mechanism(broker, clock):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    message = {"foo": "bar"}

    broker._adapter._retry_delay = 0.05

    identifier = broker.publish(stream, message)
    result = broker.get_next(stream, consumer_group)
    assert result is not None

    nack_result = broker.nack(stream, identifier, consumer_group)
    assert nack_result is True

    result = broker.get_next(stream, consumer_group)
    assert result is None

    clock.advance(0.06)

    result = broker.get_next(stream, consumer_group)
    assert result is not None
    assert result[0] == identifier
    assert result[1] == message


def test_exponential_backoff(broker):
    """Each retry waits `retry_delay * multiplier ** retries_already_made`.

    The test reads the retry time that `nack` records and asserts the delay
    exactly. It moves that time into the past to check redelivery. A test that
    sleeps instead races the scheduler and fails on a slow machine (#1297).
    """
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    message = {"foo": "bar"}

    broker._adapter._retry_delay = 0.05
    broker._adapter._backoff_multiplier = 2.0
    broker._adapter._max_retries = 3

    identifier = broker.publish(stream, message)
    assert broker.get_next(stream, consumer_group) is not None

    for attempt in range(broker._adapter._max_retries):
        # `nack` records `now() + delay` at some instant inside this window, so
        # the delay it chose is bracketed by it. The bracket is what makes this
        # deterministic: a slow machine widens the window, which admits a later
        # `scheduled`, never a wrong delay. There is no tolerance to tune.
        before = time.time()
        broker.nack(stream, identifier, consumer_group)
        after = time.time()

        assert broker.get_next(stream, consumer_group) is None

        scheduled = scheduled_retry_time(broker, stream, consumer_group, identifier)
        expected_delay = (
            broker._adapter._retry_delay * broker._adapter._backoff_multiplier**attempt
        )
        assert scheduled - after - _CLOCK_EPSILON <= expected_delay
        assert expected_delay <= scheduled - before + _CLOCK_EPSILON

        make_retry_due(broker, stream, consumer_group, identifier)
        assert broker.get_next(stream, consumer_group) is not None


def test_max_retries_enforcement(broker, clock):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    message = {"foo": "bar"}

    broker._adapter._retry_delay = 0.01
    broker._adapter._max_retries = 2
    broker._adapter._enable_dlq = True

    identifier = broker.publish(stream, message)

    for i in range(3):
        if i > 0:
            clock.advance(0.02 * (2 ** (i - 1)))

        result = broker.get_next(stream, consumer_group)
        assert result is not None
        broker.nack(stream, identifier, consumer_group)

    [entry] = broker.dlq_list([f"{stream}:dlq"])
    assert entry.original_id == identifier
    assert entry.consumer_group == consumer_group

    clock.advance(0.1)
    result = broker.get_next(stream, consumer_group)
    assert result is None


def test_retry_count_persistence(broker, clock):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    message = {"foo": "bar"}

    broker._adapter._retry_delay = 0.01
    broker._adapter._max_retries = 5

    identifier = broker.publish(stream, message)

    expected_counts = []

    for retry_num in range(4):
        if retry_num > 0:
            clock.advance(0.02 * (2 ** (retry_num - 1)))

        result = broker.get_next(stream, consumer_group)
        assert result is not None

        count = broker._adapter._get_retry_count(stream, consumer_group, identifier)
        expected_counts.append(count)

        broker.nack(stream, identifier, consumer_group)

    assert expected_counts == [0, 1, 2, 3]


def test_retry_with_multiple_messages(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    messages = [{"id": i} for i in range(3)]

    # Configure retry with a delay large enough that NACKed messages
    # are never ready for retry before the explicit sleep below.
    broker._adapter._retry_delay = 0.5

    identifiers = [broker.publish(stream, msg) for msg in messages]

    nacked_at = time.time()
    for _i in range(3):
        result = broker.get_next(stream, consumer_group)
        assert result is not None
        broker.nack(stream, result[0], consumer_group)

    result = broker.get_next(stream, consumer_group)
    assert result is None

    for identifier in identifiers:
        assert (
            scheduled_retry_time(broker, stream, consumer_group, identifier) > nacked_at
        )
        make_retry_due(broker, stream, consumer_group, identifier)

    retried = []
    for _ in range(3):
        result = broker.get_next(stream, consumer_group)
        assert result is not None
        retried.append(result[0])

    assert set(retried) == set(identifiers)


def test_retry_with_mixed_ack_nack(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"

    # Configure retry with a delay large enough to avoid race conditions on slow CI
    broker._adapter._retry_delay = 0.5

    broker.publish(stream, {"id": 1})
    id2 = broker.publish(stream, {"id": 2})
    broker.publish(stream, {"id": 3})

    msg1 = broker.get_next(stream, consumer_group)
    broker.ack(stream, msg1[0], consumer_group)

    msg2 = broker.get_next(stream, consumer_group)
    broker.nack(stream, msg2[0], consumer_group)

    msg3 = broker.get_next(stream, consumer_group)
    broker.ack(stream, msg3[0], consumer_group)

    result = broker.get_next(stream, consumer_group)
    assert result is None

    make_retry_due(broker, stream, consumer_group, id2)

    result = broker.get_next(stream, consumer_group)
    assert result is not None
    assert result[0] == id2

    result = broker.get_next(stream, consumer_group)
    assert result is None


def test_retry_cleanup_on_ack(broker, clock):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    message = {"foo": "bar"}

    broker._adapter._retry_delay = 0.01

    identifier = broker.publish(stream, message)

    result = broker.get_next(stream, consumer_group)
    broker.nack(stream, identifier, consumer_group)

    count = broker._adapter._get_retry_count(stream, consumer_group, identifier)
    assert count == 1

    clock.advance(0.02)
    result = broker.get_next(stream, consumer_group)
    assert result is not None

    broker.ack(stream, identifier, consumer_group)

    count = broker._adapter._get_retry_count(stream, consumer_group, identifier)
    assert count == 0


def test_retry_failed_message_structure(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    message = {"test": "data"}

    broker._adapter._retry_delay = 0.05

    identifier = broker.publish(stream, message)
    broker.get_next(stream, consumer_group)

    broker.nack(stream, identifier, consumer_group)

    group_key = retry_group_key(stream, consumer_group)
    assert len(broker._adapter._failed_messages[group_key]) == 1

    failed_msg = broker._adapter._failed_messages[group_key][0]
    assert failed_msg[0] == identifier
    assert failed_msg[1] == message
    assert failed_msg[2] == 1
    assert isinstance(failed_msg[3], float)
    assert failed_msg[3] > time.time()


def test_get_retry_ready_messages(broker, clock):
    stream = "test_stream"
    consumer_group = "test_consumer_group"

    broker._adapter._retry_delay = 0.05

    ids = []
    messages = []
    for i in range(3):
        msg = {"id": i}
        msg_id = broker.publish(stream, msg)
        ids.append(msg_id)
        messages.append(msg)

        broker.get_next(stream, consumer_group)
        broker.nack(stream, msg_id, consumer_group)

    ready = broker._adapter._get_retry_ready_messages(stream, consumer_group)
    assert len(ready) == 0

    clock.advance(0.06)
    ready = broker._adapter._get_retry_ready_messages(stream, consumer_group)
    assert len(ready) == 3

    ready_ids = [msg[0] for msg in ready]
    assert set(ready_ids) == set(ids)


def test_cleanup_operations_during_nack(broker):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    message = {"foo": "bar"}

    identifier = broker.publish(stream, message)
    broker.get_next(stream, consumer_group)

    assert broker._adapter._is_in_flight_message(stream, consumer_group, identifier)

    broker.nack(stream, identifier, consumer_group)

    assert not broker._adapter._is_in_flight_message(stream, consumer_group, identifier)

    group_key = retry_group_key(stream, consumer_group)
    assert len(broker._adapter._failed_messages[group_key]) == 1
    assert broker._adapter._failed_messages[group_key][0][0] == identifier
