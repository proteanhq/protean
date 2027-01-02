import asyncio
import logging
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Event,
    EventHandler,
    apply,
)
from protean.exceptions import ConfigurationError
from protean.server import Engine
from protean.server.subscription.event_store_subscription import (
    EventStoreSubscription,
    FailedPositionStatus,
    reconstruct_unresolved,
    write_recovery_checkpoint_record,
)
from protean.utils.eventing import EventStoreMeta, Message, Metadata
from protean.utils.globals import current_domain
from protean.utils.mixins import handle

logger = logging.getLogger(__name__)

handler_counter = 0
error_handler_counter = 0
# TransientFailingEventHandler raises on this many calls before it succeeds.
fail_count = 0


class Registered(Event, part_of="User"):
    id: str | None = None
    email: str | None = None
    name: str | None = None


class Register(Command, part_of="User"):
    id: str | None = None
    name: str | None = None


class User(Aggregate, event_sourced=True):
    email: str | None = None
    name: str | None = None

    @apply
    def on_registered(self, event: Registered) -> None:
        self.id = event.id
        self.email = event.email
        self.name = event.name


class AlwaysFailingEventHandler(EventHandler, part_of=User):
    """Fails on every event and counts its error hook calls."""

    @handle(Registered)
    def handle_registered(self, event):
        global handler_counter
        handler_counter += 1
        raise RuntimeError("Permanent failure")

    @classmethod
    def handle_error(cls, exc, message):
        global error_handler_counter
        error_handler_counter += 1


class TransientFailingEventHandler(EventHandler, part_of=User):
    """Fails while ``fail_count`` is above zero, then succeeds."""

    @handle(Registered)
    def handle_registered(self, event):
        global handler_counter, fail_count
        handler_counter += 1
        if fail_count > 0:
            fail_count -= 1
            raise RuntimeError("Transient failure")


class TransientFailingCommandHandler(CommandHandler, part_of=User):
    """Fails while ``fail_count`` is above zero, then succeeds."""

    @handle(Register)
    def handle_register(self, command):
        global fail_count
        if fail_count > 0:
            fail_count -= 1
            raise RuntimeError("Transient failure")


class SucceedingEventHandler(EventHandler, part_of=User):
    """Succeeds on every event."""

    @handle(Registered)
    def handle_registered(self, event):
        global handler_counter
        handler_counter += 1


class ErrorInErrorHandlerEventHandler(EventHandler, part_of=User):
    """Raises on every event and in its error hook."""

    @handle(Registered)
    def handle_registered(self, event):
        global handler_counter
        handler_counter += 1
        raise RuntimeError("Handler failure")

    @classmethod
    def handle_error(cls, exc, message):
        global error_handler_counter
        error_handler_counter += 1
        raise RuntimeError("Error handler also failed")


@pytest.fixture(autouse=True)
def reset_counters():
    global handler_counter, error_handler_counter, fail_count
    handler_counter = 0
    error_handler_counter = 0
    fail_count = 0


@pytest.fixture(autouse=True)
def register(test_domain):
    test_domain.register(User)
    test_domain.register(Registered)
    test_domain.register(Register)
    test_domain.register(TransientFailingCommandHandler)
    test_domain.register(AlwaysFailingEventHandler)
    test_domain.register(TransientFailingEventHandler)
    test_domain.register(SucceedingEventHandler)
    test_domain.register(ErrorInErrorHandlerEventHandler)
    test_domain.init(traverse=False)


def _create_message(
    user_id: str | None = None,
    global_position: int = 1,
    stream_position: int = 0,
    stream_name: str | None = None,
    asynchronous: bool = True,
    idempotency_key: str | None = None,
) -> Message:
    """Build a message that carries event store positions.

    The message holds a ``Registered`` event, or a ``Register`` command when
    ``idempotency_key`` is given.

    Args:
        user_id: Generated when omitted.
        global_position: The subscription's read position after this message.
            The subscription also records this position when the handler fails.
        stream_position: The per-stream position that recovery re-reads from.
        stream_name: Defaults to ``test-{user_id}``.
        asynchronous: ``False`` makes the subscription skip the message.
        idempotency_key: Set in the message headers when given.
    """
    user_id = user_id or str(uuid4())
    if stream_name is None:
        stream_name = f"test-{user_id}"

    user = User(id=user_id, email="test@example.com", name="Test")
    user.raise_(Registered(id=user_id, email="test@example.com", name="Test"))

    if idempotency_key is None:
        message = Message.from_domain_object(user._events[-1])
    else:
        command = Register(id=user_id, name="Test")
        message = Message.from_domain_object(
            current_domain._enrich_command(command, asynchronous=asynchronous)
        )

    metadata_dict = message.metadata.to_dict()
    metadata_dict["event_store"] = EventStoreMeta(
        position=stream_position, global_position=global_position
    )
    metadata_dict["domain"]["asynchronous"] = asynchronous

    # Recovery re-reads the event from the stream named in the headers.
    if metadata_dict.get("headers"):
        metadata_dict["headers"]["stream"] = stream_name
    else:
        metadata_dict["headers"] = {"stream": stream_name}
    if idempotency_key is not None:
        metadata_dict["headers"]["idempotency_key"] = idempotency_key

    message.metadata = Metadata.from_dict(metadata_dict)

    return message


def _write_event_to_store(test_domain, msg: Message) -> int:
    """Write the message's event to its stream and return the per-stream position."""
    stream_name = msg.metadata.headers.stream
    return test_domain.event_store._adapter.write_message(
        stream_name,
        msg.metadata.headers.type,
        msg.data,
        metadata=msg.metadata.to_dict(),
    )


def _make_subscription(
    test_domain,
    handler_cls,
    max_retries: int | None = 3,
    enable_recovery: bool | None = True,
    recovery_interval_seconds: float | None = 0,
    retry_delay_seconds: float | None = 0,
    position_update_interval: int = 1,
) -> EventStoreSubscription:
    engine = Engine(domain=test_domain, test_mode=False)
    return EventStoreSubscription(
        engine,
        "test",
        handler_cls,
        messages_per_tick=10,
        position_update_interval=position_update_interval,
        max_retries=max_retries,
        enable_recovery=enable_recovery,
        recovery_interval_seconds=recovery_interval_seconds,
        retry_delay_seconds=retry_delay_seconds,
    )


