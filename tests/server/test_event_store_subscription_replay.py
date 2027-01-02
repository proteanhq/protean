import asyncio
import contextvars
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from protean import Aggregate, Command, CommandHandler, Event, EventHandler, apply
from protean.server import Engine
from protean.server.engine import CommandDispatcher
from protean.server.subscription.event_store_subscription import (
    EventStoreSubscription,
    FailedPositionStatus,
    ReplayOutcome,
    reconstruct_unresolved,
    write_recovery_status_record,
)
from protean.utils.dlq import collect_failed_streams
from protean.utils.eventing import EventStoreMeta, Message, MessageType, Metadata
from protean.utils.idempotency import IdempotencyStore
from protean.utils.mixins import handle
from tests.shared import DictRedis, FrozenClock

MAX_RETRIES = 2


class Registered(Event, part_of="User"):
    id: str | None = None
    email: str | None = None
    name: str | None = None


class User(Aggregate, event_sourced=True):
    email: str | None = None
    name: str | None = None

    @apply
    def on_registered(self, event: Registered) -> None:
        self.id = event.id
        self.email = event.email
        self.name = event.name


class ToggleHandler(EventHandler, part_of=User):
    """Fails each Registered event while ``should_fail`` is set, and counts every call."""

    should_fail = True
    calls = 0

    @handle(Registered)
    def handle_registered(self, event):
        type(self).calls += 1
        if type(self).should_fail:
            raise RuntimeError("boom")


class Order(Aggregate):
    total: str | None = None


class PlaceOrder(Command, part_of=Order):
    total: str | None = None


class ToggleCommandHandler(CommandHandler, part_of=Order):
    """Fails each PlaceOrder command while ``should_fail`` is set, and counts every call."""

    should_fail = True
    calls = 0

    @handle(PlaceOrder)
    def place(self, command):
        type(self).calls += 1
        if type(self).should_fail:
            raise RuntimeError("boom")


class AuditHandler(EventHandler, stream_category="$all"):
    """Receives every message, commands included, and counts every call."""

    should_fail = False
    calls = 0

    @handle("$any")
    def audit(self, message):
        type(self).calls += 1
        if type(self).should_fail:
            raise RuntimeError("boom")


@pytest.fixture(autouse=True)
def _reset_toggle():
    ToggleHandler.should_fail = True
    ToggleHandler.calls = 0


@pytest.fixture(autouse=True)
def register(test_domain):
    test_domain.register(User)
    test_domain.register(Registered)
    test_domain.register(ToggleHandler)
    test_domain.init(traverse=False)


def _make_message(global_position: int = 1, stream_position: int = 0) -> Message:
    """Build a Registered event message pinned to a known stream location."""
    user_id = str(uuid4())
    stream_name = f"test-{user_id}"
    user = User(id=user_id, email="test@example.com", name="Test")
    user.raise_(Registered(id=user_id, email="test@example.com", name="Test"))

    message = Message.from_domain_object(user._events[-1])
    metadata_dict = message.metadata.to_dict()
    metadata_dict["event_store"] = EventStoreMeta(
        position=stream_position, global_position=global_position
    )
    metadata_dict["domain"]["asynchronous"] = True
    if metadata_dict.get("headers"):
        metadata_dict["headers"]["stream"] = stream_name
    else:
        metadata_dict["headers"] = {"stream": stream_name}
    message.metadata = Metadata.from_dict(metadata_dict)
    return message


def _write_event_to_store(test_domain, msg: Message) -> None:
    test_domain.event_store._adapter.write_message(
        msg.metadata.headers.stream,
        msg.metadata.headers.type,
        msg.data,
        metadata=msg.metadata.to_dict(),
    )


def _subscription(test_domain) -> EventStoreSubscription:
    engine = Engine(domain=test_domain, test_mode=False)
    return EventStoreSubscription(
        engine,
        User.meta_.stream_category,
        ToggleHandler,
        messages_per_tick=10,
        position_update_interval=1,
        max_retries=MAX_RETRIES,
        enable_recovery=True,
        recovery_interval_seconds=0,
        retry_delay_seconds=0,
    )


def _drive_to_exhaustion(sub: EventStoreSubscription, msg: Message) -> None:
    """Process the message once, then run recovery past ``max_retries``."""

    async def drive() -> None:
        await sub.process_batch([msg])
        for _ in range(MAX_RETRIES + 1):
            await sub.run_recovery_pass()

    asyncio.run(drive())


