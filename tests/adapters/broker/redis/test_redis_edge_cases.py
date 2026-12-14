import json
import logging
import os
import socket
from unittest.mock import MagicMock, patch

import pytest
import redis

from protean.adapters.broker.redis import (
    _PUBLISHED_STREAMS_LIMIT,
    RedisBroker,
    get_field_value,
)
from protean.server.observatory.api import _parse_worker_key
from tests.shared import REDIS_URI


def _reply(*entries):
    """Build an XREADGROUP reply for ``test-stream`` from ``(id, label)`` pairs.

    A ``None`` label gives an entry whose payload was deleted.
    """
    return [
        (
            b"test-stream",
            [
                (
                    entry_id.encode(),
                    None
                    if label is None
                    else {b"data": json.dumps({"test": label}).encode()},
                )
                for entry_id, label in entries
            ],
        )
    ]


def _read_positions(mock_redis):
    """Return the ``(start ID, count)`` of each XREADGROUP call on ``test-stream``."""
    return [
        (call.args[2]["test-stream"], call.kwargs["count"])
        for call in mock_redis.xreadgroup.call_args_list
    ]


@pytest.mark.redis
class TestRedisEdgeCases:
    def test_read_new_messages_handle_redis_error_other_than_nogroup(self, test_domain):
        broker = RedisBroker("test_redis", test_domain, {"URI": f"{REDIS_URI}/0"})

        mock_redis = MagicMock()
        mock_redis.xreadgroup.side_effect = redis.ResponseError(
            "WRONGTYPE Operation against a key holding the wrong kind of value"
        )
        broker.redis_instance = mock_redis

        broker._created_groups_set.add("test-stream:test-group")

        result = broker._read_new_messages("test-stream", "test-group", 1)

        assert result == []
        mock_redis.xreadgroup.assert_called_once()

    def test_read_new_messages_response_with_empty_inner_messages(self, test_domain):
        broker = RedisBroker("test_redis", test_domain, {"URI": f"{REDIS_URI}/0"})

        mock_redis = MagicMock()
        mock_redis.xreadgroup.return_value = [("test-stream", [])]
        broker.redis_instance = mock_redis

        broker._created_groups_set.add("test-stream:test-group")

        result = broker._read_new_messages("test-stream", "test-group", 1)

        assert result == []

    def test_read_with_fields_none(self, test_domain):
        broker = RedisBroker("test_redis", test_domain, {"URI": f"{REDIS_URI}/0"})

        mock_redis = MagicMock()
        mock_redis.xreadgroup.side_effect = [
            [],
            _reply(("1-0", "data1"), ("1-1", None), ("1-2", "data2")),
        ]
        broker.redis_instance = mock_redis

        broker._created_groups_set.add("test-stream:test-group")

        messages = broker.read("test-stream", "test-group", 3)

        assert len(messages) == 2
        assert messages[0][1]["test"] == "data1"
        assert messages[1][1]["test"] == "data2"

    def test_read_pending_with_none_fields(self, test_domain):
        broker = RedisBroker("test_redis", test_domain, {"URI": f"{REDIS_URI}/0"})

        mock_redis = MagicMock()
        mock_redis.xreadgroup.side_effect = [
            _reply(("0-1", None), ("0-2", "data2"), ("0-3", None)),
            _reply(("1-0", "data1")),
        ]
        broker.redis_instance = mock_redis

        broker._created_groups_set.add("test-stream:test-group")

        messages = broker.read("test-stream", "test-group", 4)

        assert [msg[0] for msg in messages] == ["0-2", "1-0"]
        assert messages[0][1]["test"] == "data2"
        assert messages[1][1]["test"] == "data1"
        # The two entries with no payload do not count toward the limit.
        assert _read_positions(mock_redis) == [("0", 4), (">", 3)]
        mock_redis.xack.assert_called_once_with(
            "test-stream", "test-group", b"0-1", b"0-3"
        )

    def test_read_pages_past_pending_entries_with_no_payload(self, test_domain):
        broker = RedisBroker("test_redis", test_domain, {"URI": f"{REDIS_URI}/0"})

        mock_redis = MagicMock()
        mock_redis.xreadgroup.side_effect = [
            _reply(("0-1", None), ("0-2", None)),
            _reply(("0-3", "data3"), ("0-4", "data4")),
        ]
        broker.redis_instance = mock_redis

        broker._created_groups_set.add("test-stream:test-group")

        messages = broker.read("test-stream", "test-group", 2)

        assert [msg[0] for msg in messages] == ["0-3", "0-4"]
        assert _read_positions(mock_redis) == [("0", 2), ("0-2", 2)]

    def test_read_respects_message_limit(self, test_domain):
        broker = RedisBroker("test_redis", test_domain, {"URI": f"{REDIS_URI}/0"})

        mock_redis = MagicMock()
        mock_redis.xreadgroup.side_effect = [
            _reply(("0-1", "data1"), ("0-2", "data2"), ("0-3", "data3")),
        ]
        broker.redis_instance = mock_redis

        broker._created_groups_set.add("test-stream:test-group")

        messages = broker.read("test-stream", "test-group", 3)

        assert [msg[1]["test"] for msg in messages] == ["data1", "data2", "data3"]
        # Pending entries filled the batch, so no new entry is read.
        assert _read_positions(mock_redis) == [("0", 3)]

    def test_read_asks_for_only_the_remaining_count_of_new_entries(self, test_domain):
        broker = RedisBroker("test_redis", test_domain, {"URI": f"{REDIS_URI}/0"})

        mock_redis = MagicMock()
        mock_redis.xreadgroup.side_effect = [
            _reply(("0-1", "data1"), ("0-2", "data2")),
            _reply(("1-0", "data3"), ("1-1", "data4")),
        ]
        broker.redis_instance = mock_redis

        broker._created_groups_set.add("test-stream:test-group")

        messages = broker.read("test-stream", "test-group", 4)

        assert [msg[0] for msg in messages] == ["0-1", "0-2", "1-0", "1-1"]
        assert _read_positions(mock_redis) == [("0", 4), (">", 2)]

    def test_read_returns_pending_entries_when_the_new_read_fails(
        self, test_domain, caplog
    ):
        broker = RedisBroker("test_redis", test_domain, {"URI": f"{REDIS_URI}/0"})

        mock_redis = MagicMock()
        mock_redis.xreadgroup.side_effect = [
            _reply(("0-1", "data1")),
            redis.ResponseError("WRONGTYPE Operation against a key"),
        ]
        broker.redis_instance = mock_redis

        broker._created_groups_set.add("test-stream:test-group")

        with caplog.at_level(logging.ERROR, logger="protean.adapters.broker.redis"):
            messages = broker.read("test-stream", "test-group", 3)

        assert [msg[0] for msg in messages] == ["0-1"]
        assert "broker.redis.read_failed" in caplog.text

    def test_read_returns_earlier_pending_pages_when_a_later_page_fails(
        self, test_domain, caplog
    ):
        broker = RedisBroker("test_redis", test_domain, {"URI": f"{REDIS_URI}/0"})

        mock_redis = MagicMock()
        mock_redis.xreadgroup.side_effect = [
            _reply(("0-1", None), ("0-2", "data2")),
            redis.ResponseError("NOGROUP No such key"),
        ]
        broker.redis_instance = mock_redis

        broker._created_groups_set.add("test-stream:test-group")

        with caplog.at_level(logging.ERROR, logger="protean.adapters.broker.redis"):
            messages = broker.read("test-stream", "test-group", 2)

        assert [msg[0] for msg in messages] == ["0-2"]
        assert "broker.redis.read_failed" in caplog.text

    def test_read_returns_nothing_when_the_first_pending_page_fails(
        self, test_domain, caplog
    ):
        broker = RedisBroker("test_redis", test_domain, {"URI": f"{REDIS_URI}/0"})

        mock_redis = MagicMock()
        mock_redis.xreadgroup.side_effect = redis.ResponseError("NOGROUP No such key")
        broker.redis_instance = mock_redis

        broker._created_groups_set.add("test-stream:test-group")

        with caplog.at_level(logging.ERROR, logger="protean.adapters.broker.redis"):
            messages = broker.read("test-stream", "test-group", 2)

        assert messages == []
        assert "broker.redis.read_failed" in caplog.text

    def test_read_raises_a_lost_connection(self, test_domain):
        broker = RedisBroker("test_redis", test_domain, {"URI": f"{REDIS_URI}/0"})

        mock_redis = MagicMock()
        mock_redis.xreadgroup.side_effect = redis.ConnectionError("Connection lost")
        broker.redis_instance = mock_redis

        broker._created_groups_set.add("test-stream:test-group")

        with pytest.raises(redis.ConnectionError, match="Connection lost"):
            broker.read("test-stream", "test-group", 2)

    def test_two_brokers_get_distinct_consumer_names(self, test_domain):
        first = RedisBroker("a", test_domain, {"URI": f"{REDIS_URI}/0"})
        second = RedisBroker("b", test_domain, {"URI": f"{REDIS_URI}/0"})

        assert first._consumer_name != second._consumer_name

    def test_observatory_files_the_consumer_under_its_worker(self, test_domain):
        broker = RedisBroker("a", test_domain, {"URI": f"{REDIS_URI}/0"})

        assert _parse_worker_key(broker._consumer_name) == (
            socket.gethostname(),
            str(os.getpid()),
        )

    def test_read_blocking_with_pending_messages(self, test_domain):
        broker = RedisBroker("test_redis", test_domain, {"URI": f"{REDIS_URI}/0"})

        mock_redis = MagicMock()
        mock_redis.xreadgroup.side_effect = [
            [
                (
                    b"test-stream",
                    [
                        (b"0-1", {b"data": json.dumps({"test": "pending1"}).encode()}),
                        (b"0-2", {b"data": json.dumps({"test": "pending2"}).encode()}),
                    ],
                )
            ],
        ]
        broker.redis_instance = mock_redis

        broker._created_groups_set.add("test-stream:test-group")

        messages = broker.read_blocking(
            "test-stream", "test-group", "consumer1", timeout_ms=1000, limit=2
        )

        assert len(messages) == 2
        assert messages[0][1]["test"] == "pending1"
        assert messages[1][1]["test"] == "pending2"
        assert mock_redis.xreadgroup.call_count == 1

    def test_read_blocking_pending_with_none_fields(self, test_domain):
        broker = RedisBroker("test_redis", test_domain, {"URI": f"{REDIS_URI}/0"})

        mock_redis = MagicMock()
        mock_redis.xreadgroup.side_effect = [
            [
                (
                    b"test-stream",
                    [
                        (b"0-1", None),
                        (b"0-2", {b"data": json.dumps({"test": "pending1"}).encode()}),
                        (b"0-3", None),
                        (b"0-4", {b"data": json.dumps({"test": "pending2"}).encode()}),
                    ],
                )
            ],
        ]
        broker.redis_instance = mock_redis

        broker._created_groups_set.add("test-stream:test-group")

        messages = broker.read_blocking(
            "test-stream", "test-group", "consumer1", timeout_ms=1000, limit=4
        )

        assert len(messages) == 2
        assert messages[0][1]["test"] == "pending1"
        assert messages[1][1]["test"] == "pending2"

    def test_read_blocking_nogroup_error(self, test_domain, caplog):
        broker = RedisBroker("test_redis", test_domain, {"URI": f"{REDIS_URI}/0"})

        mock_redis = MagicMock()
        call_count = [0]

        def xreadgroup_side_effect(*args, **kwargs):
            call_count[0] += 1
            if call_count[0] <= 2:
                raise redis.ResponseError("NOGROUP No such consumer group")
            else:
                return []

        mock_redis.xreadgroup.side_effect = xreadgroup_side_effect
        mock_redis.xgroup_create.return_value = True
        broker.redis_instance = mock_redis

        with caplog.at_level(logging.DEBUG):
            messages = broker.read_blocking(
                "test-stream", "test-group", "consumer1", timeout_ms=100, limit=1
            )

        assert messages == []
        # read_blocking creates the group before its first read. On NOGROUP it
        # creates the group again and retries the read once. The retry raises
        # NOGROUP too, and the inner handler catches it.
        assert call_count[0] == 2
        assert mock_redis.xgroup_create.call_count == 2

    def test_read_blocking_other_response_error(self, test_domain, caplog):
        broker = RedisBroker("test_redis", test_domain, {"URI": f"{REDIS_URI}/0"})

        mock_redis = MagicMock()
        mock_redis.xreadgroup.side_effect = redis.ResponseError(
            "WRONGTYPE Operation against wrong key type"
        )
        broker.redis_instance = mock_redis

        broker._created_groups_set.add("test-stream:test-group")

        with caplog.at_level(logging.ERROR):
            messages = broker.read_blocking(
                "test-stream", "test-group", "consumer1", timeout_ms=100, limit=1
            )

        assert messages == []
        assert "broker.redis.read_blocking_failed" in caplog.text

    def test_read_blocking_unexpected_error(self, test_domain, caplog):
        broker = RedisBroker("test_redis", test_domain, {"URI": f"{REDIS_URI}/0"})

        mock_redis = MagicMock()
        mock_redis.xreadgroup.side_effect = ValueError("Unexpected error")
        broker.redis_instance = mock_redis

        broker._created_groups_set.add("test-stream:test-group")

        with caplog.at_level(logging.ERROR):
            messages = broker.read_blocking(
                "test-stream", "test-group", "consumer1", timeout_ms=100, limit=1
            )

        assert messages == []
        assert "broker.redis.read_blocking_failed" in caplog.text

    def test_create_group_existing_group_tracking(self, test_domain):
        broker = RedisBroker("test_redis", test_domain, {"URI": f"{REDIS_URI}/0"})

        mock_redis = MagicMock()
        mock_redis.xgroup_create.side_effect = redis.ResponseError(
            "BUSYGROUP Consumer Group name already exists"
        )
        broker.redis_instance = mock_redis

        assert "test-group" not in broker._group_creation_times

        broker.create_group("test-stream", "test-group")

        assert "test-group" in broker._group_creation_times
        assert broker._group_creation_times["test-group"] > 0
        assert "test-stream:test-group" in broker._created_groups_set

    def test_get_streams_to_check_with_no_separator(self, test_domain):
        broker = RedisBroker("test_redis", test_domain, {"URI": f"{REDIS_URI}/0"})

        broker._created_groups_set.add("test-stream:test-group")
        broker._created_groups_set.add("another-stream:another-group")
        broker._created_groups_set.add("invalid-entry")
        broker._created_groups_set.add("also-invalid")

        streams = broker._get_streams_to_check()

        assert "test-stream" in streams
        assert "another-stream" in streams
        assert "invalid-entry" not in streams
        assert "also-invalid" not in streams

    def test_get_streams_to_check_includes_published_streams(self, test_domain):
        broker = RedisBroker("test_redis", test_domain, {"URI": f"{REDIS_URI}/0"})
        broker.clear()

        broker.publish("published-only-stream", {"n": 1})

        assert broker._get_streams_to_check() == {"published-only-stream"}

        broker.clear()
        assert broker._get_streams_to_check() == set()

    def test_published_streams_keep_only_the_most_recent(self, test_domain):
        broker = RedisBroker("test_redis", test_domain, {"URI": f"{REDIS_URI}/0"})
        broker.clear()

        # The limit stops one stream per partition key from growing the record
        # without bound.
        for index in range(_PUBLISHED_STREAMS_LIMIT + 2):
            broker._record_published_stream(f"order:key-{index}")
        # Publishing again moves a stream to the newest end.
        broker._record_published_stream("order:key-2")
        broker._record_published_stream("order:new")

        streams = broker._get_streams_to_check()
        assert len(streams) == _PUBLISHED_STREAMS_LIMIT
        assert "order:key-2" in streams
        assert "order:new" in streams
        assert {"order:key-0", "order:key-1", "order:key-3"}.isdisjoint(streams)

        broker.clear()

    def test_extract_group_data_non_dict(self, test_domain):
        broker = RedisBroker("test_redis", test_domain, {"URI": f"{REDIS_URI}/0"})

        mock_redis = MagicMock()
        mock_redis.xinfo_groups.return_value = [
            {
                "name": b"group1",
                "pending": 5,
                "last-delivered-id": b"1-0",
            },
            "not-a-dict",
            None,
            {
                "name": b"group2",
                "pending": 3,
                "last-delivered-id": b"2-0",
            },
        ]
        mock_redis.xinfo_consumers.return_value = []
        broker.redis_instance = mock_redis

        stream_info = broker._get_stream_info("test-stream")

        assert stream_info is not None
        assert "group1" in stream_info
        assert "group2" in stream_info
        assert len(stream_info) == 2

    def test_get_field_value_conversion_failure(self, caplog):
        info_dict = {"pending": "not-a-number"}

        with caplog.at_level(logging.WARNING):
            result = get_field_value(info_dict, "pending", convert_to_int=True)

        assert result == 0
        assert "Failed to convert not-a-number to int" in caplog.text

    def test_calculate_message_counts_skips_keys_that_are_not_streams(
        self, test_domain
    ):
        broker = RedisBroker("test_redis", test_domain, {"URI": f"{REDIS_URI}/0"})

        mock_redis = MagicMock()
        types = {"stream-a": b"stream", "missing": b"none", "a-string": b"string"}
        mock_redis.type.side_effect = types.__getitem__
        mock_redis.xlen.return_value = 100
        mock_redis.xinfo_groups.return_value = [{"pending": 3}]
        broker.redis_instance = mock_redis

        for key in types:
            broker._created_groups_set.add(f"{key}:test-group")

        counts = broker._calculate_message_counts()

        assert counts["total_messages"] == 100
        assert counts["in_flight"] == 3
        mock_redis.xlen.assert_called_once_with("stream-a")
        mock_redis.xinfo_groups.assert_called_once_with("stream-a")

    def test_calculate_message_counts_logs_a_redis_error(self, test_domain, caplog):
        broker = RedisBroker("test_redis", test_domain, {"URI": f"{REDIS_URI}/0"})

        mock_redis = MagicMock()
        mock_redis.type.return_value = b"stream"
        mock_redis.xlen.return_value = 100
        mock_redis.xinfo_groups.side_effect = redis.ResponseError("NOPERM denied")
        broker.redis_instance = mock_redis
        broker._created_groups_set.add("test-stream:test-group")

        with caplog.at_level(logging.DEBUG, logger="protean.adapters.broker.redis"):
            counts = broker._calculate_message_counts()

        assert counts == {"total_messages": 0, "in_flight": 0, "failed": 0, "dlq": 0}
        assert "Error calculating message counts: NOPERM denied" in caplog.text

    def test_calculate_streams_info_stream_doesnt_exist(self, test_domain):
        broker = RedisBroker("test_redis", test_domain, {"URI": f"{REDIS_URI}/0"})

        # Redis TYPE returns "none" for a missing key.
        mock_redis = MagicMock()
        types = {
            "existing-stream": b"stream",
            "non-existing-stream": b"none",
            "another-missing": b"none",
        }
        mock_redis.type.side_effect = types.__getitem__
        broker.redis_instance = mock_redis

        for key in types:
            broker._created_groups_set.add(f"{key}:test-group")

        streams_info = broker._calculate_streams_info()

        assert streams_info["count"] == 1
        assert "existing-stream" in streams_info["names"]
        assert "non-existing-stream" not in streams_info["names"]
        assert "another-missing" not in streams_info["names"]

    def test_calculate_consumer_groups_info_no_separator(self, test_domain):
        broker = RedisBroker("test_redis", test_domain, {"URI": f"{REDIS_URI}/0"})

        broker._created_groups_set.add("stream1:group1")
        broker._created_groups_set.add("stream2:group2")
        broker._created_groups_set.add("invalid-no-separator")
        broker._created_groups_set.add("stream3:group1")

        groups_info = broker._calculate_consumer_groups_info()

        assert groups_info["count"] == 2
        assert "group1" in groups_info["names"]
        assert "group2" in groups_info["names"]
        assert len(groups_info["names"]) == 2

    def test_reconnect_failure(self, test_domain, caplog):
        broker = RedisBroker("test_redis", test_domain, {"URI": f"{REDIS_URI}/0"})

        mock_redis = MagicMock()
        mock_redis.ping.side_effect = redis.ConnectionError("Connection refused")
        broker.redis_instance = mock_redis

        with (
            patch(
                "redis.Redis.from_url",
                side_effect=Exception("Cannot create connection"),
            ),
            caplog.at_level(logging.ERROR),
        ):
            result = broker.reconnect()

        assert result is False
        assert "broker.redis.reconnect_failed" in caplog.text
        assert "Cannot create connection" in caplog.text
        assert "broker.redis.connection_exhausted" in caplog.text


