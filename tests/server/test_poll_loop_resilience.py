"""Subscription poll loops survive errors without crashing the engine.

If an exception escapes the poll task, the engine's event loop exception
handler shuts down the whole engine. Each poll loop therefore catches transient
failures from ``tick()`` and ``get_next_batch_of_messages()``, such as a lost
database connection or a deserialization error.

``BrokerSubscription`` and ``OutboxProcessor`` use ``BaseSubscription.poll()``.
``StreamSubscription`` overrides ``poll()`` for priority lanes.
``EventStoreSubscription`` overrides it for recovery passes. Each override needs
the same resilience as ``BaseSubscription.poll()``, so each has its own tests.
"""

import asyncio
import logging
from unittest.mock import patch
from uuid import uuid4

import pytest

from protean import apply
from protean.core.aggregate import BaseAggregate
from protean.core.event import BaseEvent
from protean.core.event_handler import BaseEventHandler
from protean.fields import Identifier, String
from protean.server import Engine
from protean.server.outbox_processor import OutboxProcessor
from protean.server.subscription import BaseSubscription
from protean.server.subscription.event_store_subscription import (
    EventStoreSubscription,
)
from protean.server.subscription.stream_subscription import StreamSubscription
from protean.utils import Processing
from protean.utils.mixins import handle

logger = logging.getLogger(__name__)


class Registered(BaseEvent):
    id: Identifier()
    email: String()
    name: String()


class User(BaseAggregate):
    email: String()
    name: String()

    @apply
    def on_registered(self, event: Registered) -> None:
        self.email = event.email
        self.name = event.name


class UserEventHandler(BaseEventHandler):
    @handle(Registered)
    def process_registered(self, event):
        pass


fail_once_attempts: list[str] = []


class FailOnceEventHandler(BaseEventHandler):
    """Fails on the first Registered event it sees, then succeeds."""

    @handle(Registered)
    def process_registered(self, event):
        fail_once_attempts.append(event.id)
        if len(fail_once_attempts) == 1:
            raise RuntimeError("first attempt fails")


@pytest.fixture(autouse=True)
def _no_backoff_wait():
    """Return from every sleep at once.

    After an error the poll loops back off for 1s, 2s, 4s and so on before the
    next tick. These tests check that the loop survives the error and what it does
    next. They skip the waits. Tests that assert the backoff durations patch
    ``asyncio.sleep`` again to record them.
    """
    real_sleep = asyncio.sleep

    async def no_wait(delay: float, *args, **kwargs) -> None:
        await real_sleep(0)

    with patch("protean.server.subscription.asyncio.sleep", side_effect=no_wait):
        yield


@pytest.fixture
def domain_setup(test_domain):
    test_domain.config["event_processing"] = Processing.ASYNC.value
    test_domain.register(User, event_sourced=True)
    test_domain.register(Registered, part_of=User)
    test_domain.register(UserEventHandler, part_of=User)
    test_domain.init(traverse=False)
    return test_domain