def _exhausted_record(sub: EventStoreSubscription, position: int) -> Message:
    for message in sub.event_store.read_all(sub.failed_positions_stream):
        if message.data.get("position") != position:
            continue
        headers = message.metadata.headers if message.metadata else None
        if headers and headers.type == FailedPositionStatus.EXHAUSTED.value:
            return message
    raise AssertionError(f"No Exhausted record found for position {position}")


def _latest_status(sub: EventStoreSubscription, position: int) -> str | None:
    status: str | None = None
    for message in sub.event_store.read_all(sub.failed_positions_stream):
        if message.data.get("position") != position:
            continue
        headers = message.metadata.headers if message.metadata else None
        if headers and headers.type:
            status = headers.type
    return status


def _rebuild(sub: EventStoreSubscription) -> dict[int, dict]:
    """Rebuild the unresolved set the way a restart and ``recover`` do."""
    unresolved, _watermark, _read = reconstruct_unresolved(
        sub.event_store, sub.recovery_checkpoint_stream, sub.failed_positions_stream
    )
    return unresolved


class TestReplayExhausted:
    def test_replay_reinvokes_handler_once_and_resolves(self, test_domain):
        sub = _subscription(test_domain)
        msg = _make_message(global_position=1, stream_position=0)
        _write_event_to_store(test_domain, msg)
        _drive_to_exhaustion(sub, msg)
        assert _latest_status(sub, 1) == FailedPositionStatus.EXHAUSTED.value

        record = _exhausted_record(sub, 1)
        # The cursor is past the failed position. replay_exhausted leaves it there.
        sub.current_position = 5
        # The operator has fixed the fault, so the handler succeeds.
        ToggleHandler.should_fail = False
        ToggleHandler.calls = 0

        outcome = asyncio.run(
            sub.replay_exhausted(
                msg,
                1,
                message_type=msg.metadata.headers.type,
                message_id=msg.metadata.headers.id,
                stream_name=record.data.get("stream_name"),
                stream_position=record.data.get("stream_position"),
                retry_count=record.data.get("retry_count", 0),
            )
        )

        assert outcome is ReplayOutcome.RESOLVED
        assert ToggleHandler.calls == 1
        assert _latest_status(sub, 1) == FailedPositionStatus.RESOLVED.value
        assert 1 not in _rebuild(sub)
        assert sub.current_position == 5

    def test_replay_that_fails_again_reopens_and_survives_rebuild(self, test_domain):
        sub = _subscription(test_domain)
        msg = _make_message(global_position=1, stream_position=0)
        _write_event_to_store(test_domain, msg)
        _drive_to_exhaustion(sub, msg)

        # reconstruct_unresolved drops a position whose last record is Exhausted.
        assert 1 not in _rebuild(sub)

        record = _exhausted_record(sub, 1)
        # The fault is not fixed, so replay fails again.
        ToggleHandler.calls = 0
        outcome = asyncio.run(
            sub.replay_exhausted(
                msg,
                1,
                message_type=msg.metadata.headers.type,
                message_id=msg.metadata.headers.id,
                stream_name=record.data.get("stream_name"),
                stream_position=record.data.get("stream_position"),
                retry_count=record.data.get("retry_count", 0),
            )
        )

        assert outcome is ReplayOutcome.REOPENED
        assert ToggleHandler.calls == 1
        assert _latest_status(sub, 1) == FailedPositionStatus.FAILED.value

        unresolved = _rebuild(sub)
        assert 1 in unresolved
        assert unresolved[1]["retry_count"] == 0