@pytest.mark.redis
def test_read_blocking_connection_error_with_successful_retry(test_domain, caplog):
    stream = "test_stream"
    consumer_group = "test_consumer_group"
    consumer_name = "test_consumer"

    broker = test_domain.brokers["default"]
    broker.publish(stream, {"test": "data", "id": 1})

    adapter = broker._adapter

    original_read_blocking = adapter.read_blocking

    read_blocking_calls = []
    reconnect_calls = []

    def mock_read_blocking(*args, **kwargs):
        read_blocking_calls.append((args, kwargs))
        if len(read_blocking_calls) == 1:
            raise redis.ConnectionError("Connection lost to Redis server")
        else:
            return original_read_blocking(*args, **kwargs)

    def mock_reconnect():
        reconnect_calls.append(True)
        return True

    # The broker retries around its adapter, so the test patches the adapter.
    adapter.read_blocking = mock_read_blocking
    adapter.reconnect = mock_reconnect

    try:
        with caplog.at_level("WARNING"):
            result = broker.read_blocking(
                stream=stream,
                consumer_group=consumer_group,
                consumer_name=consumer_name,
                timeout_ms=1000,
                limit=1,
            )

            assert len(read_blocking_calls) == 2, (
                "Should have called the adapter's read_blocking twice (initial + retry)"
            )
            assert len(reconnect_calls) == 1, "Should have called reconnect once"

            first_call_args = read_blocking_calls[0]
            second_call_args = read_blocking_calls[1]

            assert first_call_args[0] == second_call_args[0], (
                "Args should be the same on retry"
            )
            assert first_call_args[1] == second_call_args[1], (
                "Kwargs should be the same on retry"
            )

            assert isinstance(result, list)
            assert len(result) == 1
            assert result[0][1]["test"] == "data"

            assert "Connection error during read_blocking" in caplog.text
            assert "Connection lost to Redis server" in caplog.text

    finally:
        del adapter.read_blocking
        del adapter.reconnect


