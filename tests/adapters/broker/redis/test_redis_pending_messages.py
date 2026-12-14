import time
from uuid import uuid4

import pytest

from protean.adapters.broker.redis import RedisBroker


@pytest.fixture
def redis_broker(test_domain):
    broker = test_domain.brokers["default"]
    assert isinstance(broker._adapter, RedisBroker)
    return broker


def _publish(broker, stream, count, prefix):
    return [
        broker.publish(stream, {"data": f"{prefix}_{i}", "index": i})
        for i in range(count)
    ]


def _times_delivered(broker, stream, consumer_group):
    """Return each pending entry's delivery count, from the extended XPENDING form."""
    entries = broker._adapter._client.xpending_range(
        stream, consumer_group, min="-", max="+", count=1000
    )
    return {
        broker._adapter._decode_if_bytes(entry["message_id"]): entry["times_delivered"]
        for entry in entries
    }


@pytest.mark.redis
class TestRedisReadReturnsPendingFirst:
    def test_pending_entries_come_before_new_entries(self, redis_broker):
        stream = f"test_stream_{uuid4().hex[:8]}"
        consumer_group = f"test_group_{uuid4().hex[:8]}"

        pending_ids = _publish(redis_broker, stream, 3, "pending")
        assert len(redis_broker.read(stream, consumer_group, 3)) == 3
        new_ids = _publish(redis_broker, stream, 20, "new")

        messages = redis_broker.read(stream, consumer_group, 10)

        assert [msg[0] for msg in messages] == pending_ids + new_ids[:7]

    def test_pending_entries_can_fill_the_whole_batch(self, redis_broker):
        stream = f"test_stream_{uuid4().hex[:8]}"
        consumer_group = f"test_group_{uuid4().hex[:8]}"

        pending_ids = _publish(redis_broker, stream, 12, "pending")
        assert len(redis_broker.read(stream, consumer_group, 12)) == 12
        _publish(redis_broker, stream, 20, "new")

        messages = redis_broker.read(stream, consumer_group, 10)

        assert [msg[0] for msg in messages] == pending_ids[:10]

    def test_a_read_adds_one_delivery_to_each_entry_it_returns(self, redis_broker):
        stream = f"test_stream_{uuid4().hex[:8]}"
        consumer_group = f"test_group_{uuid4().hex[:8]}"

        pending_ids = _publish(redis_broker, stream, 3, "pending")
        redis_broker.read(stream, consumer_group, 3)
        new_ids = _publish(redis_broker, stream, 20, "new")

        redis_broker.read(stream, consumer_group, 10)

        expected = dict.fromkeys(pending_ids, 2)
        expected.update(dict.fromkeys(new_ids[:7], 1))
        assert _times_delivered(redis_broker, stream, consumer_group) == expected

    def test_a_pending_entry_with_a_deleted_payload_is_left_out(self, redis_broker):
        stream = f"test_stream_{uuid4().hex[:8]}"
        consumer_group = f"test_group_{uuid4().hex[:8]}"

        pending_ids = _publish(redis_broker, stream, 4, "pending")
        redis_broker.read(stream, consumer_group, 4)
        redis_broker._adapter._client.xdel(stream, pending_ids[1])
        new_ids = _publish(redis_broker, stream, 5, "new")

        messages = redis_broker.read(stream, consumer_group, 5)

        expected = [pending_ids[0], *pending_ids[2:], *new_ids[:2]]
        assert [msg[0] for msg in messages] == expected

    def test_a_read_pages_past_deleted_entries_that_fill_the_first_page(
        self, redis_broker
    ):
        stream = f"test_stream_{uuid4().hex[:8]}"
        consumer_group = f"test_group_{uuid4().hex[:8]}"

        pending_ids = _publish(redis_broker, stream, 4, "pending")
        redis_broker.read(stream, consumer_group, 4)
        redis_broker._adapter._client.xdel(stream, pending_ids[0], pending_ids[1])
        _publish(redis_broker, stream, 2, "new")

        messages = redis_broker.read(stream, consumer_group, 2)

        assert [msg[0] for msg in messages] == pending_ids[2:]

    def test_a_paged_read_adds_a_delivery_only_to_entries_it_returns(
        self, redis_broker
    ):
        stream = f"test_stream_{uuid4().hex[:8]}"
        consumer_group = f"test_group_{uuid4().hex[:8]}"

        pending_ids = _publish(redis_broker, stream, 8, "pending")
        redis_broker.read(stream, consumer_group, 8)
        redis_broker._adapter._client.xdel(stream, pending_ids[0])

        messages = redis_broker.read(stream, consumer_group, 4)

        assert [msg[0] for msg in messages] == pending_ids[1:5]
        # The deleted entry is acked, so it leaves the pending list.
        expected = dict.fromkeys(pending_ids[1:5], 2)
        expected.update(dict.fromkeys(pending_ids[5:], 1))
        assert _times_delivered(redis_broker, stream, consumer_group) == expected

    @pytest.mark.parametrize(
        "payload",
        ["1" * 5000, "[" * 100_000 + "]" * 100_000, "[1, 2]"],
        ids=["int-over-digit-limit", "deep-nesting", "not-an-object"],
    )
    def test_a_payload_json_cannot_load_does_not_block_later_reads(
        self, redis_broker, payload
    ):
        stream = f"test_stream_{uuid4().hex[:8]}"
        consumer_group = f"test_group_{uuid4().hex[:8]}"

        poison_id = redis_broker._adapter._decode_if_bytes(
            redis_broker._adapter._client.xadd(stream, {"data": payload})
        )
        new_ids = _publish(redis_broker, stream, 2, "new")

        first = redis_broker.read(stream, consumer_group, 1)
        second = redis_broker.read(stream, consumer_group, 3)

        assert first == [(poison_id, {})]
        assert [msg[0] for msg in second] == [poison_id, *new_ids]
        assert second[0][1] == {}