class TestPurgeExhausted:
    @staticmethod
    def _purge(sub: EventStoreSubscription, position: int, record: Message) -> None:
        """Append a Purged marker the way ``protean eventstore dlq purge`` does."""
        write_recovery_status_record(
            sub.event_store,
            sub.failed_positions_stream,
            sub.stream_category,
            sub.engine.domain.clock.now().isoformat(),
            position,
            FailedPositionStatus.PURGED,
            retry_count=record.data.get("retry_count", 0),
            message_type=record.data.get("message_type", "unknown"),
            message_id=record.data.get("message_id", "unknown"),
            stream_name=record.data.get("stream_name"),
            stream_position=record.data.get("stream_position"),
        )

    def test_purge_appends_terminal_marker_and_survives_rebuild(self, test_domain):
        sub = _subscription(test_domain)
        msg = _make_message(global_position=1, stream_position=0)
        _write_event_to_store(test_domain, msg)
        _drive_to_exhaustion(sub, msg)
        record = _exhausted_record(sub, 1)

        records_before = len(
            list(sub.event_store.read_all(sub.failed_positions_stream))
        )
        ToggleHandler.calls = 0

        self._purge(sub, 1, record)

        assert _latest_status(sub, 1) == FailedPositionStatus.PURGED.value
        assert ToggleHandler.calls == 0
        assert 1 not in _rebuild(sub)
        records_after = list(sub.event_store.read_all(sub.failed_positions_stream))
        assert len(records_after) == records_before + 1
        statuses = [
            m.metadata.headers.type for m in records_after if m.metadata.headers
        ]
        assert FailedPositionStatus.EXHAUSTED.value in statuses
        # The Purged record mirrors the fields of the Exhausted record it clears.
        purged = next(
            m
            for m in records_after
            if m.metadata.headers
            and m.metadata.headers.type == FailedPositionStatus.PURGED.value
        )
        assert purged.data["stream_name"] == record.data.get("stream_name")
        assert purged.data["stream_position"] == record.data.get("stream_position")
        assert purged.data["message_type"] == record.data.get("message_type")

    def test_purged_record_is_terminal_in_the_rebuild(self, test_domain):
        # After exhaustion, reconstruct_unresolved drops the position at the
        # Exhausted record, before it reads a Purged record. Here a lone Failed
        # record keeps the position tracked. Only a terminal Purged record can
        # then drop it.
        sub = _subscription(test_domain)

        async def write_failed() -> None:
            await sub._record_failed_position(
                1,
                "Test.Registered.v1",
                "evt-1",
                stream_name="test-1",
                stream_position=0,
            )

        asyncio.run(write_failed())
        write_recovery_status_record(
            sub.event_store,
            sub.failed_positions_stream,
            sub.stream_category,
            sub.engine.domain.clock.now().isoformat(),
            1,
            FailedPositionStatus.PURGED,
            retry_count=0,
            message_type="Test.Registered.v1",
            message_id="evt-1",
            stream_name="test-1",
            stream_position=0,
        )

        assert 1 not in _rebuild(sub)


class TestReplayCommandDispatcher:
    def test_replay_resolves_a_command_dispatcher_position(self, test_domain):
        # A command stream's handler is a CommandDispatcher instance. Replay
        # passes this instance to Engine.handle_message, which usually receives a
        # handler class. A bare issubclass call on the instance raises. The engine
        # would catch that error and report a successful command replay as a
        # failure. The engine checks isinstance(handler_cls, type) first to
        # prevent that.
        test_domain.register(Order)
        test_domain.register(PlaceOrder)
        test_domain.register(ToggleCommandHandler)
        test_domain.init(traverse=False)
        ToggleCommandHandler.should_fail = True
        ToggleCommandHandler.calls = 0

        info, failed_stream = next(
            p for p in collect_failed_streams(test_domain) if p[0].is_command_handler
        )
        category = info.stream_category
        dispatcher = CommandDispatcher(
            category,
            {PlaceOrder.__type__: ToggleCommandHandler},
            ToggleCommandHandler,
        )
        engine = Engine(domain=test_domain, test_mode=False)
        sub = EventStoreSubscription(
            engine,
            category,
            dispatcher,
            messages_per_tick=10,
            position_update_interval=1,
            max_retries=MAX_RETRIES,
            enable_recovery=True,
            recovery_interval_seconds=0,
            retry_delay_seconds=0,
        )
        assert sub.failed_positions_stream == failed_stream

        cmd_stream = f"{category}-{uuid4()}"
        command = PlaceOrder(total="10")
        message = Message.from_domain_object(command)
        metadata_dict = message.metadata.to_dict()
        metadata_dict["event_store"] = EventStoreMeta(position=0, global_position=1)
        metadata_dict["domain"]["asynchronous"] = True
        metadata_dict["headers"]["stream"] = cmd_stream
        message.metadata = Metadata.from_dict(metadata_dict)
        test_domain.event_store._adapter.write_message(
            cmd_stream,
            message.metadata.headers.type,
            message.data,
            metadata=message.metadata.to_dict(),
        )

        try:
            asyncio.run(_run_to_exhaustion(sub, message))
            assert _latest_status(sub, 1) == FailedPositionStatus.EXHAUSTED.value

            # The operator fixes the fault.
            ToggleCommandHandler.should_fail = False
            ToggleCommandHandler.calls = 0
            record = _exhausted_record(sub, 1)
            outcome = asyncio.run(
                sub.replay_exhausted(
                    message,
                    1,
                    message_type=message.metadata.headers.type,
                    message_id=message.metadata.headers.id,
                    stream_name=cmd_stream,
                    stream_position=0,
                    retry_count=record.data.get("retry_count", 0),
                )
            )
        finally:
            engine.loop.close()

        assert outcome is ReplayOutcome.RESOLVED
        assert ToggleCommandHandler.calls == 1
        assert _latest_status(sub, 1) == FailedPositionStatus.RESOLVED.value