# Engine shutdown closes the broker and sets ``redis_instance`` to ``None``. A late
# poll read, a publish or a test-teardown ``clear`` can still use the broker after
# that, and each must reconnect instead of raising ``AttributeError``.
@pytest.mark.redis
class TestRedisReconnectAfterClose:
    def test_publish_and_read_revive_after_close(self, test_domain):
        broker = RedisBroker("test_redis", test_domain, {"URI": f"{REDIS_URI}/0"})
        stream = "revive-stream"

        broker.publish(stream, {"first": "message"})

        broker.close()
        assert broker.redis_instance is None

        broker.publish(stream, {"second": "message"})
        assert broker.redis_instance is not None

        messages = broker.read(stream, "revive-group", limit=10)
        assert len(messages) >= 1

    def test_clear_revives_after_close(self, test_domain):
        broker = RedisBroker("test_redis", test_domain, {"URI": f"{REDIS_URI}/0"})
        broker.publish("some-stream", {"payload": "x"})

        broker.close()
        assert broker.redis_instance is None

        broker.clear()
        assert broker.redis_instance is not None

    def test_poll_loop_survives_midrun_close(self, test_domain):
        broker = RedisBroker("test_redis", test_domain, {"URI": f"{REDIS_URI}/0"})
        stream, group = "survive-stream", "survive-group"
        broker.create_group(stream, group)

        for i in range(3):
            broker.publish(stream, {"n": i})

        broker.close()
        assert broker.redis_instance is None

        collected = []
        for _ in range(5):
            batch = broker.read(stream, group, limit=10)
            for identifier, payload in batch:
                collected.append(payload)
                broker.ack(stream, identifier, group)

        assert broker.redis_instance is not None
        assert sorted(m["n"] for m in collected) == [0, 1, 2]