class TestBaseSubscriptionPollResilience:
    @pytest.mark.asyncio
    async def test_poll_survives_tick_exception(self, domain_setup, caplog):
        engine = Engine(domain=domain_setup, test_mode=True)

        class FailingSubscription(BaseSubscription):
            def __init__(self, engine):
                super().__init__(engine, messages_per_tick=10, tick_interval=0)
                self.subscriber_name = "test-failing-subscription"
                self.tick_count = 0

            async def get_next_batch_of_messages(self):
                return []

            async def process_batch(self, messages):
                return 0

            async def tick(self):
                self.tick_count += 1
                if self.tick_count <= 2:
                    raise RuntimeError("Simulated database connection error")
                self.keep_going = False

        sub = FailingSubscription(engine)

        with caplog.at_level(logging.ERROR):
            await sub.poll()

        assert sub.tick_count == 3
        assert not engine.shutting_down
        assert "Simulated database connection error" in caplog.text
        assert "subscription.error" in caplog.text
        error_records = [
            r for r in caplog.records if "subscription.error" in r.getMessage()
        ]
        assert len(error_records) >= 2
        assert error_records[0].attempt == 1
        assert error_records[1].attempt == 2

    @pytest.mark.asyncio
    async def test_poll_survives_get_next_batch_exception(self, domain_setup, caplog):
        engine = Engine(domain=domain_setup, test_mode=True)

        class FailingFetchSubscription(BaseSubscription):
            def __init__(self, engine):
                super().__init__(engine, messages_per_tick=10, tick_interval=0)
                self.subscriber_name = "test-failing-fetch"
                self.fetch_count = 0

            async def get_next_batch_of_messages(self):
                self.fetch_count += 1
                if self.fetch_count == 1:
                    # The text matches a Pydantic ValidationError from deserialization.
                    raise ValueError(
                        "1 validation error for Outbox\nid\n  "
                        "Input should be a valid string [type=string_type]"
                    )
                self.keep_going = False
                return []

            async def process_batch(self, messages):
                return 0

        sub = FailingFetchSubscription(engine)

        with caplog.at_level(logging.ERROR):
            await sub.poll()

        assert sub.fetch_count == 2
        assert not engine.shutting_down
        assert "validation error" in caplog.text.lower()

    @pytest.mark.asyncio
    async def test_poll_backoff_doubles_caps_and_resets(self, domain_setup):
        engine = Engine(domain=domain_setup, test_mode=True)

        sleep_durations: list[float] = []
        original_sleep = asyncio.sleep

        async def mock_sleep(duration):
            sleep_durations.append(duration)
            await original_sleep(0)

        class IntermittentFailureSubscription(BaseSubscription):
            def __init__(self, engine):
                super().__init__(engine, messages_per_tick=10, tick_interval=0)
                self.subscriber_name = "test-backoff"
                self.tick_count = 0

            async def get_next_batch_of_messages(self):
                return []

            async def process_batch(self, messages):
                return 0

            async def tick(self):
                self.tick_count += 1
                if self.tick_count <= 7 or self.tick_count == 9:
                    raise RuntimeError("persistent error")
                if self.tick_count >= 10:
                    self.keep_going = False

        sub = IntermittentFailureSubscription(engine)

        with patch("protean.server.subscription.asyncio.sleep", side_effect=mock_sleep):
            await sub.poll()

        assert sub.tick_count == 10
        error_sleeps = [d for d in sleep_durations if d >= 1]
        assert error_sleeps == [1, 2, 4, 8, 16, 30, 30, 1]

    @pytest.mark.asyncio
    async def test_poll_handles_cancelled_error(self, domain_setup):
        engine = Engine(domain=domain_setup, test_mode=True)

        class CancelledSubscription(BaseSubscription):
            def __init__(self, engine):
                super().__init__(engine, messages_per_tick=10, tick_interval=0)
                self.subscriber_name = "test-cancelled"

            async def get_next_batch_of_messages(self):
                return []

            async def process_batch(self, messages):
                return 0

            async def tick(self):
                raise asyncio.CancelledError()

        sub = CancelledSubscription(engine)
        await sub.poll()
        assert not engine.shutting_down


def _make_stream_subscription(domain_setup) -> StreamSubscription:
    engine = Engine(domain_setup, test_mode=True)
    sub = StreamSubscription(
        engine=engine,
        stream_category="test_stream",
        handler=UserEventHandler,
    )
    sub.broker = domain_setup.brokers["default"]
    return sub


