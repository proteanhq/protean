import asyncio
from unittest.mock import MagicMock, patch

import pytest

from protean.server.subscription.stream_subscription import StreamSubscription


class _FakeHandler:
    __name__ = "FakeHandler"
    __module__ = "tests.priority"
    __qualname__ = "FakeHandler"


def _make_engine(priority_lanes_config=None, server_extras=None):
    server_config = {}
    if server_extras:
        server_config.update(server_extras)
    if priority_lanes_config is not None:
        server_config["priority_lanes"] = priority_lanes_config

    engine = MagicMock()
    engine.domain.config = {"server": server_config}
    engine.domain.brokers = {"default": MagicMock()}
    engine.shutting_down = False
    engine.draining = False
    engine.emitter = MagicMock()
    engine.loop = asyncio.new_event_loop()
    return engine


def _make_subscription(engine, stream_category="orders", **kwargs):
    return StreamSubscription(
        engine=engine,
        stream_category=stream_category,
        handler=_FakeHandler,
        **kwargs,
    )


class TestInitialization:
    def test_lanes_disabled_by_default(self):
        engine = _make_engine()
        sub = _make_subscription(engine)

        assert sub._lanes_enabled is False

    def test_lanes_enabled_from_config(self):
        engine = _make_engine(priority_lanes_config={"enabled": True})
        sub = _make_subscription(engine)

        assert sub._lanes_enabled is True

    def test_backfill_stream_name_default(self):
        engine = _make_engine(priority_lanes_config={"enabled": True})
        sub = _make_subscription(engine, stream_category="customer")

        assert sub._backfill_suffix == "backfill"
        assert sub.backfill_stream == "customer:backfill"

    def test_backfill_stream_name_custom_suffix(self):
        engine = _make_engine(
            priority_lanes_config={"enabled": True, "backfill_suffix": "migration"}
        )
        sub = _make_subscription(engine, stream_category="customer")

        assert sub._backfill_suffix == "migration"
        assert sub.backfill_stream == "customer:migration"

    @pytest.mark.asyncio
    async def test_initialize_creates_primary_consumer_group(self):
        engine = _make_engine()
        sub = _make_subscription(engine, stream_category="orders")

        await sub.initialize()

        broker = engine.domain.brokers["default"]
        broker._create_group.assert_any_call("orders", sub.consumer_group)

    @pytest.mark.asyncio
    async def test_initialize_creates_backfill_consumer_group_when_enabled(self):
        engine = _make_engine(priority_lanes_config={"enabled": True})
        sub = _make_subscription(engine, stream_category="orders")

        await sub.initialize()

        broker = engine.domain.brokers["default"]
        broker._create_group.assert_any_call("orders", sub.consumer_group)
        broker._create_group.assert_any_call("orders:backfill", sub.consumer_group)

    @pytest.mark.asyncio
    async def test_initialize_skips_backfill_group_when_disabled(self):
        engine = _make_engine()
        sub = _make_subscription(engine, stream_category="orders")

        await sub.initialize()

        broker = engine.domain.brokers["default"]
        assert broker._create_group.call_count == 1
        broker._create_group.assert_called_once_with("orders", sub.consumer_group)