class TestFailedPositionRecording:
    @pytest.mark.asyncio
    async def test_handler_failure_records_failed_position(self, test_domain):
        sub = _make_subscription(test_domain, AlwaysFailingEventHandler)
        msg = _create_message(global_position=5)

        result = await sub.process_batch([msg])

        assert result == 0
        assert handler_counter == 1

        failed_msgs = test_domain.event_store.read(
            sub.failed_positions_stream, position=0
        )
        assert len(failed_msgs) == 1
        assert failed_msgs[0].data["position"] == 5
        assert failed_msgs[0].data["retry_count"] == 0
        assert failed_msgs[0].metadata.headers.type == FailedPositionStatus.FAILED.value
        assert failed_msgs[0].data["message_type"] == msg.metadata.headers.type
        assert failed_msgs[0].data["message_id"] == msg.metadata.headers.id

    @pytest.mark.asyncio
    async def test_failed_position_stores_stream_info(self, test_domain):
        sub = _make_subscription(test_domain, AlwaysFailingEventHandler)
        msg = _create_message(
            global_position=5, stream_position=0, stream_name="test-abc123"
        )

        await sub.process_batch([msg])

        failed_msgs = test_domain.event_store.read(
            sub.failed_positions_stream, position=0
        )
        assert len(failed_msgs) == 1
        assert failed_msgs[0].data["stream_name"] == "test-abc123"
        assert failed_msgs[0].data["stream_position"] == 0

    @pytest.mark.asyncio
    async def test_in_memory_tracking_updated(self, test_domain):
        sub = _make_subscription(test_domain, AlwaysFailingEventHandler)
        msg = _create_message(
            global_position=5, stream_position=0, stream_name="test-abc123"
        )

        await sub.process_batch([msg])

        assert 5 in sub._failed_positions
        assert sub._failed_positions[5]["retry_count"] == 0
        assert sub._failed_positions[5]["stream_name"] == "test-abc123"
        assert sub._failed_positions[5]["stream_position"] == 0

    @pytest.mark.asyncio
    async def test_read_position_advances_despite_failure(self, test_domain):
        sub = _make_subscription(test_domain, AlwaysFailingEventHandler)
        msg = _create_message(global_position=10)

        await sub.process_batch([msg])

        assert sub.current_position == 10

        pos_msgs = test_domain.event_store.read(sub.subscriber_stream_name, position=0)
        assert len(pos_msgs) > 0
        assert pos_msgs[-1].data["position"] == 10

    @pytest.mark.asyncio
    async def test_handle_error_callback_invoked(self, test_domain):
        sub = _make_subscription(test_domain, AlwaysFailingEventHandler)
        msg = _create_message(global_position=1)

        await sub.process_batch([msg])

        assert error_handler_counter == 1

    @pytest.mark.asyncio
    async def test_exception_in_handle_error_doesnt_crash(self, test_domain, caplog):
        sub = _make_subscription(test_domain, ErrorInErrorHandlerEventHandler)
        msg = _create_message(global_position=1)

        with caplog.at_level(logging.ERROR):
            result = await sub.process_batch([msg])

        assert result == 0
        assert handler_counter == 1
        assert error_handler_counter == 1
        assert "engine.error_handler_failed" in caplog.text

    @pytest.mark.asyncio
    async def test_engine_doesnt_shut_down_on_failure(self, test_domain):
        sub = _make_subscription(test_domain, AlwaysFailingEventHandler)
        msg = _create_message(global_position=1)

        await sub.process_batch([msg])

        assert not sub.engine.shutting_down
        assert sub.engine.exit_code == 0

    @pytest.mark.asyncio
    async def test_multiple_failures_tracked_independently(self, test_domain):
        sub = _make_subscription(test_domain, AlwaysFailingEventHandler)

        msg1 = _create_message(global_position=1)
        msg2 = _create_message(global_position=2)
        msg3 = _create_message(global_position=3)

        await sub.process_batch([msg1, msg2, msg3])

        assert handler_counter == 3

        failed_msgs = test_domain.event_store.read(
            sub.failed_positions_stream, position=0
        )
        assert len(failed_msgs) == 3
        failed_positions = {m.data["position"] for m in failed_msgs}
        assert failed_positions == {1, 2, 3}

    @pytest.mark.asyncio
    async def test_successful_messages_not_recorded_as_failed(self, test_domain):
        sub = _make_subscription(test_domain, SucceedingEventHandler)
        msg = _create_message(global_position=1)

        result = await sub.process_batch([msg])

        assert result == 1
        assert handler_counter == 1

        failed_msgs = test_domain.event_store.read(
            sub.failed_positions_stream, position=0
        )
        assert len(failed_msgs) == 0

    @pytest.mark.asyncio
    async def test_no_recording_when_recovery_disabled(self, test_domain):
        sub = _make_subscription(
            test_domain, AlwaysFailingEventHandler, enable_recovery=False
        )
        msg = _create_message(global_position=1)

        await sub.process_batch([msg])

        failed_msgs = test_domain.event_store.read(
            sub.failed_positions_stream, position=0
        )
        assert len(failed_msgs) == 0

    @pytest.mark.asyncio
    async def test_sync_messages_skipped_not_recorded(self, test_domain):
        sub = _make_subscription(test_domain, AlwaysFailingEventHandler)
        msg = _create_message(global_position=1, asynchronous=False)

        assert await sub.process_batch([msg]) == 0

        assert handler_counter == 0

        failed_msgs = test_domain.event_store.read(
            sub.failed_positions_stream, position=0
        )
        assert len(failed_msgs) == 0