class TestStreamSubscriptionPollResilience:
    @pytest.mark.asyncio
    async def test_poll_survives_read_errors_with_resetting_backoff(
        self, domain_setup, caplog
    ):
        sub = _make_stream_subscription(domain_setup)
        call_count = 0
        sleep_durations: list[float] = []
        original_sleep = asyncio.sleep

        async def mock_sleep(duration):
            sleep_durations.append(duration)
            await original_sleep(0)

        async def intermittent_get_next_batch():
            nonlocal call_count
            call_count += 1
            if call_count <= 3 or call_count == 5:
                raise ConnectionError("Redis connection lost")
            if call_count >= 6:
                sub.keep_going = False
            return []

        sub.get_next_batch_of_messages = intermittent_get_next_batch

        with (
            caplog.at_level(logging.ERROR),
            patch(
                "protean.server.subscription.stream_subscription.asyncio.sleep",
                side_effect=mock_sleep,
            ),
        ):
            await sub.poll()

        assert call_count == 6
        assert not sub.engine.shutting_down
        assert "Redis connection lost" in caplog.text
        error_sleeps = [d for d in sleep_durations if d >= 1]
        assert error_sleeps == [1, 2, 4, 1]

    @pytest.mark.asyncio
    async def test_poll_survives_process_batch_exception(self, domain_setup, caplog):
        sub = _make_stream_subscription(domain_setup)
        call_count = 0

        async def get_one_message():
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                return [("msg-1", {"data": "test"})]
            sub.keep_going = False
            return []

        async def failing_process_batch(messages, stream=None):
            raise RuntimeError("Handler exploded")

        sub.get_next_batch_of_messages = get_one_message
        sub.process_batch = failing_process_batch

        with caplog.at_level(logging.ERROR):
            await sub.poll()

        assert call_count == 2
        assert not sub.engine.shutting_down
        assert "Handler exploded" in caplog.text

    @pytest.mark.asyncio
    async def test_poll_handles_cancelled_error(self, domain_setup):
        sub = _make_stream_subscription(domain_setup)

        async def cancel_get_next_batch():
            raise asyncio.CancelledError()

        sub.get_next_batch_of_messages = cancel_get_next_batch
        await sub.poll()
        assert not sub.engine.shutting_down

    @pytest.mark.asyncio
    async def test_poll_survives_error_in_lanes_mode(self, domain_setup, caplog):
        sub = _make_stream_subscription(domain_setup)
        sub._lanes_enabled = True
        call_count = 0

        async def failing_read_primary():
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                raise ConnectionError("Redis connection lost in lanes mode")
            sub.keep_going = False
            return []

        sub._read_primary_nonblocking = failing_read_primary

        with caplog.at_level(logging.ERROR):
            await sub.poll()

        assert call_count == 2
        assert not sub.engine.shutting_down
        assert "Redis connection lost in lanes mode" in caplog.text