async def _run_to_exhaustion(sub: EventStoreSubscription, message: Message) -> None:
    await sub.process_batch([message])
    for _ in range(MAX_RETRIES + 1):
        await sub.run_recovery_pass()


NOW = datetime(2026, 1, 1, tzinfo=UTC)


def _command_subscription(test_domain) -> EventStoreSubscription:
    """Register the command elements and build a subscription on their stream."""
    test_domain.register(Order)
    test_domain.register(PlaceOrder)
    test_domain.register(ToggleCommandHandler)
    test_domain.init(traverse=False)

    info, _failed_stream = next(
        p for p in collect_failed_streams(test_domain) if p[0].is_command_handler
    )
    category = info.stream_category
    dispatcher = CommandDispatcher(
        category,
        {PlaceOrder.__type__: ToggleCommandHandler},
        ToggleCommandHandler,
    )
    return EventStoreSubscription(
        Engine(domain=test_domain, test_mode=False),
        category,
        dispatcher,
        messages_per_tick=10,
        position_update_interval=1,
        max_retries=MAX_RETRIES,
        enable_recovery=True,
        recovery_interval_seconds=0,
        retry_delay_seconds=0,
    )


def _audit_subscription(test_domain) -> EventStoreSubscription:
    return EventStoreSubscription(
        Engine(domain=test_domain, test_mode=False),
        "$all",
        AuditHandler,
        recovery_interval_seconds=0,
        retry_delay_seconds=0,
    )


def _exhausted_command(
    test_domain,
    sub: EventStoreSubscription,
    deadline: datetime | None = None,
    idempotency_key: str | None = None,
) -> Message:
    """Store a ``PlaceOrder`` with the given headers and mark position 1 Exhausted.

    The test writes the Exhausted record directly. The engine skips an
    already-expired command and reports success, so the command never reaches
    exhaustion.
    """
    cmd_stream = f"{sub.stream_category}-{uuid4()}"
    message = Message.from_domain_object(PlaceOrder(total="10"))
    metadata_dict = message.metadata.to_dict()
    metadata_dict["event_store"] = EventStoreMeta(position=0, global_position=1)
    metadata_dict["domain"]["asynchronous"] = True
    metadata_dict["headers"]["stream"] = cmd_stream
    metadata_dict["headers"]["deadline"] = deadline
    metadata_dict["headers"]["idempotency_key"] = idempotency_key
    message.metadata = Metadata.from_dict(metadata_dict)
    test_domain.event_store._adapter.write_message(
        cmd_stream,
        message.metadata.headers.type,
        message.data,
        metadata=message.metadata.to_dict(),
    )
    test_domain.event_store._adapter.write_message(
        sub.failed_positions_stream,
        FailedPositionStatus.EXHAUSTED.value,
        {
            "position": 1,
            "message_type": message.metadata.headers.type,
            "message_id": message.metadata.headers.id,
            "retry_count": 3,
            "stream_name": cmd_stream,
            "stream_position": 0,
        },
        metadata={
            "headers": {
                "type": FailedPositionStatus.EXHAUSTED.value,
                "stream": sub.failed_positions_stream,
            },
            "domain": {
                "kind": MessageType.READ_POSITION.value,
                "origin_stream": sub.stream_category,
            },
        },
    )
    assert _latest_status(sub, 1) == FailedPositionStatus.EXHAUSTED.value
    return message