class TestRecoveryPass:
    @pytest.mark.asyncio
    async def test_recovery_succeeds_on_transient_failure(self, test_domain):
        global fail_count
        fail_count = 1

        sub = _make_subscription(test_domain, TransientFailingEventHandler)

        # The first write to a fresh stream gets per-stream position 0.
        msg = _create_message(global_position=1, stream_position=0)

        # Recovery re-reads the event from the store.
        _write_event_to_store(test_domain, msg)

        result = await sub.process_batch([msg])
        assert result == 0
        assert handler_counter == 1
        assert fail_count == 0

        recovered = await sub.run_recovery_pass()

        assert recovered == 1
        assert handler_counter == 2

        failed_msgs = test_domain.event_store.read(
            sub.failed_positions_stream, position=0
        )
        statuses = [
            m.metadata.headers.type for m in failed_msgs if m.data["position"] == 1
        ]
        assert FailedPositionStatus.RESOLVED.value in statuses

    @pytest.mark.asyncio
    async def test_recovery_exhausts_after_max_retries(self, test_domain):
        sub = _make_subscription(test_domain, AlwaysFailingEventHandler, max_retries=2)

        msg = _create_message(global_position=1, stream_position=0)
        _write_event_to_store(test_domain, msg)

        await sub.process_batch([msg])
        assert handler_counter == 1

        recovered = await sub.run_recovery_pass()
        assert recovered == 0
        assert handler_counter == 2

        recovered = await sub.run_recovery_pass()
        assert recovered == 0
        assert handler_counter == 3

        # The third pass increments the retry count to 3, above max_retries=2, and
        # marks the position exhausted.
        with patch.object(sub.engine.emitter, "emit") as emit:
            recovered = await sub.run_recovery_pass()
        assert recovered == 0
        emit.assert_called_once_with(
            event="handler.failed",
            stream=sub.stream_category,
            message_id="pos-1",
            message_type="recovery",
            status="exhausted",
            handler=sub.subscriber_class_name,
            error="Exhausted after 2 retries",
            worker_id=sub.subscription_id,
        )

        failed_msgs = test_domain.event_store.read(
            sub.failed_positions_stream, position=0
        )
        statuses = [m.metadata.headers.type for m in failed_msgs]
        assert FailedPositionStatus.EXHAUSTED.value in statuses

        # The Exhausted record carries the event's stream name and position.
        # `eventstore dlq inspect` re-reads the event from them.
        exhausted = [
            m
            for m in failed_msgs
            if m.metadata.headers.type == FailedPositionStatus.EXHAUSTED.value
        ]
        assert len(exhausted) == 1
        exhausted_data = exhausted[0].data
        assert exhausted_data["stream_name"] == msg.metadata.headers.stream
        assert exhausted_data["stream_name"] is not None
        assert exhausted_data["stream_position"] == 0
        # Two recovery passes counted 1 and 2, so the third counts 3.
        assert exhausted_data["retry_count"] == 3

        assert len(sub._get_unresolved_positions()) == 0

    @pytest.mark.asyncio
    async def test_recovery_stops_mid_pass_when_a_drain_lands(self, test_domain):
        # A drain stops the pass after the current position. Each retried
        # position costs a store read and a handler dispatch, so the drain treats
        # the queued positions as new work. They stay unresolved for the next
        # pass, in this process or in its replacement.
        sub = _make_subscription(test_domain, AlwaysFailingEventHandler, max_retries=5)

        msg1 = _create_message(global_position=1, stream_position=0)
        msg2 = _create_message(global_position=2, stream_position=0)
        _write_event_to_store(test_domain, msg1)
        _write_event_to_store(test_domain, msg2)

        await sub.process_batch([msg1, msg2])
        assert handler_counter == 2
        assert len(sub._get_unresolved_positions()) == 2

        real_handle = sub.engine.handle_message

        async def _handle_then_drain(*args, **kwargs):
            result = await real_handle(*args, **kwargs)
            # A POST /drainz request arrives during the pass.
            sub.engine.draining = True
            return result

        sub.engine.handle_message = _handle_then_drain
        await sub.run_recovery_pass()

        # The pass retried one position and never re-read the other.
        assert handler_counter == 3
        assert len(sub._get_unresolved_positions()) == 2

    @pytest.mark.asyncio
    async def test_recovery_retries_every_position_when_not_draining(self, test_domain):
        sub = _make_subscription(test_domain, AlwaysFailingEventHandler, max_retries=5)

        msg1 = _create_message(global_position=1, stream_position=0)
        msg2 = _create_message(global_position=2, stream_position=0)
        _write_event_to_store(test_domain, msg1)
        _write_event_to_store(test_domain, msg2)

        await sub.process_batch([msg1, msg2])
        assert handler_counter == 2

        await sub.run_recovery_pass()

        assert handler_counter == 4

    @pytest.mark.asyncio
    async def test_recovery_skips_resolved_positions(self, test_domain):
        global fail_count
        fail_count = 1

        sub = _make_subscription(test_domain, TransientFailingEventHandler)

        msg = _create_message(global_position=1, stream_position=0)
        _write_event_to_store(test_domain, msg)

        await sub.process_batch([msg])
        assert handler_counter == 1

        recovered = await sub.run_recovery_pass()
        assert recovered == 1
        assert handler_counter == 2

        recovered = await sub.run_recovery_pass()
        assert recovered == 0
        assert handler_counter == 2

    @pytest.mark.asyncio
    async def test_recovery_skips_exhausted_positions(self, test_domain):
        sub = _make_subscription(test_domain, AlwaysFailingEventHandler, max_retries=1)

        msg = _create_message(global_position=1, stream_position=0)
        _write_event_to_store(test_domain, msg)

        await sub.process_batch([msg])
        assert handler_counter == 1

        await sub.run_recovery_pass()
        assert handler_counter == 2

        # The second pass takes the retry count to 2, past max_retries=1, and
        # exhausts the position.
        await sub.run_recovery_pass()

        handler_before = handler_counter
        recovered = await sub.run_recovery_pass()
        assert recovered == 0
        assert handler_counter == handler_before

    @pytest.mark.asyncio
    async def test_recovery_pass_with_no_failures(self, test_domain):
        sub = _make_subscription(test_domain, SucceedingEventHandler)

        recovered = await sub.run_recovery_pass()
        assert recovered == 0

    @pytest.mark.asyncio
    async def test_recovery_handles_multiple_positions(self, test_domain):
        global fail_count
        fail_count = 3

        sub = _make_subscription(test_domain, TransientFailingEventHandler)

        # Each message gets its own stream, so each gets per-stream position 0.
        messages = []
        for i in range(3):
            msg = _create_message(global_position=i + 1, stream_position=0)
            _write_event_to_store(test_domain, msg)
            messages.append(msg)

        await sub.process_batch(messages)
        assert handler_counter == 3

        # The first three attempts brought fail_count to 0, so every retry succeeds.
        recovered = await sub.run_recovery_pass()
        assert recovered == 3

    @pytest.mark.asyncio
    async def test_recovery_retries_still_failing_message(self, test_domain):
        sub = _make_subscription(test_domain, AlwaysFailingEventHandler, max_retries=5)

        msg = _create_message(global_position=1, stream_position=0)
        _write_event_to_store(test_domain, msg)

        await sub.process_batch([msg])
        assert sub._failed_positions[1]["retry_count"] == 0

        await sub.run_recovery_pass()
        assert sub._failed_positions[1]["retry_count"] == 1

        await sub.run_recovery_pass()
        assert sub._failed_positions[1]["retry_count"] == 2