class TestEventStoreSubscriptionPollResilience:
    @pytest.mark.asyncio
    async def test_poll_survives_tick_errors_with_resetting_backoff(
        self, domain_setup, caplog
    ):
        engine = Engine(domain=domain_setup, test_mode=True)
        sub = EventStoreSubscription(
            engine=engine,
            stream_category="user",
            handler=UserEventHandler,
            tick_interval=0,
        )
        call_count = 0
        sleep_durations: list[float] = []
        original_sleep = asyncio.sleep

        async def mock_sleep(duration):
            sleep_durations.append(duration)
            await original_sleep(0)

        async def intermittent_tick():
            nonlocal call_count
            call_count += 1
            if call_count <= 3 or call_count == 5:
                raise ConnectionError("Event store connection lost")
            if call_count >= 6:
                sub.keep_going = False

        sub.tick = intermittent_tick

        with (
            caplog.at_level(logging.ERROR),
            patch(
                "protean.server.subscription.event_store_subscription.asyncio.sleep",
                side_effect=mock_sleep,
            ),
        ):
            await sub.poll()

        assert call_count == 6
        assert not engine.shutting_down
        assert "Event store connection lost" in caplog.text
        error_sleeps = [d for d in sleep_durations if d >= 1]
        assert error_sleeps == [1, 2, 4, 1]

    @pytest.mark.asyncio
    async def test_recovery_retries_a_failed_position_in_the_same_poll_iteration(
        self, domain_setup
    ):
        domain_setup.register(FailOnceEventHandler, part_of=User)
        domain_setup.init(traverse=False)
        fail_once_attempts.clear()

        user_id = str(uuid4())
        user = User(id=user_id, email="a@example.com", name="A")
        user.raise_(Registered(id=user_id, email="a@example.com", name="A"))
        domain_setup.repository_for(User).add(user)

        engine = Engine(domain=domain_setup, test_mode=True)
        sub = EventStoreSubscription(
            engine=engine,
            stream_category="test::user",
            handler=FailOnceEventHandler,
            tick_interval=0,
        )
        real_tick = sub.tick

        async def one_tick():
            sub.keep_going = False
            return await real_tick()

        sub.tick = one_tick
        sub.last_work_tick_finished = None

        await sub.poll()

        # The tick makes one failed attempt. The recovery pass makes one good retry.
        assert fail_once_attempts == [user_id, user_id]
        assert sub._failed_positions == {}
        assert sub.last_work_tick_finished is not None

    @pytest.mark.asyncio
    async def test_poll_survives_recovery_exception(self, domain_setup, caplog):
        engine = Engine(domain=domain_setup, test_mode=True)
        sub = EventStoreSubscription(
            engine=engine,
            stream_category="user",
            handler=UserEventHandler,
            tick_interval=0,
        )
        call_count = 0

        async def noop_tick():
            nonlocal call_count
            call_count += 1
            if call_count >= 2:
                sub.keep_going = False

        async def failing_recovery():
            if call_count == 1:
                raise RuntimeError("Recovery query failed")

        sub.tick = noop_tick
        sub.maybe_run_recovery = failing_recovery

        with caplog.at_level(logging.ERROR):
            await sub.poll()

        assert call_count == 2
        assert not engine.shutting_down
        assert "Recovery query failed" in caplog.text

    @pytest.mark.asyncio
    async def test_poll_handles_cancelled_error(self, domain_setup):
        engine = Engine(domain=domain_setup, test_mode=True)
        sub = EventStoreSubscription(
            engine=engine,
            stream_category="user",
            handler=UserEventHandler,
            tick_interval=0,
        )

        async def cancel_tick():
            raise asyncio.CancelledError()

        sub.tick = cancel_tick

        await sub.poll()
        assert not engine.shutting_down