@pytest.mark.redis
class TestRedisPendingMessages:
    def test_read_returns_pending_before_new_messages(self, redis_broker):
        """get_next returns a new message before a pending one."""
        stream = f"test_stream_{uuid4().hex[:8]}"
        consumer_group = f"test_group_{uuid4().hex[:8]}"

        msg1 = {"data": "message_1", "order": 1}
        id1 = redis_broker.publish(stream, msg1)

        result1 = redis_broker.get_next(stream, consumer_group)
        assert result1 is not None
        assert result1[1] == msg1

        msg2 = {"data": "message_2", "order": 2}
        id2 = redis_broker.publish(stream, msg2)

        # get_next returns new messages before pending ones, so it never delivers a
        # message twice.
        result_next = redis_broker.get_next(stream, consumer_group)
        assert result_next is not None
        assert result_next[0] == id2
        assert result_next[1] == msg2

        redis_broker.ack(stream, id1, consumer_group)
        redis_broker.ack(stream, id2, consumer_group)

        result_final = redis_broker.get_next(stream, consumer_group)
        assert result_final is None

    def test_read_blocking_returns_pending_before_new(self, redis_broker):
        stream = f"test_stream_{uuid4().hex[:8]}"
        consumer_group = f"test_group_{uuid4().hex[:8]}"
        consumer_name = f"consumer_{uuid4().hex[:8]}"

        msg1 = {"data": "blocking_message_1"}
        id1 = redis_broker.publish(stream, msg1)

        messages = redis_broker.read_blocking(
            stream, consumer_group, consumer_name, timeout_ms=100, limit=1
        )
        assert len(messages) == 1
        assert messages[0][1] == msg1

        msg2 = {"data": "blocking_message_2"}
        id2 = redis_broker.publish(stream, msg2)

        messages = redis_broker.read_blocking(
            stream, consumer_group, consumer_name, timeout_ms=100, limit=1
        )
        assert len(messages) == 1
        assert messages[0][0] == id1
        assert messages[0][1] == msg1

        redis_broker.ack(stream, id1, consumer_group)

        messages = redis_broker.read_blocking(
            stream, consumer_group, consumer_name, timeout_ms=100, limit=1
        )
        assert len(messages) == 1
        assert messages[0][0] == id2
        assert messages[0][1] == msg2

    def test_multiple_pending_messages_returned(self, redis_broker):
        """get_next returns no pending message while it has no new one."""
        stream = f"test_stream_{uuid4().hex[:8]}"
        consumer_group = f"test_group_{uuid4().hex[:8]}"

        messages = []
        ids = []
        for i in range(5):
            msg = {"data": f"message_{i}", "index": i}
            msg_id = redis_broker.publish(stream, msg)
            messages.append(msg)
            ids.append(msg_id)

        read_messages = redis_broker.read(stream, consumer_group, 5)
        assert len(read_messages) == 5

        # get_next skips pending messages, so it never delivers one twice.
        pending_result = redis_broker.get_next(stream, consumer_group)
        assert pending_result is None

        new_msg = {"data": "new_message", "index": 99}
        new_id = redis_broker.publish(stream, new_msg)

        result = redis_broker.get_next(stream, consumer_group)
        assert result is not None
        assert result[0] == new_id
        assert result[1] == new_msg

    def test_nack_keeps_message_pending(self, redis_broker):
        stream = f"test_stream_{uuid4().hex[:8]}"
        consumer_group = f"test_group_{uuid4().hex[:8]}"

        msg = {"data": "nack_test"}
        msg_id = redis_broker.publish(stream, msg)

        result = redis_broker.get_next(stream, consumer_group)
        assert result is not None

        nack_success = redis_broker.nack(stream, msg_id, consumer_group)
        assert nack_success is True

        # get_next skips the pending message, so it returns nothing here.
        result2 = redis_broker.get_next(stream, consumer_group)
        assert result2 is None

        assert stream in redis_broker._adapter._get_streams_to_check()
        groups = redis_broker._consumer_groups()
        assert consumer_group in groups
        assert groups[consumer_group]["pending"] > 0

    def test_ack_removes_from_pending(self, redis_broker):
        stream = f"test_stream_{uuid4().hex[:8]}"
        consumer_group = f"test_group_{uuid4().hex[:8]}"

        msg = {"data": "ack_test"}
        msg_id = redis_broker.publish(stream, msg)

        result = redis_broker.get_next(stream, consumer_group)
        assert result is not None

        groups = redis_broker._consumer_groups()
        pending_before = groups[consumer_group]["pending"]
        assert pending_before > 0

        ack_success = redis_broker.ack(stream, msg_id, consumer_group)
        assert ack_success is True

        groups = redis_broker._consumer_groups()
        pending_after = groups[consumer_group]["pending"]
        assert pending_after == 0

        result2 = redis_broker.get_next(stream, consumer_group)
        assert result2 is None

    def test_read_blocking_with_timeout_and_pending(self, redis_broker):
        stream = f"test_stream_{uuid4().hex[:8]}"
        consumer_group = f"test_group_{uuid4().hex[:8]}"
        consumer_name = f"consumer_{uuid4().hex[:8]}"

        messages = redis_broker.read_blocking(
            stream, consumer_group, consumer_name, timeout_ms=100, limit=1
        )
        assert messages == []

        msg = {"data": "timeout_test"}
        msg_id = redis_broker.publish(stream, msg)

        messages = redis_broker.read_blocking(
            stream, consumer_group, consumer_name, timeout_ms=100, limit=1
        )
        assert len(messages) == 1

        start_time = time.time()
        messages = redis_broker.read_blocking(
            stream, consumer_group, consumer_name, timeout_ms=5000, limit=1
        )
        elapsed = time.time() - start_time

        assert elapsed < 1.0
        assert len(messages) == 1
        assert messages[0][0] == msg_id

    def test_consumer_isolation_with_pending(self, redis_broker):
        stream = f"test_stream_{uuid4().hex[:8]}"
        consumer_group = f"test_group_{uuid4().hex[:8]}"
        consumer1 = f"consumer1_{uuid4().hex[:8]}"
        consumer2 = f"consumer2_{uuid4().hex[:8]}"

        msg1 = {"data": "msg_for_consumer1"}
        msg2 = {"data": "msg_for_consumer2"}
        id1 = redis_broker.publish(stream, msg1)
        id2 = redis_broker.publish(stream, msg2)

        messages1 = redis_broker.read_blocking(
            stream, consumer_group, consumer1, timeout_ms=100, limit=1
        )
        assert len(messages1) == 1
        assert messages1[0][0] == id1

        messages2 = redis_broker.read_blocking(
            stream, consumer_group, consumer2, timeout_ms=100, limit=1
        )
        assert len(messages2) == 1
        assert messages2[0][0] == id2

        messages1_retry = redis_broker.read_blocking(
            stream, consumer_group, consumer1, timeout_ms=100, limit=1
        )
        assert len(messages1_retry) == 1
        assert messages1_retry[0][0] == id1

        messages2_retry = redis_broker.read_blocking(
            stream, consumer_group, consumer2, timeout_ms=100, limit=1
        )
        assert len(messages2_retry) == 1
        assert messages2_retry[0][0] == id2

    def test_pending_messages_with_read_multiple(self, redis_broker):
        stream = f"test_stream_{uuid4().hex[:8]}"
        consumer_group = f"test_group_{uuid4().hex[:8]}"

        published_ids = _publish(redis_broker, stream, 10, "batch")

        batch1 = redis_broker.read(stream, consumer_group, 5)
        assert [msg[0] for msg in batch1] == published_ids[:5]

        # read returns pending messages before new ones.
        batch2 = redis_broker.read(stream, consumer_group, 3)
        assert [msg[0] for msg in batch2] == published_ids[:3]

        for msg_id, _ in batch1:
            redis_broker.ack(stream, msg_id, consumer_group)

        batch3 = redis_broker.read(stream, consumer_group, 3)
        assert [msg[0] for msg in batch3] == published_ids[5:8]

    def test_pending_message_with_specific_consumer(self, redis_broker, test_domain):
        stream = f"test_stream_{uuid4().hex[:8]}"
        consumer_group = f"test_group_{uuid4().hex[:8]}"
        consumer_name = f"specific_consumer_{uuid4().hex[:8]}"

        msg = {"data": "persistent_pending"}
        msg_id = redis_broker.publish(stream, msg)

        messages = redis_broker.read_blocking(
            stream, consumer_group, consumer_name, timeout_ms=100, limit=1
        )
        assert len(messages) == 1

        new_broker = RedisBroker("test_new", test_domain, redis_broker._adapter.config)

        messages2 = new_broker.read_blocking(
            stream, consumer_group, consumer_name, timeout_ms=100, limit=1
        )
        assert len(messages2) == 1
        assert messages2[0][0] == msg_id
        assert messages2[0][1] == msg

        different_consumer = f"different_{uuid4().hex[:8]}"
        messages3 = new_broker.read_blocking(
            stream, consumer_group, different_consumer, timeout_ms=100, limit=1
        )
        assert len(messages3) == 0

    def test_empty_pending_messages(self, redis_broker):
        stream = f"test_stream_{uuid4().hex[:8]}"
        consumer_group = f"test_group_{uuid4().hex[:8]}"
        consumer_name = f"consumer_{uuid4().hex[:8]}"

        messages = redis_broker.read_blocking(
            stream, consumer_group, consumer_name, timeout_ms=100, limit=1
        )
        assert messages == []

        msg = {"data": "acked_message"}
        msg_id = redis_broker.publish(stream, msg)
        result = redis_broker.get_next(stream, consumer_group)
        assert result is not None
        redis_broker.ack(stream, msg_id, consumer_group)

        messages = redis_broker.read_blocking(
            stream, consumer_group, consumer_name, timeout_ms=100, limit=1
        )
        assert messages == []