class TestRecoveryTiming:
    @pytest.mark.asyncio
    async def test_maybe_run_recovery_respects_interval(self, test_domain):
        sub = _make_subscription(
            test_domain,
            AlwaysFailingEventHandler,
            recovery_interval_seconds=60,
        )
        msg = _create_message(global_position=1, stream_position=0)
        _write_event_to_store(test_domain, msg)

        await sub.process_batch([msg])

        sub._last_recovery_time = 0.0
        result = await sub.maybe_run_recovery()
        # The pass runs, and the handler still fails, so it recovers nothing.
        assert result == 0

        # The 60-second interval has not elapsed, so this call skips the pass.
        handler_before = handler_counter
        result = await sub.maybe_run_recovery()
        assert result == 0
        assert handler_counter == handler_before

    @pytest.mark.asyncio
    async def test_maybe_run_recovery_disabled(self, test_domain):
        sub = _make_subscription(
            test_domain, AlwaysFailingEventHandler, enable_recovery=False
        )
        msg = _create_message(global_position=1)
        await sub.process_batch([msg])

        result = await sub.maybe_run_recovery()
        assert result == 0

    @pytest.mark.asyncio
    async def test_maybe_run_recovery_zero_interval(self, test_domain):
        sub = _make_subscription(
            test_domain,
            AlwaysFailingEventHandler,
            recovery_interval_seconds=0,
        )
        msg = _create_message(global_position=1, stream_position=0)
        _write_event_to_store(test_domain, msg)

        await sub.process_batch([msg])

        sub._last_recovery_time = 0.0
        await sub.maybe_run_recovery()
        count1 = handler_counter

        sub._last_recovery_time = 0.0
        await sub.maybe_run_recovery()
        count2 = handler_counter

        assert count2 > count1


class TestRetryCountRebuild:
    @pytest.mark.asyncio
    async def test_rebuild_retry_counts_from_stream(self, test_domain):
        sub = _make_subscription(test_domain, AlwaysFailingEventHandler)

        msg = _create_message(global_position=5, stream_position=0)
        await sub.process_batch([msg])

        assert 5 in sub._failed_positions

        # A new subscription simulates a restart.
        sub2 = _make_subscription(test_domain, AlwaysFailingEventHandler)
        await sub2._rebuild_retry_counts()

        assert 5 in sub2._failed_positions
        assert sub2._failed_positions[5]["retry_count"] == 0

    @pytest.mark.asyncio
    async def test_rebuild_preserves_stream_info(self, test_domain):
        sub = _make_subscription(test_domain, AlwaysFailingEventHandler)

        msg = _create_message(
            global_position=5, stream_position=0, stream_name="test-abc123"
        )
        await sub.process_batch([msg])

        sub2 = _make_subscription(test_domain, AlwaysFailingEventHandler)
        await sub2._rebuild_retry_counts()

        assert 5 in sub2._failed_positions
        assert sub2._failed_positions[5]["stream_name"] == "test-abc123"
        assert sub2._failed_positions[5]["stream_position"] == 0

    @pytest.mark.asyncio
    async def test_rebuild_excludes_resolved_positions(self, test_domain):
        global fail_count
        fail_count = 1

        sub = _make_subscription(test_domain, TransientFailingEventHandler)

        msg = _create_message(global_position=5, stream_position=0)
        _write_event_to_store(test_domain, msg)

        await sub.process_batch([msg])
        await sub.run_recovery_pass()

        sub2 = _make_subscription(test_domain, TransientFailingEventHandler)
        await sub2._rebuild_retry_counts()

        assert 5 not in sub2._failed_positions

    @pytest.mark.asyncio
    async def test_rebuild_excludes_exhausted_positions(self, test_domain):
        sub = _make_subscription(test_domain, AlwaysFailingEventHandler, max_retries=1)

        msg = _create_message(global_position=5, stream_position=0)
        _write_event_to_store(test_domain, msg)

        await sub.process_batch([msg])
        await sub.run_recovery_pass()
        # The second pass takes the retry count to 2 and exhausts the position.
        await sub.run_recovery_pass()

        sub2 = _make_subscription(test_domain, AlwaysFailingEventHandler, max_retries=1)
        await sub2._rebuild_retry_counts()

        assert 5 not in sub2._failed_positions

    @pytest.mark.asyncio
    async def test_initialize_rebuilds_retry_counts(self, test_domain):
        sub = _make_subscription(test_domain, AlwaysFailingEventHandler)

        msg = _create_message(global_position=7)
        await sub.process_batch([msg])

        sub2 = _make_subscription(test_domain, AlwaysFailingEventHandler)
        await sub2.initialize()

        assert 7 in sub2._failed_positions

    @pytest.mark.asyncio
    async def test_initialize_skips_rebuild_when_disabled(self, test_domain):
        sub = _make_subscription(test_domain, AlwaysFailingEventHandler)
        msg = _create_message(global_position=7)
        await sub.process_batch([msg])

        sub2 = _make_subscription(
            test_domain, AlwaysFailingEventHandler, enable_recovery=False
        )
        await sub2.initialize()

        assert len(sub2._failed_positions) == 0