class TestPollLoopDraining:
    @pytest.mark.asyncio
    async def test_draining_stops_after_inflight_batch_completes(self, domain_setup):
        engine = Engine(domain=domain_setup, test_mode=True)

        class DrainingSubscription(BaseSubscription):
            def __init__(self, engine):
                super().__init__(engine, messages_per_tick=10, tick_interval=0)
                self.subscriber_name = "test-draining"
                self.batches_fetched = 0
                self.messages_completed = []

            async def get_next_batch_of_messages(self):
                self.batches_fetched += 1
                if self.batches_fetched == 1:
                    return ["msg-1"]
                return []

            async def process_batch(self, messages):
                # POST /drainz arrives during the batch, and the in-flight message
                # still finishes.
                self.engine.draining = True
                self.messages_completed.extend(messages)
                return len(messages)

        sub = DrainingSubscription(engine)
        await sub.poll()

        assert sub.messages_completed == ["msg-1"]
        assert sub.batches_fetched == 1

    @pytest.mark.asyncio
    @pytest.mark.parametrize("pauses_on_drain, expected_ticks", [(True, 0), (False, 3)])
    async def test_drain_pause_follows_pauses_on_drain(
        self, domain_setup, pauses_on_drain, expected_ticks
    ):
        # A subscription with ``pauses_on_drain`` runs no tick while draining. Without
        # it, as on the outbox, the loop runs until ``keep_going`` turns false.
        engine = Engine(domain=domain_setup, test_mode=True)
        engine.draining = True

        class FlushingSubscription(BaseSubscription):
            def __init__(self, engine):
                super().__init__(engine, messages_per_tick=10, tick_interval=0)
                self.subscriber_name = "test-flushing"
                self.ticks = 0

            async def get_next_batch_of_messages(self):
                return []

            async def process_batch(self, messages):
                return 0

            async def tick(self):
                self.ticks += 1
                if self.ticks >= 3:
                    self.keep_going = False

        FlushingSubscription.pauses_on_drain = pauses_on_drain
        sub = FlushingSubscription(engine)
        await sub.poll()
        assert sub.ticks == expected_ticks

    def test_real_outbox_opts_out_of_drain_pause(self):
        assert OutboxProcessor.pauses_on_drain is False
        assert BaseSubscription.pauses_on_drain is True

    @pytest.mark.asyncio
    async def test_lanes_mode_skips_combined_read_once_draining(self, domain_setup):
        sub = _make_stream_subscription(domain_setup)
        sub._lanes_enabled = True
        sub.broker.publish(sub.backfill_stream, {"data": "backfill"})
        real_read_primary = sub._read_primary_nonblocking

        async def empty_primary_then_drain():
            # The primary lane is empty and POST /drainz arrives during this read.
            # No message is in flight, so the turn stops here.
            messages = await real_read_primary()
            sub.engine.draining = True
            return messages

        sub._read_primary_nonblocking = empty_primary_then_drain

        await sub.poll()

        waiting = sub.broker.read(sub.backfill_stream, sub.consumer_group, 10)
        assert [payload["data"] for _, payload in waiting] == ["backfill"]

    @pytest.mark.asyncio
    async def test_event_store_skips_recovery_once_draining(self, domain_setup):
        # A recovery pass dispatches handlers for failed positions, so it takes on
        # new work. A drain during the tick skips it.
        engine = Engine(domain=domain_setup, test_mode=True)
        sub = EventStoreSubscription(
            engine=engine,
            stream_category="user",
            handler=UserEventHandler,
            tick_interval=0,
        )

        async def tick_then_drain():
            # POST /drainz arrives after the normal batch finishes.
            engine.draining = True

        sub.tick = tick_then_drain

        await sub.poll()

        # A recovery pass was due, because none had run yet. The last recovery time
        # is still unset, so the loop skipped the pass.
        assert sub.enable_recovery is True
        assert sub._last_recovery_time == 0.0


class TestAFailedTickIsNotIdle:
    # In each test, the first tick is empty and records idleness. The second tick
    # fails. The test reads the idle mark when the third tick starts.

    @pytest.mark.asyncio
    async def test_base_poll(self, domain_setup):
        engine = Engine(domain=domain_setup, test_mode=True)
        seen: list[float | None] = []

        class Flaky(BaseSubscription):
            subscriber_name = "flaky"

            async def get_next_batch_of_messages(self):
                return []

            async def process_batch(self, messages):
                return 0

            async def tick(self):
                seen.append(self.last_idle_tick_started)
                if len(seen) == 2:
                    raise RuntimeError("read failed")
                if len(seen) == 3:
                    self.keep_going = False
                return False

        await Flaky(engine, tick_interval=0).poll()

        assert seen[1] is not None
        assert seen[2] is None

    @pytest.mark.asyncio
    async def test_stream_subscription_poll(self, domain_setup):
        sub = _make_stream_subscription(domain_setup)
        seen: list[float | None] = []

        async def flaky_read():
            seen.append(sub.last_idle_tick_started)
            if len(seen) == 2:
                raise ConnectionError("Redis connection lost")
            if len(seen) == 3:
                sub.keep_going = False
            return []

        sub.get_next_batch_of_messages = flaky_read
        await sub.poll()

        assert seen[1] is not None
        assert seen[2] is None

    @pytest.mark.asyncio
    async def test_event_store_subscription_poll(self, domain_setup):
        engine = Engine(domain=domain_setup, test_mode=True)
        sub = EventStoreSubscription(
            engine=engine,
            stream_category="user",
            handler=UserEventHandler,
            tick_interval=0,
        )
        seen: list[float | None] = []

        async def flaky_tick():
            seen.append(sub.last_idle_tick_started)
            if len(seen) == 2:
                raise ConnectionError("Event store connection lost")
            if len(seen) == 3:
                sub.keep_going = False
            return False

        sub.tick = flaky_tick
        await sub.poll()

        assert seen[1] is not None
        assert seen[2] is None