class TestPriorityReading:
    @pytest.mark.asyncio
    async def test_primary_has_messages_reads_primary_only(self):
        engine = _make_engine(priority_lanes_config={"enabled": True})
        sub = _make_subscription(engine, stream_category="orders")
        sub.broker = engine.domain.brokers["default"]

        primary_messages = [("msg-1", {"data": "a"})]

        call_count = 0

        def _read_blocking(stream, **kwargs):
            nonlocal call_count
            call_count += 1
            if stream == "orders":
                return primary_messages
            return []

        sub.broker.read_blocking = MagicMock(side_effect=_read_blocking)
        sub.broker.read_blocking_streams = MagicMock(return_value={})

        processed_batches = []

        async def _fake_process_batch(messages, stream=None):
            processed_batches.append(messages)
            sub.keep_going = False

        sub.process_batch = _fake_process_batch

        await sub.poll()

        assert call_count == 1
        sub.broker.read_blocking.assert_called_once()
        assert sub.broker.read_blocking.call_args.kwargs["stream"] == "orders"
        sub.broker.read_blocking_streams.assert_not_called()
        assert processed_batches == [primary_messages]

    @pytest.mark.asyncio
    async def test_primary_empty_reads_both_streams(self):
        engine = _make_engine(priority_lanes_config={"enabled": True})
        sub = _make_subscription(engine, stream_category="orders")
        sub.broker = engine.domain.brokers["default"]

        backfill_messages = [("msg-bf-1", {"data": "b"})]
        sub.broker.read_blocking = MagicMock(return_value=[])
        sub.broker.read_blocking_streams = MagicMock(
            return_value={"orders": [], "orders:backfill": backfill_messages}
        )
        processed = []

        async def _fake_process_batch(messages, stream=None):
            processed.append((messages, stream))
            sub.keep_going = False

        sub.process_batch = _fake_process_batch

        await sub.poll()

        assert sub.broker.read_blocking.call_args.kwargs["stream"] == "orders"
        assert sub.broker.read_blocking_streams.call_args.kwargs["streams"] == [
            "orders",
            "orders:backfill",
        ]
        assert processed == [(backfill_messages, "orders:backfill")]

    @pytest.mark.asyncio
    async def test_primary_read_is_nonblocking(self):
        engine = _make_engine(priority_lanes_config={"enabled": True})
        sub = _make_subscription(engine, stream_category="orders")
        sub.broker = engine.domain.brokers["default"]

        captured_kwargs = {}

        def _read_blocking(stream, **kwargs):
            if stream == "orders":
                captured_kwargs.update(kwargs)
                return [("msg-1", {"data": "a"})]
            return []

        sub.broker.read_blocking = MagicMock(side_effect=_read_blocking)

        async def _fake_process_batch(messages, stream=None):
            sub.keep_going = False

        sub.process_batch = _fake_process_batch

        await sub.poll()

        assert captured_kwargs["timeout_ms"] == 0

    @pytest.mark.asyncio
    async def test_combined_read_is_blocking_with_cap(self):
        engine = _make_engine(
            priority_lanes_config={"enabled": True},
            server_extras={"stream_subscription": {"blocking_timeout_ms": 5000}},
        )
        sub = _make_subscription(engine, stream_category="orders")
        sub.broker = engine.domain.brokers["default"]

        sub.broker.read_blocking = MagicMock(return_value=[])
        sub.broker.read_blocking_streams = MagicMock(
            return_value={
                "orders": [],
                "orders:backfill": [("msg-bf-1", {"data": "b"})],
            }
        )

        async def _fake_process_batch(messages, stream=None):
            sub.keep_going = False

        sub.process_batch = _fake_process_batch

        await sub.poll()

        timeout_ms = sub.broker.read_blocking_streams.call_args.kwargs["timeout_ms"]
        # The combined read uses the smaller of the configured timeout and 1000 ms.
        assert timeout_ms == 1000

    @pytest.mark.asyncio
    async def test_combined_read_uses_configured_timeout_when_under_cap(self):
        engine = _make_engine(
            priority_lanes_config={"enabled": True},
            server_extras={"stream_subscription": {"blocking_timeout_ms": 500}},
        )
        sub = _make_subscription(engine, stream_category="orders")
        sub.broker = engine.domain.brokers["default"]

        sub.broker.read_blocking = MagicMock(return_value=[])
        sub.broker.read_blocking_streams = MagicMock(
            return_value={
                "orders": [],
                "orders:backfill": [("msg-bf-1", {"data": "b"})],
            }
        )

        async def _fake_process_batch(messages, stream=None):
            sub.keep_going = False

        sub.process_batch = _fake_process_batch

        await sub.poll()

        timeout_ms = sub.broker.read_blocking_streams.call_args.kwargs["timeout_ms"]
        assert timeout_ms == 500