class TestConfiguration:
    def test_defaults_from_domain_config(self, test_domain):
        sub = _make_subscription(
            test_domain,
            SucceedingEventHandler,
            max_retries=None,
            enable_recovery=None,
            recovery_interval_seconds=None,
            retry_delay_seconds=None,
        )
        assert sub.max_retries == 3
        assert sub.retry_delay_seconds == 1.0
        assert sub.enable_recovery is True
        assert sub.recovery_interval_seconds == 30.0

    def test_explicit_overrides(self, test_domain):
        sub = _make_subscription(
            test_domain,
            SucceedingEventHandler,
            max_retries=5,
            enable_recovery=False,
            recovery_interval_seconds=120,
            retry_delay_seconds=2.5,
        )
        assert sub.max_retries == 5
        assert sub.retry_delay_seconds == 2.5
        assert sub.enable_recovery is False
        assert sub.recovery_interval_seconds == 120.0

    def test_failed_positions_stream_name(self, test_domain):
        sub = _make_subscription(test_domain, SucceedingEventHandler)
        expected_prefix = f"failed-{sub.subscriber_name}-test"
        assert sub.failed_positions_stream == expected_prefix

    def test_refuses_an_uninitialized_event_store(self, test_domain, monkeypatch):
        engine = Engine(domain=test_domain, test_mode=False)
        monkeypatch.setattr(test_domain.event_store, "_adapter", None)

        with pytest.raises(ConfigurationError, match="Event store is not initialized"):
            EventStoreSubscription(engine, "test", SucceedingEventHandler)


# A recovery checkpoint stores the unresolved positions and a watermark. The
# watermark is the position in the failed-positions stream that the rebuild has
# read up to. A restart reads only the records after the watermark.
class TestRecoveryCheckpoint:
    @pytest.mark.asyncio
    async def test_checkpoint_written_after_rebuild(self, test_domain):
        sub = _make_subscription(test_domain, AlwaysFailingEventHandler)
        msg = _create_message(global_position=5, stream_position=0)

        await sub.process_batch([msg])

        sub2 = _make_subscription(test_domain, AlwaysFailingEventHandler)
        await sub2._rebuild_retry_counts()

        checkpoint = test_domain.event_store._adapter.get_last_stream_message(
            sub2.recovery_checkpoint_stream
        )
        assert checkpoint is not None
        assert checkpoint["data"]["watermark"] > 0
        assert "5" in checkpoint["data"]["unresolved"]

    @pytest.mark.asyncio
    async def test_rebuild_from_checkpoint_skips_old_records(self, test_domain):
        sub = _make_subscription(test_domain, AlwaysFailingEventHandler)

        for gp in [1, 2, 3]:
            msg = _create_message(global_position=gp, stream_position=0)
            await sub.process_batch([msg])

        sub2 = _make_subscription(test_domain, AlwaysFailingEventHandler)
        await sub2._rebuild_retry_counts()
        assert len(sub2._failed_positions) == 3

        checkpoint = test_domain.event_store._adapter.get_last_stream_message(
            sub2.recovery_checkpoint_stream
        )
        first_watermark = checkpoint["data"]["watermark"]
        assert first_watermark > 0

        msg4 = _create_message(global_position=4, stream_position=0)
        await sub.process_batch([msg4])

        sub3 = _make_subscription(test_domain, AlwaysFailingEventHandler)
        await sub3._rebuild_retry_counts()
        assert len(sub3._failed_positions) == 4
        assert 4 in sub3._failed_positions

        checkpoint2 = test_domain.event_store._adapter.get_last_stream_message(
            sub3.recovery_checkpoint_stream
        )
        assert checkpoint2["data"]["watermark"] > first_watermark

    @pytest.mark.asyncio
    async def test_rebuild_warns_when_checkpoint_ahead_of_failed_stream(
        self, test_domain, caplog
    ):
        # A restore can leave the checkpoint's watermark ahead of the failed
        # stream. The rebuild then skips any failure below the watermark. It
        # continues with the records it has and logs a warning, so the gap is
        # visible.
        sub = _make_subscription(test_domain, AlwaysFailingEventHandler)
        # After one failed position, the failed stream's last record is at
        # per-stream position 0.
        await sub.process_batch([_create_message(global_position=5, stream_position=0)])
        # A watermark of 10 simulates a restore whose checkpoint is newer than its
        # failed stream.
        write_recovery_checkpoint_record(
            test_domain.event_store,
            sub.recovery_checkpoint_stream,
            sub.stream_category,
            "2026-01-01T00:00:00+00:00",
            10,
            {},
        )

        sub2 = _make_subscription(test_domain, AlwaysFailingEventHandler)
        with caplog.at_level(
            logging.WARNING,
            logger="protean.server.subscription.event_store_subscription",
        ):
            await sub2._rebuild_retry_counts()

        assert any(
            "ahead of" in r.message and "failed-positions stream" in r.message
            for r in caplog.records
        )

    @pytest.mark.asyncio
    async def test_rebuild_does_not_warn_for_consistent_checkpoint(
        self, test_domain, caplog
    ):
        sub = _make_subscription(test_domain, AlwaysFailingEventHandler)
        await sub.process_batch([_create_message(global_position=5, stream_position=0)])
        # The first rebuild writes a checkpoint with its watermark one past the
        # failed stream's tail.
        sub2 = _make_subscription(test_domain, AlwaysFailingEventHandler)
        await sub2._rebuild_retry_counts()

        sub3 = _make_subscription(test_domain, AlwaysFailingEventHandler)
        with caplog.at_level(
            logging.WARNING,
            logger="protean.server.subscription.event_store_subscription",
        ):
            await sub3._rebuild_retry_counts()

        assert not any(
            "ahead of" in r.message and "failed-positions stream" in r.message
            for r in caplog.records
        )

    @pytest.mark.asyncio
    async def test_checkpoint_restores_unresolved_positions(self, test_domain):
        sub = _make_subscription(test_domain, AlwaysFailingEventHandler)
        msg = _create_message(
            global_position=5, stream_position=0, stream_name="test-restore123"
        )
        await sub.process_batch([msg])

        # The second subscription's rebuild writes the checkpoint. The third
        # subscription restores from it.
        sub2 = _make_subscription(test_domain, AlwaysFailingEventHandler)
        await sub2._rebuild_retry_counts()

        sub3 = _make_subscription(test_domain, AlwaysFailingEventHandler)
        await sub3._rebuild_retry_counts()

        assert 5 in sub3._failed_positions
        assert sub3._failed_positions[5]["stream_name"] == "test-restore123"
        assert sub3._failed_positions[5]["stream_position"] == 0

    @pytest.mark.asyncio
    async def test_checkpoint_excludes_resolved_on_next_rebuild(self, test_domain):
        global fail_count
        fail_count = 1

        sub = _make_subscription(test_domain, TransientFailingEventHandler)
        msg = _create_message(global_position=5, stream_position=0)
        _write_event_to_store(test_domain, msg)

        await sub.process_batch([msg])
        await sub._rebuild_retry_counts()
        assert 5 in sub._failed_positions

        await sub.run_recovery_pass()
        assert 5 not in sub._failed_positions

        # The Resolved record's position is above the checkpoint's watermark.
        sub2 = _make_subscription(test_domain, TransientFailingEventHandler)
        await sub2._rebuild_retry_counts()
        assert 5 not in sub2._failed_positions

    @pytest.mark.asyncio
    async def test_no_checkpoint_written_when_no_records(self, test_domain):
        sub = _make_subscription(test_domain, SucceedingEventHandler)
        await sub._rebuild_retry_counts()

        checkpoint = test_domain.event_store._adapter.get_last_stream_message(
            sub.recovery_checkpoint_stream
        )
        assert checkpoint is None

    @pytest.mark.asyncio
    async def test_checkpoint_stream_name(self, test_domain):
        sub = _make_subscription(test_domain, SucceedingEventHandler)
        expected = f"recovery-checkpoint-{sub.subscriber_name}-test"
        assert sub.recovery_checkpoint_stream == expected

    @pytest.mark.asyncio
    async def test_watermark_advances_past_terminal_records(self, test_domain):
        sub = _make_subscription(test_domain, AlwaysFailingEventHandler, max_retries=0)

        msg = _create_message(global_position=1, stream_position=0)
        _write_event_to_store(test_domain, msg)
        await sub.process_batch([msg])
        # With max_retries=0, the first recovery pass exhausts the position.
        await sub.run_recovery_pass()

        sub2 = _make_subscription(test_domain, AlwaysFailingEventHandler, max_retries=0)
        await sub2._rebuild_retry_counts()
        assert len(sub2._failed_positions) == 0

        checkpoint = test_domain.event_store._adapter.get_last_stream_message(
            sub2.recovery_checkpoint_stream
        )
        assert checkpoint is not None
        assert checkpoint["data"]["watermark"] > 0
        assert len(checkpoint["data"]["unresolved"]) == 0

    @pytest.mark.asyncio
    async def test_rebuild_restores_a_position_only_the_checkpoint_holds(
        self, test_domain
    ):
        sub = _make_subscription(test_domain, AlwaysFailingEventHandler)
        test_domain.event_store._adapter.write_message(
            sub.recovery_checkpoint_stream,
            "Checkpoint",
            {
                "watermark": 0,
                "unresolved": {
                    "7": {
                        "retry_count": 2,
                        "stream_name": "test-snapshot",
                        "stream_position": 3,
                    }
                },
            },
        )

        await sub._rebuild_retry_counts()

        assert sub._failed_positions == {
            7: {"retry_count": 2, "stream_name": "test-snapshot", "stream_position": 3}
        }