class _RecordingStreamSubscription(StreamSubscription):
    """Serves canned reads and records each step of a poll turn in ``steps``.

    ``reads`` holds the results of the reads in order. A read with nothing
    left stops the loop and returns empty.
    """

    def __init__(self, *args, reads, fail_on=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.reads = list(reads)
        self.fail_on = fail_on
        self.steps: list[tuple] = []

    def _next_read(self, empty):
        if not self.reads:
            self.keep_going = False
            return empty
        return self.reads.pop(0)

    async def _read_primary_nonblocking(self):
        self.steps.append(("read_primary",))
        return self._next_read([])

    async def _read_lanes_blocking(self):
        self.steps.append(("read_lanes",))
        return self._next_read(([], []))

    async def get_next_batch_of_messages(self):
        self.steps.append(("read",))
        return self._next_read([])

    async def process_batch(self, messages, stream=None):
        self.steps.append(("process", stream, [id_ for id_, _ in messages]))
        if (stream, messages[0][0]) == self.fail_on:
            raise RuntimeError("batch failed")
        return len(messages)

    async def _maybe_trim(self, stream):
        self.steps.append(("trim", stream))

    def _record_tick(self, started, had_work):
        self.steps.append(("tick", had_work))
        super()._record_tick(started, had_work)


def _make_recording_subscription(domain_setup, *, lanes, reads, fail_on=None):
    sub = _RecordingStreamSubscription(
        engine=Engine(domain_setup, test_mode=True),
        stream_category="test_stream",
        handler=UserEventHandler,
        reads=reads,
        fail_on=fail_on,
    )
    sub.broker = domain_setup.brokers["default"]
    sub._lanes_enabled = lanes
    return sub


class TestStreamSubscriptionPollOrder:
    @pytest.mark.asyncio
    async def test_lanes_turn_processes_primary_before_backfill(self, domain_setup):
        sub = _make_recording_subscription(
            domain_setup,
            lanes=True,
            reads=[
                # The primary lane has work, so the turn processes it at once.
                [("p-1", {})],
                # The primary lane is empty, so the turn makes one blocking read on
                # both streams.
                [],
                ([("p-2", {})], [("b-1", {})]),
            ],
        )
        stream, backfill = sub.stream_category, sub.backfill_stream

        await sub.poll()

        assert sub.steps == [
            ("read_primary",),
            ("process", stream, ["p-1"]),
            ("trim", stream),
            ("tick", True),
            ("read_primary",),
            ("read_lanes",),
            ("process", stream, ["p-2"]),
            ("trim", stream),
            ("process", backfill, ["b-1"]),
            ("trim", backfill),
            ("tick", True),
            ("read_primary",),
            ("read_lanes",),
            ("tick", False),
        ]

    @pytest.mark.asyncio
    async def test_lanes_turn_with_only_backfill_work(self, domain_setup):
        sub = _make_recording_subscription(
            domain_setup, lanes=True, reads=[[], ([], [("b-1", {})])]
        )
        backfill = sub.backfill_stream

        await sub.poll()

        assert sub.steps[:5] == [
            ("read_primary",),
            ("read_lanes",),
            ("process", backfill, ["b-1"]),
            ("trim", backfill),
            ("tick", True),
        ]

    @pytest.mark.asyncio
    async def test_standard_turn_trims_after_each_batch(self, domain_setup):
        sub = _make_recording_subscription(
            domain_setup, lanes=False, reads=[[("m-1", {})], [], [("m-2", {})]]
        )
        stream = sub.stream_category

        await sub.poll()

        assert sub.steps == [
            ("read",),
            ("process", stream, ["m-1"]),
            ("trim", stream),
            ("tick", True),
            ("read",),
            ("tick", False),
            ("read",),
            ("process", stream, ["m-2"]),
            ("trim", stream),
            ("tick", True),
            ("read",),
            ("tick", False),
        ]

    @pytest.mark.asyncio
    async def test_error_inside_a_lanes_turn_backs_off_and_resets(
        self, domain_setup, caplog
    ):
        failing_turn = [[], ([("p-1", {})], [("b-1", {})])]
        sub = _make_recording_subscription(
            domain_setup,
            lanes=True,
            reads=[*failing_turn, *failing_turn, [("p-2", {})], *failing_turn],
            fail_on=("test_stream:backfill", "b-1"),
        )
        sub.backfill_stream = "test_stream:backfill"
        sleep_durations: list[float] = []
        real_sleep = asyncio.sleep

        async def record_sleep(duration):
            sleep_durations.append(duration)
            await real_sleep(0)

        with (
            caplog.at_level(logging.ERROR),
            patch(
                "protean.server.subscription.stream_subscription.asyncio.sleep",
                side_effect=record_sleep,
            ),
        ):
            await sub.poll()

        assert "batch failed" in caplog.text
        assert [d for d in sleep_durations if d >= 1] == [1, 2, 1]
        # The failing batch stops the turn before its trim and tick record.
        assert sub.steps[:5] == [
            ("read_primary",),
            ("read_lanes",),
            ("process", "test_stream", ["p-1"]),
            ("trim", "test_stream"),
            ("process", "test_stream:backfill", ["b-1"]),
        ]
        assert sub.steps[5] == ("read_primary",)

    @staticmethod
    def _record_sleeps(sub):
        """Patch the poll loop's ``asyncio.sleep`` to add each wait to ``sub.steps``."""
        real_sleep = asyncio.sleep

        async def record_sleep(duration):
            sub.steps.append(("sleep", duration))
            await real_sleep(0)

        return patch(
            "protean.server.subscription.stream_subscription.asyncio.sleep",
            side_effect=record_sleep,
        )

    @pytest.mark.asyncio
    async def test_turns_yield_after_the_tick_record(self, domain_setup):
        lanes = _make_recording_subscription(
            domain_setup, lanes=True, reads=[[], ([("p-1", {})], [])]
        )
        standard = _make_recording_subscription(domain_setup, lanes=False, reads=[[]])

        for sub in (lanes, standard):
            with self._record_sleeps(sub):
                await sub.poll()

        assert lanes.steps[:6] == [
            ("read_primary",),
            ("read_lanes",),
            ("process", lanes.stream_category, ["p-1"]),
            ("trim", lanes.stream_category),
            ("tick", True),
            ("sleep", 0),
        ]
        assert standard.steps[:3] == [("read",), ("tick", False), ("sleep", 0)]

    @pytest.mark.asyncio
    async def test_a_failed_backfill_keeps_the_primary_batch_counted(
        self, domain_setup
    ):
        # The loop yields every 10 batches. The primary batch before the failed
        # backfill batch counts toward the 10. The yield therefore comes after nine
        # more primary batches.
        sub = _make_recording_subscription(
            domain_setup,
            lanes=True,
            reads=[
                [],
                ([("p-0", {})], [("b-1", {})]),
                *([(f"p-{n}", {})] for n in range(1, 10)),
            ],
        )
        sub.fail_on = (sub.backfill_stream, "b-1")

        with self._record_sleeps(sub):
            await sub.poll()

        ninth = sub.steps.index(("process", sub.stream_category, ["p-9"]))
        assert sub.steps[ninth : ninth + 4] == [
            ("process", sub.stream_category, ["p-9"]),
            ("trim", sub.stream_category),
            ("tick", True),
            ("sleep", 0),
        ]
        # The failed turn backs off for 1s and does not yield.
        assert ("sleep", 1) in sub.steps[:ninth]
        assert ("sleep", 0) not in sub.steps[:ninth]