def _replay(sub: EventStoreSubscription, message: Message) -> ReplayOutcome:
    try:
        return asyncio.run(
            sub.replay_exhausted(
                message,
                1,
                message_type=message.metadata.headers.type,
                message_id=message.metadata.headers.id,
                stream_name=message.metadata.headers.stream,
                stream_position=0,
                retry_count=3,
            )
        )
    finally:
        sub.engine.loop.close()


def _failed_record_count(sub: EventStoreSubscription) -> int:
    return len(list(sub.event_store.read_all(sub.failed_positions_stream)))


class TestReplayExpiredCommand:
    @pytest.fixture(autouse=True)
    def _reset_command_toggle(self):
        ToggleCommandHandler.should_fail = False
        ToggleCommandHandler.calls = 0

    def test_replay_of_expired_command_does_not_record_resolved(self, test_domain):
        sub = _command_subscription(test_domain)
        message = _exhausted_command(
            test_domain, sub, deadline=datetime(2020, 1, 1, tzinfo=UTC)
        )
        assert message.metadata.headers.is_expired() is True

        outcome = _replay(sub, message)

        assert outcome is ReplayOutcome.EXPIRED
        assert ToggleCommandHandler.calls == 0
        assert _latest_status(sub, 1) == FailedPositionStatus.EXHAUSTED.value

    def test_replay_of_expired_command_writes_no_record(self, test_domain):
        """Replay of an expired command writes neither ``Resolved`` nor ``Failed``.

        The recovery pass would pick up a ``Failed`` record and dispatch the
        position the same way.
        """
        test_domain.clock = FrozenClock(NOW)
        sub = _command_subscription(test_domain)
        message = _exhausted_command(
            test_domain, sub, deadline=NOW - timedelta(seconds=1)
        )
        records_before = _failed_record_count(sub)

        outcome = _replay(sub, message)

        assert outcome is ReplayOutcome.EXPIRED
        assert _failed_record_count(sub) == records_before
        assert 1 not in _rebuild(sub)

    @pytest.mark.parametrize(
        "deadline",
        [NOW + timedelta(minutes=5), NOW],
        ids=["deadline_ahead", "deadline_is_now"],
    )
    def test_replay_dispatches_a_command_whose_deadline_has_not_passed(
        self, test_domain, deadline
    ):
        test_domain.clock = FrozenClock(NOW)
        sub = _command_subscription(test_domain)
        message = _exhausted_command(test_domain, sub, deadline=deadline)

        outcome = _replay(sub, message)

        assert outcome is ReplayOutcome.RESOLVED
        assert ToggleCommandHandler.calls == 1
        assert _latest_status(sub, 1) == FailedPositionStatus.RESOLVED.value

    def test_replay_reads_the_engine_domains_clock(self, test_domain):
        """Replay checks the deadline against the engine domain's clock.

        The replay runs with no domain context active. An ambient check would read
        the real clock. The real clock is long before the deadline. The engine's
        domain clock is past the deadline, so the engine would skip the command.
        """
        engine_now = datetime(2100, 1, 1, tzinfo=UTC)
        test_domain.clock = FrozenClock(engine_now)
        sub = _command_subscription(test_domain)
        message = _exhausted_command(
            test_domain, sub, deadline=engine_now - timedelta(days=1)
        )

        outcome = contextvars.Context().run(_replay, sub, message)

        assert outcome is ReplayOutcome.EXPIRED
        assert ToggleCommandHandler.calls == 0
        assert _latest_status(sub, 1) == FailedPositionStatus.EXHAUSTED.value


class ExpiringClock:
    """Return ``first`` from the first ``now()`` call and ``later`` from the rest."""

    def __init__(self, first: datetime, later: datetime) -> None:
        self._next, self._later = first, later

    def now(self) -> datetime:
        instant, self._next = self._next, self._later
        return instant


KEY = "order-key"
# Differs from the command's stream position, which record_handled falls back to.
ACCEPTED_RESULT = 41