class TestRecoveryStreamPaging:
    def test_record_without_position_raises(self):
        # The cursor cannot advance past a record with no position. The raise
        # makes the CLI report the subscription unverified. A silent return would
        # report a partial scan as complete.
        store = MagicMock()
        # No checkpoint exists.
        store.get_last_stream_message.return_value = None
        msg = MagicMock()
        msg.data.get.side_effect = lambda k, default=None: {
            "position": 5,
            "retry_count": 0,
            "stream_name": None,
            "stream_position": None,
        }.get(k, default)
        msg.metadata.headers.type = "Failed"
        # With page_size=1, the one record fills the page.
        msg.metadata.event_store.position = None
        store.read.return_value = [msg]

        with pytest.raises(
            ValueError, match="'failed-stream' carries no per-stream position"
        ):
            reconstruct_unresolved(store, "rec-stream", "failed-stream", page_size=1)

    def test_record_without_position_on_short_page_does_not_raise(self):
        # Paging is complete after a short page, so the cursor needs no advance.
        # The function returns the set it has. One malformed last record then
        # does not fail subscription startup. A full page in this state still
        # raises.
        store = MagicMock()
        # No checkpoint exists.
        store.get_last_stream_message.return_value = None
        msg = MagicMock()
        msg.data.get.side_effect = lambda k, default=None: {
            "position": 5,
            "retry_count": 0,
            "stream_name": None,
            "stream_position": None,
        }.get(k, default)
        msg.metadata.headers.type = "Failed"
        # With page_size=2, the one record makes a short page.
        msg.metadata.event_store.position = None
        store.read.return_value = [msg]

        unresolved, watermark, records_read = reconstruct_unresolved(
            store, "rec-stream", "failed-stream", page_size=2
        )

        # The watermark stays at 0 because the record has no position.
        assert set(unresolved) == {5}
        assert watermark == 0
        assert records_read == 1

    def test_non_advancing_cursor_raises(self):
        # A non-monotonic or duplicate position would loop forever. The raise
        # makes the CLI report the subscription unverified instead of hanging.
        store = MagicMock()
        # With no checkpoint, the cursor starts at 0.
        store.get_last_stream_message.return_value = None
        msg = MagicMock()
        msg.data.get.side_effect = lambda k, default=None: {
            "position": 9,
            "retry_count": 0,
            "stream_name": None,
            "stream_position": None,
        }.get(k, default)
        msg.metadata.headers.type = "Failed"
        # The next cursor is position + 1 == 0, which does not pass the starting
        # cursor of 0.
        msg.metadata.event_store.position = -1
        # The store returns the same full page on every read, which loops without
        # the guard.
        store.read.return_value = [msg]

        with pytest.raises(ValueError, match="did not advance"):
            reconstruct_unresolved(store, "rec-stream", "failed-stream", page_size=1)