class TestACKHandling:
    @pytest.mark.asyncio
    async def test_ack_primary_message_uses_primary_stream(self):
        engine = _make_engine(priority_lanes_config={"enabled": True})
        sub = _make_subscription(engine, stream_category="orders")
        sub.broker = engine.domain.brokers["default"]
        sub.broker.ack = MagicMock(return_value=True)

        result = await sub._acknowledge_message("msg-1", stream=sub.stream_category)

        sub.broker.ack.assert_called_once_with("orders", "msg-1", sub.consumer_group)
        assert result is True

    @pytest.mark.asyncio
    async def test_ack_backfill_message_uses_backfill_stream(self):
        engine = _make_engine(priority_lanes_config={"enabled": True})
        sub = _make_subscription(engine, stream_category="orders")
        sub.broker = engine.domain.brokers["default"]
        sub.broker.ack = MagicMock(return_value=True)

        result = await sub._acknowledge_message("msg-bf-1", stream=sub.backfill_stream)

        sub.broker.ack.assert_called_once_with(
            "orders:backfill", "msg-bf-1", sub.consumer_group
        )
        assert result is True

    @pytest.mark.asyncio
    async def test_nack_primary_message_uses_primary_stream(self):
        engine = _make_engine(priority_lanes_config={"enabled": True})
        sub = _make_subscription(engine, stream_category="orders")
        sub.broker = engine.domain.brokers["default"]

        # A zero delay keeps the test fast.
        sub.retry_delay_seconds = 0

        await sub._retry_message("msg-1", retry_count=1, stream=sub.stream_category)

        sub.broker.nack.assert_called_once_with("orders", "msg-1", sub.consumer_group)

    @pytest.mark.asyncio
    async def test_nack_backfill_message_uses_backfill_stream(self):
        engine = _make_engine(priority_lanes_config={"enabled": True})
        sub = _make_subscription(engine, stream_category="orders")
        sub.broker = engine.domain.brokers["default"]

        sub.retry_delay_seconds = 0

        await sub._retry_message("msg-bf-1", retry_count=1, stream=sub.backfill_stream)

        sub.broker.nack.assert_called_once_with(
            "orders:backfill", "msg-bf-1", sub.consumer_group
        )

    @pytest.mark.asyncio
    async def test_dlq_for_primary_uses_primary_dlq(self):
        engine = _make_engine(priority_lanes_config={"enabled": True})
        sub = _make_subscription(engine, stream_category="orders")
        sub.broker = engine.domain.brokers["default"]

        await sub.move_to_dlq("msg-1", {"data": "fail"}, stream=sub.stream_category)

        sub.broker.publish.assert_called_once()
        target_stream = sub.broker.publish.call_args[0][0]
        assert target_stream == "orders:dlq"

    @pytest.mark.asyncio
    async def test_dlq_for_backfill_uses_backfill_dlq(self):
        engine = _make_engine(priority_lanes_config={"enabled": True})
        sub = _make_subscription(engine, stream_category="orders")
        sub.broker = engine.domain.brokers["default"]

        await sub.move_to_dlq("msg-bf-1", {"data": "fail"}, stream=sub.backfill_stream)

        sub.broker.publish.assert_called_once()
        target_stream = sub.broker.publish.call_args[0][0]
        assert target_stream == "orders:backfill:dlq"


class TestStandardMode:
    @pytest.mark.asyncio
    async def test_standard_mode_unchanged(self):
        engine = _make_engine()
        sub = _make_subscription(engine, stream_category="orders")
        sub.broker = engine.domain.brokers["default"]

        standard_messages = [("msg-1", {"data": "a"})]

        def _read_blocking(stream, **kwargs):
            return standard_messages

        sub.broker.read_blocking = MagicMock(side_effect=_read_blocking)

        processed = []

        async def _fake_process_batch(messages, stream=None):
            processed.append(messages)
            sub.keep_going = False

        sub.process_batch = _fake_process_batch

        await sub.poll()

        # In standard mode ``poll()`` reads through ``get_next_batch_of_messages``.
        # That method calls ``read_blocking`` with the configured timeout.
        sub.broker.read_blocking.assert_called_once()
        call_kwargs = sub.broker.read_blocking.call_args.kwargs
        assert call_kwargs["stream"] == "orders"
        assert call_kwargs["timeout_ms"] == sub.blocking_timeout_ms
        assert call_kwargs["timeout_ms"] != 0

        assert len(processed) == 1
        assert processed[0] == standard_messages

    @pytest.mark.asyncio
    async def test_standard_mode_passes_primary_stream_to_process_batch(self):
        engine = _make_engine()
        sub = _make_subscription(engine, stream_category="orders")
        sub.broker = engine.domain.brokers["default"]

        sub.broker.read_blocking = MagicMock(return_value=[("msg-1", {"data": "a"})])

        streams_passed = []

        async def _capture_process_batch(messages, stream=None):
            streams_passed.append(stream)
            sub.keep_going = False

        sub.process_batch = _capture_process_batch

        await sub.poll()

        assert streams_passed == ["orders"]