class TestReplayIdempotencyKey:
    @pytest.fixture(autouse=True)
    def _reset_command_toggle(self):
        ToggleCommandHandler.should_fail = False
        ToggleCommandHandler.calls = 0

    @pytest.fixture
    def store(self, test_domain):
        store = IdempotencyStore()
        store._redis = DictRedis()
        test_domain._idempotency_store = store
        return store

    def test_resolved_replay_records_success_and_keeps_the_accepted_result(
        self, test_domain, store
    ):
        sub = _command_subscription(test_domain)
        message = _exhausted_command(test_domain, sub, idempotency_key=KEY)
        store.record_accepted(KEY, ACCEPTED_RESULT)

        outcome = _replay(sub, message)

        assert outcome is ReplayOutcome.RESOLVED
        assert ToggleCommandHandler.calls == 1
        assert store.check(KEY) == {"status": "success", "result": ACCEPTED_RESULT}

    def test_reopened_replay_leaves_the_key_accepted(self, test_domain, store):
        sub = _command_subscription(test_domain)
        message = _exhausted_command(test_domain, sub, idempotency_key=KEY)
        store.record_accepted(KEY, ACCEPTED_RESULT)
        ToggleCommandHandler.should_fail = True

        outcome = _replay(sub, message)

        assert outcome is ReplayOutcome.REOPENED
        assert ToggleCommandHandler.calls == 1
        assert store.check(KEY) == {"status": "accepted", "result": ACCEPTED_RESULT}

    def test_expired_replay_leaves_the_key_accepted(self, test_domain, store):
        test_domain.clock = FrozenClock(NOW)
        sub = _command_subscription(test_domain)
        message = _exhausted_command(
            test_domain,
            sub,
            deadline=NOW - timedelta(seconds=1),
            idempotency_key=KEY,
        )
        store.record_accepted(KEY, ACCEPTED_RESULT)

        outcome = _replay(sub, message)

        assert outcome is ReplayOutcome.EXPIRED
        assert ToggleCommandHandler.calls == 0
        assert store.check(KEY) == {"status": "accepted", "result": ACCEPTED_RESULT}

    def test_deadline_passing_between_the_expiry_checks_records_success(
        self, test_domain, store
    ):
        sub = _command_subscription(test_domain)
        message = _exhausted_command(
            test_domain, sub, deadline=NOW, idempotency_key=KEY
        )
        store.record_accepted(KEY, ACCEPTED_RESULT)
        test_domain.clock = ExpiringClock(
            first=NOW - timedelta(seconds=1), later=NOW + timedelta(seconds=1)
        )

        outcome = _replay(sub, message)

        assert outcome is ReplayOutcome.RESOLVED
        assert ToggleCommandHandler.calls == 0
        assert store.check(KEY) == {"status": "success", "result": ACCEPTED_RESULT}

    def test_replay_of_a_command_without_a_key_writes_no_entry(
        self, test_domain, store
    ):
        sub = _command_subscription(test_domain)
        message = _exhausted_command(test_domain, sub)

        outcome = _replay(sub, message)

        assert outcome is ReplayOutcome.RESOLVED
        assert ToggleCommandHandler.calls == 1
        assert store._redis.data == {}

    @pytest.mark.parametrize("key", [None, KEY], ids=["no_key", "key_in_headers"])
    def test_replay_of_an_event_writes_no_entry(self, test_domain, store, key):
        sub = _subscription(test_domain)
        message = _make_message()
        metadata_dict = message.metadata.to_dict()
        metadata_dict["headers"]["idempotency_key"] = key
        message.metadata = Metadata.from_dict(metadata_dict)
        ToggleHandler.should_fail = False

        outcome = _replay(sub, message)

        assert outcome is ReplayOutcome.RESOLVED
        assert ToggleHandler.calls == 1
        assert store._redis.data == {}

    def test_replay_runs_the_handler_when_the_key_is_already_success(
        self, test_domain, store
    ):
        sub = _command_subscription(test_domain)
        message = _exhausted_command(test_domain, sub, idempotency_key=KEY)
        store.record_success(KEY, ACCEPTED_RESULT)

        outcome = _replay(sub, message)

        assert outcome is ReplayOutcome.RESOLVED
        assert ToggleCommandHandler.calls == 1
        assert store.check(KEY) == {"status": "success", "result": ACCEPTED_RESULT}

    def test_subscription_skips_the_command_after_a_resolved_replay(
        self, test_domain, store
    ):
        sub = _command_subscription(test_domain)
        message = _exhausted_command(test_domain, sub, idempotency_key=KEY)
        store.record_accepted(KEY, ACCEPTED_RESULT)
        assert _replay(sub, message) is ReplayOutcome.RESOLVED

        restarted = _command_subscription(test_domain)
        try:
            processed = asyncio.run(restarted.process_batch([message]))
        finally:
            restarted.engine.loop.close()

        assert processed == 1
        assert ToggleCommandHandler.calls == 1
        assert restarted.current_position == 1

    def test_replay_of_a_command_through_an_event_handler_leaves_the_key_accepted(
        self, test_domain, store
    ):
        test_domain.register(AuditHandler)
        AuditHandler.calls = 0
        command_sub = _command_subscription(test_domain)
        message = _exhausted_command(test_domain, command_sub, idempotency_key=KEY)
        store.record_accepted(KEY, ACCEPTED_RESULT)
        audit_sub = _audit_subscription(test_domain)

        outcome = _replay(audit_sub, message)

        assert outcome is ReplayOutcome.RESOLVED
        assert AuditHandler.calls == 1
        assert store.check(KEY) == {"status": "accepted", "result": ACCEPTED_RESULT}

        # The command's own subscription still runs the command.
        try:
            asyncio.run(command_sub.process_batch([message]))
        finally:
            command_sub.engine.loop.close()
        assert ToggleCommandHandler.calls == 1

    def test_event_handler_receives_the_command_after_a_command_handler_replay(
        self, test_domain, store
    ):
        test_domain.register(AuditHandler)
        AuditHandler.calls = 0
        command_sub = _command_subscription(test_domain)
        message = _exhausted_command(test_domain, command_sub, idempotency_key=KEY)
        store.record_accepted(KEY, ACCEPTED_RESULT)
        assert _replay(command_sub, message) is ReplayOutcome.RESOLVED
        assert store.check(KEY)["status"] == "success"
        audit_sub = _audit_subscription(test_domain)

        try:
            asyncio.run(audit_sub.process_batch([message]))
        finally:
            audit_sub.engine.loop.close()

        assert AuditHandler.calls == 1
        assert audit_sub.current_position == 1

    @pytest.mark.parametrize("first_run_fails", [False, True])
    def test_event_handler_run_of_a_command_leaves_the_key_accepted(
        self, test_domain, store, first_run_fails
    ):
        test_domain.register(AuditHandler)
        AuditHandler.calls = 0
        AuditHandler.should_fail = first_run_fails
        command_sub = _command_subscription(test_domain)
        message = _exhausted_command(test_domain, command_sub, idempotency_key=KEY)
        store.record_accepted(KEY, ACCEPTED_RESULT)
        audit_sub = _audit_subscription(test_domain)

        async def run_audit():
            await audit_sub.process_batch([message])
            AuditHandler.should_fail = False
            return await audit_sub.run_recovery_pass()

        try:
            recovered = asyncio.run(run_audit())
        finally:
            audit_sub.engine.loop.close()

        assert recovered == int(first_run_fails)
        assert AuditHandler.calls == 1 + int(first_run_fails)
        assert store.check(KEY) == {"status": "accepted", "result": ACCEPTED_RESULT}

        # The command's own subscription still runs the command.
        try:
            asyncio.run(command_sub.process_batch([message]))
        finally:
            command_sub.engine.loop.close()
        assert ToggleCommandHandler.calls == 1

    def test_key_is_success_when_the_resolved_write_fails(
        self, test_domain, store, monkeypatch
    ):
        sub = _command_subscription(test_domain)
        message = _exhausted_command(test_domain, sub, idempotency_key=KEY)
        store.record_accepted(KEY, ACCEPTED_RESULT)

        async def fail_to_write(*_args, **_kwargs):
            raise ConnectionError("event store unavailable")

        monkeypatch.setattr(sub, "_write_recovery_status", fail_to_write)

        with pytest.raises(ConnectionError, match="event store unavailable"):
            _replay(sub, message)

        assert ToggleCommandHandler.calls == 1
        assert store.check(KEY) == {"status": "success", "result": ACCEPTED_RESULT}
        assert _latest_status(sub, 1) == FailedPositionStatus.EXHAUSTED.value