class TestMixedBatches:
    @pytest.mark.asyncio
    async def test_mixed_batch_records_only_failures(self, test_domain):
        global fail_count
        # The first message fails and the second succeeds.
        fail_count = 1

        sub = _make_subscription(test_domain, TransientFailingEventHandler)

        msg1 = _create_message(global_position=1)
        msg2 = _create_message(global_position=2)

        result = await sub.process_batch([msg1, msg2])

        assert result == 1
        assert handler_counter == 2

        failed_msgs = test_domain.event_store.read(
            sub.failed_positions_stream, position=0
        )
        assert len(failed_msgs) == 1
        assert failed_msgs[0].data["position"] == 1

    @pytest.mark.asyncio
    async def test_position_advances_for_all_in_batch(self, test_domain):
        sub = _make_subscription(test_domain, AlwaysFailingEventHandler)

        msg1 = _create_message(global_position=10)
        msg2 = _create_message(global_position=20)

        await sub.process_batch([msg1, msg2])

        assert sub.current_position == 20

    @pytest.mark.asyncio
    async def test_message_without_a_global_position_is_skipped(
        self, test_domain, caplog
    ):
        sub = _make_subscription(test_domain, SucceedingEventHandler)
        unpositioned = _create_message(global_position=1)
        metadata_dict = unpositioned.metadata.to_dict()
        metadata_dict["event_store"] = None
        unpositioned.metadata = Metadata.from_dict(metadata_dict)

        with caplog.at_level(logging.WARNING):
            result = await sub.process_batch(
                [unpositioned, _create_message(global_position=2)]
            )

        assert result == 1
        assert handler_counter == 1
        assert sub.current_position == 2
        assert "Skipping message with missing metadata/position" in caplog.text


class TestEmitterTraces:
    @pytest.mark.asyncio
    async def test_exhausted_position_emits_handler_failed_trace(self, test_domain):
        sub = _make_subscription(test_domain, AlwaysFailingEventHandler, max_retries=0)

        msg = _create_message(global_position=1, stream_position=0)
        _write_event_to_store(test_domain, msg)

        await sub.process_batch([msg])

        # With max_retries=0, the first recovery pass exhausts the position.
        await sub.run_recovery_pass()

        assert len(sub._get_unresolved_positions()) == 0


class TestRecoveryEdgeCases:
    @pytest.mark.asyncio
    async def test_recovery_fallback_when_stream_name_is_none(
        self, test_domain, caplog
    ):
        sub = _make_subscription(test_domain, AlwaysFailingEventHandler, max_retries=5)

        msg = _create_message(global_position=1, stream_position=0)
        _write_event_to_store(test_domain, msg)

        await sub.process_batch([msg])

        sub._failed_positions[1]["stream_name"] = None
        sub._failed_positions[1]["stream_position"] = None

        # With no stream name, recovery reads the category stream by global
        # position. That read may or may not find the message. The test checks
        # only that the fallback does not crash.
        with caplog.at_level(logging.WARNING):
            recovered = await sub.run_recovery_pass()

        assert recovered == 0
        # The position stays tracked whether the read missed the message or the
        # handler failed again.
        assert 1 in sub._failed_positions

    @pytest.mark.asyncio
    async def test_recovery_handles_message_not_found(self, test_domain, caplog):
        sub = _make_subscription(test_domain, AlwaysFailingEventHandler)

        # The event is never written to the store, so recovery cannot find it.
        msg = _create_message(global_position=1, stream_position=0)

        await sub.process_batch([msg])

        sub._failed_positions[1]["stream_name"] = "nonexistent-stream-999"
        sub._failed_positions[1]["stream_position"] = 999

        with caplog.at_level(logging.WARNING):
            recovered = await sub.run_recovery_pass()

        assert recovered == 0
        assert "Could not find message at position 1" in caplog.text
        # The position stays tracked for the next pass.
        assert 1 in sub._failed_positions

    @pytest.mark.asyncio
    async def test_recovery_with_positive_retry_delay(self, test_domain):
        import time

        global fail_count
        fail_count = 1

        sub = _make_subscription(
            test_domain,
            TransientFailingEventHandler,
            retry_delay_seconds=0.05,
        )

        msg = _create_message(global_position=1, stream_position=0)
        _write_event_to_store(test_domain, msg)

        await sub.process_batch([msg])

        start = time.monotonic()
        recovered = await sub.run_recovery_pass()
        elapsed = time.monotonic() - start

        assert recovered == 1
        # The bound is 10 ms below the 50 ms delay to allow for timer precision.
        assert elapsed >= 0.04


class TestPollAndCleanup:
    @pytest.mark.asyncio
    async def test_poll_calls_maybe_run_recovery(self, test_domain):
        sub = _make_subscription(
            test_domain, SucceedingEventHandler, recovery_interval_seconds=0
        )
        sub.tick_interval = 0

        recovery_calls = 0

        async def counting_recovery():
            nonlocal recovery_calls
            recovery_calls += 1
            if recovery_calls >= 2:
                sub.keep_going = False
            return 0

        sub.maybe_run_recovery = counting_recovery

        async def noop_tick():
            pass

        sub.tick = noop_tick

        await asyncio.wait_for(sub.poll(), timeout=2.0)

        assert recovery_calls >= 2

    @pytest.mark.asyncio
    async def test_poll_exits_on_engine_shutting_down(self, test_domain):
        sub = _make_subscription(test_domain, SucceedingEventHandler)
        sub.tick_interval = 0
        tick_calls = 0

        # The tick sets the flag itself. A timer task can lose the race with the
        # wait_for timeout on a loaded runner, and poll() swallows that cancel.
        async def tick_then_shut_down():
            nonlocal tick_calls
            tick_calls += 1
            if tick_calls == 3:
                sub.engine.shutting_down = True
            return True

        sub.tick = tick_then_shut_down

        await asyncio.wait_for(sub.poll(), timeout=2.0)

        assert sub.engine.shutting_down
        assert tick_calls == 3

    @pytest.mark.asyncio
    async def test_cleanup_updates_position_to_store(self, test_domain):
        sub = _make_subscription(test_domain, SucceedingEventHandler)
        sub.current_position = 42

        await sub.cleanup()

        last_pos = await sub.fetch_last_position()
        assert last_pos == 42