class TestErrorHandling:
    @pytest.mark.asyncio
    async def test_primary_read_error_falls_through_to_combined_read(self):
        engine = _make_engine(priority_lanes_config={"enabled": True})
        sub = _make_subscription(engine, stream_category="orders")
        sub.broker = engine.domain.brokers["default"]

        backfill_messages = [("msg-bf-1", {"data": "b"})]
        reads = []

        def _read_blocking(stream, **kwargs):
            reads.append(stream)
            raise ConnectionError("Redis connection lost")

        def _read_blocking_streams(streams, **kwargs):
            reads.append(tuple(streams))
            return {"orders": [], "orders:backfill": backfill_messages}

        sub.broker.read_blocking = MagicMock(side_effect=_read_blocking)
        sub.broker.read_blocking_streams = MagicMock(side_effect=_read_blocking_streams)

        async def _fake_process_batch(messages, stream=None):
            sub.keep_going = False

        sub.process_batch = _fake_process_batch

        await sub.poll()

        assert reads == ["orders", ("orders", "orders:backfill")]

    @pytest.mark.asyncio
    async def test_combined_read_error_loops_back_to_primary(self):
        engine = _make_engine(priority_lanes_config={"enabled": True})
        sub = _make_subscription(engine, stream_category="orders")
        sub.broker = engine.domain.brokers["default"]

        iteration = 0
        reads = []

        def _read_blocking(stream, **kwargs):
            reads.append(stream)
            # The primary stream is empty on the first pass and has a message
            # on the next, which ends the loop.
            if iteration > 0:
                return [("msg-1", {"data": "a"})]
            return []

        def _read_blocking_streams(streams, **kwargs):
            nonlocal iteration
            iteration += 1
            reads.append(tuple(streams))
            raise ConnectionError("Redis connection lost on combined read")

        sub.broker.read_blocking = MagicMock(side_effect=_read_blocking)
        sub.broker.read_blocking_streams = MagicMock(side_effect=_read_blocking_streams)

        async def _fake_process_batch(messages, stream=None):
            sub.keep_going = False

        sub.process_batch = _fake_process_batch

        await sub.poll()

        assert reads == ["orders", ("orders", "orders:backfill"), "orders"]

    @pytest.mark.asyncio
    async def test_both_reads_error_continues_loop(self):
        engine = _make_engine(priority_lanes_config={"enabled": True})
        sub = _make_subscription(engine, stream_category="orders")
        sub.broker = engine.domain.brokers["default"]

        call_count = 0

        def _failing_read(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            if call_count > 3:
                sub.keep_going = False
                return {} if "streams" in kwargs else []
            raise ConnectionError("Redis down")

        sub.broker.read_blocking = MagicMock(side_effect=_failing_read)
        sub.broker.read_blocking_streams = MagicMock(side_effect=_failing_read)
        sub.process_batch = MagicMock()

        await sub.poll()

        assert call_count > 2
        sub.process_batch.assert_not_called()

    @pytest.mark.asyncio
    async def test_after_backfill_batch_error_primary_is_checked_first(self):
        engine = _make_engine(priority_lanes_config={"enabled": True})
        sub = _make_subscription(engine, stream_category="orders")
        sub.broker = engine.domain.brokers["default"]

        iteration = 0
        reads = []

        def _read_blocking(stream, **kwargs):
            reads.append(stream)
            # The primary stream is empty on the first pass and has a message
            # on the next, which ends the loop.
            if iteration > 0:
                return [("msg-1", {"data": "a"})]
            return []

        def _read_blocking_streams(streams, **kwargs):
            nonlocal iteration
            iteration += 1
            reads.append(tuple(streams))
            return {"orders": [], "orders:backfill": [("msg-bf-1", {"data": "b"})]}

        sub.broker.read_blocking = MagicMock(side_effect=_read_blocking)
        sub.broker.read_blocking_streams = MagicMock(side_effect=_read_blocking_streams)

        batch_count = 0

        async def _fake_process_batch(messages, stream=None):
            nonlocal batch_count
            batch_count += 1
            if batch_count == 1:
                # The first batch comes from the backfill stream.
                raise RuntimeError("Handler failed")
            sub.keep_going = False

        sub.process_batch = _fake_process_batch

        # The test checks read order, so it skips the backoff of one second after the error.
        real_sleep = asyncio.sleep

        async def _no_wait(delay):
            await real_sleep(0)

        with patch(
            "protean.server.subscription.stream_subscription.asyncio.sleep",
            side_effect=_no_wait,
        ):
            await sub.poll()

        assert reads == ["orders", ("orders", "orders:backfill"), "orders"]


class TestDLQMetadata:
    @pytest.mark.asyncio
    async def test_backfill_dlq_metadata_includes_backfill_stream(self):
        engine = _make_engine(priority_lanes_config={"enabled": True})
        sub = _make_subscription(engine, stream_category="orders")
        sub.broker = engine.domain.brokers["default"]

        captured_payloads = []
        sub.broker.publish = MagicMock(
            side_effect=lambda stream, payload: captured_payloads.append(
                (stream, payload)
            )
        )

        await sub.move_to_dlq(
            "msg-bf-1", {"data": "failed"}, stream=sub.backfill_stream
        )

        assert len(captured_payloads) == 1
        dlq_stream, dlq_payload = captured_payloads[0]

        assert dlq_stream == "orders:backfill:dlq"
        assert dlq_payload["_dlq_metadata"]["original_stream"] == "orders:backfill"
        assert dlq_payload["_dlq_metadata"]["original_id"] == "msg-bf-1"

    @pytest.mark.asyncio
    async def test_primary_dlq_metadata_includes_primary_stream(self):
        engine = _make_engine(priority_lanes_config={"enabled": True})
        sub = _make_subscription(engine, stream_category="orders")
        sub.broker = engine.domain.brokers["default"]

        captured_payloads = []
        sub.broker.publish = MagicMock(
            side_effect=lambda stream, payload: captured_payloads.append(
                (stream, payload)
            )
        )

        await sub.move_to_dlq("msg-1", {"data": "failed"}, stream=sub.stream_category)

        assert len(captured_payloads) == 1
        dlq_stream, dlq_payload = captured_payloads[0]

        assert dlq_stream == "orders:dlq"
        assert dlq_payload["_dlq_metadata"]["original_stream"] == "orders"


class TestMultipleSubscriptions:
    @pytest.mark.asyncio
    async def test_two_subscriptions_same_stream_independent_groups(self):
        engine = _make_engine(priority_lanes_config={"enabled": True})

        class _HandlerA:
            __name__ = "HandlerA"
            __module__ = "tests.priority"
            __qualname__ = "HandlerA"

        class _HandlerB:
            __name__ = "HandlerB"
            __module__ = "tests.priority"
            __qualname__ = "HandlerB"

        sub_a = StreamSubscription(
            engine=engine,
            stream_category="customer",
            handler=_HandlerA,
        )
        sub_b = StreamSubscription(
            engine=engine,
            stream_category="customer",
            handler=_HandlerB,
        )

        assert sub_a._lanes_enabled is True
        assert sub_b._lanes_enabled is True
        assert sub_a.backfill_stream == "customer:backfill"
        assert sub_b.backfill_stream == "customer:backfill"

        assert sub_a.consumer_group != sub_b.consumer_group

    @pytest.mark.asyncio
    async def test_two_subscriptions_initialize_both_create_groups(self):
        engine = _make_engine(priority_lanes_config={"enabled": True})

        class _HandlerA:
            __name__ = "HandlerA"
            __module__ = "tests.priority"
            __qualname__ = "HandlerA"

        class _HandlerB:
            __name__ = "HandlerB"
            __module__ = "tests.priority"
            __qualname__ = "HandlerB"

        sub_a = StreamSubscription(
            engine=engine,
            stream_category="customer",
            handler=_HandlerA,
        )
        sub_b = StreamSubscription(
            engine=engine,
            stream_category="customer",
            handler=_HandlerB,
        )

        broker = engine.domain.brokers["default"]

        await sub_a.initialize()
        await sub_b.initialize()

        # Each of the two subscriptions creates a group on the primary and the backfill stream.
        assert broker._create_group.call_count == 4