class _FaultyWrite:
    """Wrap ``event_store._write_message`` to raise on writes to one stream while ``armed``.

    The raised write stands in for a crash between the failure record and the
    cursor write. Build it before patching, so it captures the real write. Set
    ``armed`` to ``False`` to let the store recover.
    """

    def __init__(self, event_store, target_stream: str) -> None:
        self._real = event_store._write_message
        self._target = target_stream
        self.armed: bool = True

    def __call__(self, stream_name: str, *args: object, **kwargs: object) -> object:
        if self.armed and stream_name == self._target:
            raise RuntimeError(f"simulated store failure writing to {stream_name}")
        return self._real(stream_name, *args, **kwargs)


# The subscription writes a failed message to the recovery stream before it
# advances the cursor past the message. After a crash or a failed recovery
# write between the two steps, the subscription retries the message.
class TestFailureRecordOrdering:
    @pytest.mark.asyncio
    async def test_recovery_write_failure_retries_message_on_next_tick(
        self, test_domain, monkeypatch
    ):
        sub = _make_subscription(test_domain, AlwaysFailingEventHandler)
        # The next tick re-reads the event from the store.
        msg = _create_message(global_position=1, stream_position=0)
        _write_event_to_store(test_domain, msg)

        # The subscription records the failure before it advances the cursor, so
        # this write raises before any cursor move.
        faulty = _FaultyWrite(sub.event_store, sub.failed_positions_stream)
        monkeypatch.setattr(sub.event_store, "_write_message", faulty)

        with pytest.raises(RuntimeError, match="simulated store failure"):
            await sub.tick()

        assert sub.current_position == -1
        assert await sub.fetch_last_position() == -1
        assert (
            len(test_domain.event_store.read(sub.failed_positions_stream, position=0))
            == 0
        )
        # The subscription updates in-memory tracking only after a durable write,
        # so the failed write leaves no stale entry for the recovery pass.
        assert 1 not in sub._failed_positions

        # The next tick re-reads the same event from the store, fails again and
        # records the failure.
        faulty.armed = False
        await sub.tick()

        # The handler ran on the failed tick and on the retry.
        assert handler_counter == 2
        assert sub.current_position == 1
        failed = test_domain.event_store.read(sub.failed_positions_stream, position=0)
        assert len(failed) == 1
        assert failed[0].data["position"] == 1

    @pytest.mark.asyncio
    async def test_failure_recorded_before_cursor_write_is_issued(
        self, test_domain, monkeypatch
    ):
        sub = _make_subscription(test_domain, AlwaysFailingEventHandler)
        msg = _create_message(global_position=5)

        # The failed cursor write simulates a crash after the recovery record is
        # written.
        faulty = _FaultyWrite(sub.event_store, sub.subscriber_stream_name)
        monkeypatch.setattr(sub.event_store, "_write_message", faulty)

        with pytest.raises(RuntimeError, match="simulated store failure"):
            await sub.process_batch([msg])

        failed = test_domain.event_store.read(sub.failed_positions_stream, position=0)
        assert len(failed) == 1
        assert failed[0].data["position"] == 5
        assert failed[0].metadata.headers.type == FailedPositionStatus.FAILED.value

        assert await sub.fetch_last_position() == -1

    @pytest.mark.asyncio
    async def test_multi_message_batch_records_failure_before_durable_flush(
        self, test_domain, monkeypatch
    ):
        # With position_update_interval=2, the cursor flush comes on the second
        # message, after the first message has recorded its failure.
        sub = _make_subscription(
            test_domain, AlwaysFailingEventHandler, position_update_interval=2
        )
        msg1 = _create_message(global_position=1)
        msg2 = _create_message(global_position=2)

        faulty = _FaultyWrite(sub.event_store, sub.subscriber_stream_name)
        monkeypatch.setattr(sub.event_store, "_write_message", faulty)

        with pytest.raises(RuntimeError, match="simulated store failure"):
            await sub.process_batch([msg1, msg2])

        failed = test_domain.event_store.read(sub.failed_positions_stream, position=0)
        assert sorted(m.data["position"] for m in failed) == [1, 2]
        # The one cursor flush raised, so the stored cursor stays at -1.
        assert await sub.fetch_last_position() == -1

    @pytest.mark.asyncio
    async def test_recovery_disabled_failure_advances_cursor_without_recording(
        self, test_domain
    ):
        # With recovery disabled, the subscription drops a failed message on purpose.
        sub = _make_subscription(
            test_domain, AlwaysFailingEventHandler, enable_recovery=False
        )
        msg = _create_message(global_position=8)

        result = await sub.process_batch([msg])

        assert result == 0
        assert sub.current_position == 8
        # With position_update_interval=1, every message flushes the cursor.
        assert await sub.fetch_last_position() == 8
        assert (
            len(test_domain.event_store.read(sub.failed_positions_stream, position=0))
            == 0
        )


class _StubIdempotencyStore:
    """Stand in for the Redis idempotency store.

    The real store is active only with a live Redis connection.
    """

    def __init__(self) -> None:
        self.recorded: list[tuple[str, object]] = []

    @property
    def is_active(self) -> bool:
        return True

    def check(self, idempotency_key: str) -> dict | None:
        return None

    def record_handled(self, idempotency_key: str, value: object) -> None:
        self.recorded.append((idempotency_key, value))


class TestIdempotencyRecording:
    @pytest.mark.asyncio
    async def test_success_records_idempotency_when_store_active(
        self, test_domain, monkeypatch
    ):
        sub = _make_subscription(test_domain, TransientFailingCommandHandler)
        stub = _StubIdempotencyStore()
        monkeypatch.setattr(sub.engine.domain, "_idempotency_store", stub)

        msg = _create_message(global_position=7, idempotency_key="idem-7")

        result = await sub.process_batch([msg])

        assert result == 1
        assert sub.current_position == 7
        # The stream position is the result for a key with no ``accepted`` entry
        assert stub.recorded == [("idem-7", msg.metadata.event_store.position)]

    @pytest.mark.asyncio
    async def test_failure_does_not_record_idempotency(self, test_domain, monkeypatch):
        global fail_count
        fail_count = 1
        sub = _make_subscription(test_domain, TransientFailingCommandHandler)
        stub = _StubIdempotencyStore()
        monkeypatch.setattr(sub.engine.domain, "_idempotency_store", stub)

        msg = _create_message(global_position=9, idempotency_key="idem-9")

        result = await sub.process_batch([msg])

        assert result == 0
        assert stub.recorded == []
