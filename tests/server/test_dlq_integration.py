import logging
import time
from datetime import UTC, datetime, timedelta

import pytest

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Event,
    EventHandler,
    Subscriber,
    handle,
)
from protean.adapters.broker.inline import MAX_BACKOFF_DELAY
from protean.fields import String
from protean.server.engine import Engine
from protean.server.subscription.broker_subscription import BrokerSubscription
from protean.server.subscription.stream_subscription import StreamSubscription
from protean.utils.dlq import collect_dlq_streams, discover_subscriptions
from tests.shared import FrozenClock


def _dead_lettered_ids(broker, stream, group):
    """Return the original IDs of the ``{stream}:dlq`` entries ``group`` failed."""
    return [
        entry.original_id
        for entry in broker.dlq_list([f"{stream}:dlq"])
        if entry.consumer_group == group
    ]


class DLQTestAggregate(Aggregate):
    name: String(required=True)


class DLQTestEvent(Event, part_of=DLQTestAggregate):
    name: String(required=True)


class DLQTestCommand(Command):
    name: String(required=True)


fail_counter = 0
success_counter = 0


class FailThenSucceedHandler(EventHandler):
    """A handler that recovers after transient failures."""

    @handle(DLQTestEvent)
    def handle_event(self, event):
        global fail_counter
        fail_counter += 1
        if fail_counter <= 2:
            raise RuntimeError(f"Transient failure #{fail_counter}")


class AlwaysFailHandler(EventHandler, part_of=DLQTestAggregate):
    @handle(DLQTestEvent)
    def handle_event(self, event):
        raise RuntimeError("Permanent failure")


class SuccessHandler(EventHandler):
    @handle(DLQTestEvent)
    def handle_event(self, event):
        global success_counter
        success_counter += 1


class FailingSubscriberOnIntegrationStream(Subscriber, stream="integration_stream"):
    def __call__(self, data: dict):
        raise RuntimeError("Subscriber failure")


class FailingSubscriberOnBrokerDLQTest(Subscriber, stream="broker_dlq_test"):
    def __call__(self, data: dict):
        raise RuntimeError("Subscriber failure")


class FailingSubscriberOnEngineDLQStream(Subscriber, stream="engine_dlq_stream"):
    def __call__(self, data: dict):
        raise RuntimeError("Subscriber failure")


class FailingSubscriberOnResilienceTest(Subscriber, stream="resilience_test"):
    def __call__(self, data: dict):
        raise RuntimeError("Subscriber failure")


class SucceedingSubscriber(Subscriber, stream="success_stream"):
    def __call__(self, data: dict):
        global success_counter
        success_counter += 1


@pytest.fixture(autouse=True)
def reset_counters():
    global fail_counter, success_counter
    fail_counter = 0
    success_counter = 0


class TestBrokerSubscriptionDLQIntegration:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(FailingSubscriberOnIntegrationStream)
        test_domain.init(traverse=False)

    @pytest.mark.asyncio
    async def test_handler_failure_produces_dlq_message(self, test_domain):
        engine = Engine(test_domain, test_mode=True)
        broker = test_domain.brokers["default"]

        sub = BrokerSubscription(
            engine=engine,
            broker=broker,
            stream_name="integration_stream",
            handler=FailingSubscriberOnIntegrationStream,
            max_retries=1,
            retry_delay_seconds=0,
        )

        identifier = "int-msg-1"
        payload = {"data": "test_payload"}

        # With max_retries=1, the first failure exhausts the retries.
        is_successful = await engine.handle_broker_message(
            FailingSubscriberOnIntegrationStream,
            payload,
            message_id=identifier,
            stream="integration_stream",
        )
        assert is_successful is False

        await sub._handle_failed_message(identifier, payload)

        dlq_messages = broker._adapter._messages.get("integration_stream:dlq", [])
        assert len(dlq_messages) == 1

        _, dlq_payload = dlq_messages[0]
        assert "_dlq_metadata" in dlq_payload
        assert dlq_payload["_dlq_metadata"]["original_stream"] == "integration_stream"
        assert dlq_payload["_dlq_metadata"]["original_id"] == identifier

        # The subscription marked its (stream, group) owned on the broker, so
        # the broker does not apply its own retry ceiling.
        assert f"integration_stream:{sub.subscriber_name}" in (
            broker._adapter._subscription_owned_groups
        )

    @pytest.mark.asyncio
    async def test_successful_processing_no_dlq(self, test_domain):
        test_domain.register(SucceedingSubscriber)
        test_domain.init(traverse=False)

        engine = Engine(test_domain, test_mode=True)
        broker = test_domain.brokers["default"]

        is_successful = await engine.handle_broker_message(
            SucceedingSubscriber,
            {"data": "good"},
            message_id="ok-msg",
            stream="success_stream",
        )
        assert is_successful is True
        assert success_counter == 1

        dlq_messages = broker._adapter._messages.get("success_stream:dlq", [])
        assert len(dlq_messages) == 0

    @pytest.mark.asyncio
    async def test_persistent_dlq_outage_holds_and_lands_in_published_dlq(
        self, test_domain, monkeypatch
    ):
        engine = Engine(test_domain, test_mode=True)
        broker = test_domain.brokers["default"]
        # While ``{stream}:dlq`` is down, the subscription holds the message by
        # NACKing it. The subscription retries and dead-letters for this stream,
        # so the broker applies no retry ceiling of its own. A ceiling of 1 would
        # dead-letter the message on round 2. A zero retry delay keeps the
        # rounds fast.
        monkeypatch.setattr(broker._adapter, "_max_retries", 1)
        monkeypatch.setattr(broker._adapter, "_retry_delay", 0)

        sub = BrokerSubscription(
            engine=engine,
            broker=broker,
            stream_name="integration_stream",
            handler=FailingSubscriberOnIntegrationStream,
            max_retries=1,
            retry_delay_seconds=0,
        )

        # A persistent DLQ outage: every publish to the DLQ stream raises.
        real_publish = broker.publish

        def faulty_publish(stream, message):
            if stream == sub.dlq_stream:
                raise RuntimeError("DLQ down")
            return real_publish(stream, message)

        monkeypatch.setattr(broker, "publish", faulty_publish)

        identifier = "int-persistent-1"
        payload = {"data": "x"}
        group = sub.subscriber_name

        def reseed_in_flight():
            # ``get_next`` makes these writes when the poll loop re-reads a held
            # message. A publish to the source stream would call
            # the subscriber synchronously, so the test sets the state directly.
            broker._adapter._message_ownership[identifier][group] = True
            broker._adapter._clear_operation_state(group, identifier)
            broker._adapter._store_in_flight_message(
                "integration_stream", group, identifier, payload
            )

        for _ in range(broker._adapter._max_retries + 5):
            reseed_in_flight()
            await sub._handle_failed_message(identifier, payload)

        assert len(broker._adapter._messages.get(sub.dlq_stream, [])) == 0
        assert _dead_lettered_ids(broker, "integration_stream", group) == []
        group_key = f"integration_stream:{group}"
        held_ids = [entry[0] for entry in broker._adapter._failed_messages[group_key]]
        assert identifier in held_ids
        assert identifier in sub.retry_counts

        monkeypatch.setattr(broker, "publish", real_publish)
        reseed_in_flight()
        await sub._handle_failed_message(identifier, payload)

        # The subscription writes the only DLQ entry. On success it acknowledges
        # the message and clears its retry count.
        assert len(broker._adapter._messages.get(sub.dlq_stream, [])) == 1
        assert _dead_lettered_ids(broker, "integration_stream", group) == [identifier]
        [entry] = broker.dlq_list([sub.dlq_stream])
        assert entry.failure_reason == "unknown"
        assert identifier not in sub.retry_counts

    def test_broker_direct_group_still_ceilings_to_native_dlq(self, test_domain):
        # No subscription marks this consumer group as owned, so the broker
        # applies its own nack ceiling.
        broker = test_domain.brokers["default"]
        broker._adapter._max_retries = 1
        broker._adapter._retry_delay = 0

        stream = "broker_direct_stream"
        consumer_group = "broker_direct_group"
        message = {"data": "y"}

        identifier = broker.publish(stream, message)

        # With a ceiling of 1, the first nack holds and the second dead-letters.
        assert broker.get_next(stream, consumer_group) is not None
        assert broker.nack(stream, identifier, consumer_group) is True
        assert broker.get_next(stream, consumer_group) is not None
        assert broker.nack(stream, identifier, consumer_group) is True

        assert _dead_lettered_ids(broker, stream, consumer_group) == [identifier]
        [entry] = broker.dlq_list([f"{stream}:dlq"])
        assert entry.failure_reason == "max_retries_exceeded"

    def test_owned_group_holds_and_redelivers_through_the_real_poll_loop(
        self, test_domain
    ):
        # The outage tests seed the in-flight state by hand. This test runs the
        # real ``get_next`` and ``nack`` path, requeue included.
        broker = test_domain.brokers["default"]
        broker._adapter._max_retries = 1
        broker._adapter._retry_delay = 0

        stream = "owned_real_loop_stream"
        group = "owned_real_loop_group"
        broker._mark_subscription_owned(stream, group)

        identifier = broker.publish(stream, {"data": "z"})
        group_key = f"{stream}:{group}"

        for _ in range(broker._adapter._max_retries + 5):
            delivered = broker.get_next(stream, group)
            assert delivered is not None
            assert delivered[0] == identifier
            assert broker.nack(stream, identifier, group) is True

        assert _dead_lettered_ids(broker, stream, group) == []
        assert identifier in [e[0] for e in broker._adapter._failed_messages[group_key]]

        delivered = broker.get_next(stream, group)
        assert delivered is not None and delivered[0] == identifier
        assert broker.ack(stream, identifier, group) is True
        assert broker._adapter._get_retry_count(stream, group, identifier) == 0
        assert identifier not in [
            e[0] for e in broker._adapter._failed_messages[group_key]
        ]

    @pytest.mark.parametrize(
        ("retry_delay", "multiplier", "retry_count", "max_delay"),
        [
            (1.0, 2.0, 5000, MAX_BACKOFF_DELAY),
            (1.0, 1e20, 32, MAX_BACKOFF_DELAY),
            # ADR 0042 tells a test that drives a downed DLQ to set retry_delay
            # to zero, so a zero delay must stay zero.
            (0.0, 2.0, 5000, 0.0),
        ],
        ids=["high_retry_count", "large_configured_multiplier", "zero_retry_delay"],
    )
    def test_owned_nack_backoff_does_not_overflow(
        self, test_domain, retry_delay, multiplier, retry_count, max_delay
    ):
        """A ``nack`` holds the message with a bounded delay at any retry count.

        ``backoff_multiplier ** retry_count`` raises OverflowError once the
        result leaves float range, from an unbounded owned-stream retry count or
        from a large configured multiplier. Without a guard, ``nack`` returns
        False after the message has left in-flight, and the message is never
        redelivered.
        """
        broker = test_domain.brokers["default"]
        broker._adapter._max_retries = 1
        broker._adapter._retry_delay = retry_delay
        broker._adapter._backoff_multiplier = multiplier

        stream = "owned_backoff_stream"
        group = "owned_backoff_group"
        broker._mark_subscription_owned(stream, group)

        identifier = broker.publish(stream, {"data": "z"})
        assert broker.get_next(stream, group) is not None

        broker._adapter._set_retry_count(stream, group, identifier, retry_count)

        assert broker.nack(stream, identifier, group) is True
        after = time.time()

        group_key = f"{stream}:{group}"
        held = [
            e for e in broker._adapter._failed_messages[group_key] if e[0] == identifier
        ]
        assert len(held) == 1
        next_retry_time = held[0][3]
        # next_retry_time is the nack time plus the delay. The delay is at most
        # max_delay.
        assert next_retry_time <= after + max_delay

    @pytest.mark.parametrize(
        "stream",
        ["owned_stale_stream", "ecommerce::order", "owned_stale_stream:dlq"],
        ids=["plain", "namespaced", "dlq_stream"],
    )
    def test_owned_stale_message_is_redelivered_not_dead_lettered(
        self, test_domain, stream
    ):
        """A timed-out in-flight message on an owned group is held for redelivery.

        ``_cleanup_stale_messages`` runs on every ``get_next``. Some stream names
        hold the group separator themselves, such as ``domain::aggregate`` and
        ``{stream}:dlq``. The broker must hold their messages under the real
        group key. Under any other key, the broker never redelivers the message.
        """
        broker = test_domain.brokers["default"]
        broker._adapter._retry_delay = 0

        group = "owned_stale_group"
        broker._mark_subscription_owned(stream, group)

        identifier = broker.publish(stream, {"data": "z"})
        assert broker.get_next(stream, group) is not None

        # A negative timeout makes the just-read message count as stale.
        broker._adapter._cleanup_stale_messages(group, -1)

        assert _dead_lettered_ids(broker, stream, group) == []

        delivered = broker.get_next(stream, group)
        assert delivered is not None and delivered[0] == identifier

    def test_clear_keeps_subscription_ownership(self, test_domain):
        """Ownership survives ``clear()``, because a subscription sets it once at init.

        Clearing ownership with the message data would reinstate the broker's
        retry ceiling for a subscription that is still running.
        """
        broker = test_domain.brokers["default"]
        stream = "owned_reset_stream"
        group = "owned_reset_group"
        broker._mark_subscription_owned(stream, group)

        broker.clear()

        assert f"{stream}:{group}" in broker._adapter._subscription_owned_groups


class TestStreamSubscriptionDLQReconciliation:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(DLQTestAggregate)
        test_domain.register(DLQTestEvent)
        test_domain.register(AlwaysFailHandler)
        test_domain.init(traverse=False)

    @pytest.mark.asyncio
    async def test_persistent_dlq_outage_holds_never_native_dlq(
        self, test_domain, monkeypatch
    ):
        # This repeats the BrokerSubscription outage test on StreamSubscription,
        # the default subscription type.
        engine = Engine(test_domain, test_mode=True)
        sub = StreamSubscription(
            engine=engine,
            stream_category="stream_reconcile",
            handler=AlwaysFailHandler,
            max_retries=1,
            retry_delay_seconds=0,
        )
        await sub.initialize()

        broker = test_domain.brokers["default"]
        # initialize() marked the (stream, group) owned on the broker.
        assert f"stream_reconcile:{sub.consumer_group}" in (
            broker._adapter._subscription_owned_groups
        )
        monkeypatch.setattr(broker._adapter, "_max_retries", 1)
        monkeypatch.setattr(broker._adapter, "_retry_delay", 0)

        real_publish = broker.publish

        def faulty_publish(stream, message):
            if stream == sub.dlq_stream:
                raise RuntimeError("DLQ down")
            return real_publish(stream, message)

        monkeypatch.setattr(broker, "publish", faulty_publish)

        identifier = "stream-persistent-1"
        payload = {"data": "x"}
        group = sub.consumer_group

        def reseed_in_flight():
            broker._adapter._message_ownership[identifier][group] = True
            broker._adapter._clear_operation_state(group, identifier)
            broker._adapter._store_in_flight_message(
                "stream_reconcile", group, identifier, payload
            )

        for _ in range(broker._adapter._max_retries + 5):
            reseed_in_flight()
            await sub.handle_failed_message(identifier, payload)

        assert len(broker._adapter._messages.get(sub.dlq_stream, [])) == 0
        assert _dead_lettered_ids(broker, "stream_reconcile", group) == []
        group_key = f"stream_reconcile:{group}"
        assert identifier in [e[0] for e in broker._adapter._failed_messages[group_key]]
        assert f"stream_reconcile:{identifier}" in sub.retry_counts

        # The subscription writes the only DLQ entry. On success it acknowledges
        # the message and clears its retry count.
        monkeypatch.setattr(broker, "publish", real_publish)
        reseed_in_flight()
        await sub.handle_failed_message(identifier, payload)

        assert len(broker._adapter._messages.get(sub.dlq_stream, [])) == 1
        assert _dead_lettered_ids(broker, "stream_reconcile", group) == [identifier]
        assert f"stream_reconcile:{identifier}" not in sub.retry_counts


class TestEventStoreSubscriptionIntegration:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(DLQTestAggregate)
        test_domain.register(DLQTestEvent)
        test_domain.register(AlwaysFailHandler)
        test_domain.init(traverse=False)

    @pytest.mark.asyncio
    async def test_multiple_failures_tracked_independently(self, test_domain):
        engine = Engine(test_domain, test_mode=True)

        from protean.server.subscription.event_store_subscription import (
            EventStoreSubscription,
        )

        sub = EventStoreSubscription(
            engine=engine,
            stream_category="dlq_test_aggregate",
            handler=AlwaysFailHandler,
            max_retries=3,
            retry_delay_seconds=0,
        )

        await sub._record_failed_position(
            position=10,
            message_type="DLQTestEvent",
            message_id="evt-1",
            stream_name="dlq_test_aggregate-a",
            stream_position=5,
        )
        await sub._record_failed_position(
            position=20,
            message_type="DLQTestEvent",
            message_id="evt-2",
            stream_name="dlq_test_aggregate-b",
            stream_position=8,
        )

        assert len(sub._failed_positions) == 2
        assert 10 in sub._failed_positions
        assert 20 in sub._failed_positions
        assert sub._failed_positions[10]["stream_name"] == "dlq_test_aggregate-a"
        assert sub._failed_positions[20]["stream_name"] == "dlq_test_aggregate-b"
        assert sub._failed_positions[10]["stream_position"] == 5
        assert sub._failed_positions[10]["retry_count"] == 0


class Widget(Aggregate):
    name: str


class WidgetCreated(Event, part_of=Widget):
    name: str


class WidgetHandler(EventHandler, part_of=Widget):
    pass


class Gadget(Aggregate):
    name: str


class CreateGadget(Command, part_of=Gadget):
    name: str


class GadgetCommandHandler(CommandHandler, part_of=Gadget):
    pass


class WebhookSub(Subscriber, stream="webhooks"):
    def __call__(self, data: dict):
        pass


class Thing(Aggregate):
    name: str


class ThingCreated(Event, part_of=Thing):
    name: str


class ThingHandler(EventHandler, part_of=Thing):
    pass


class ExternalSub(Subscriber, stream="external_events"):
    def __call__(self, data: dict):
        pass


class Item(Aggregate):
    name: str


class ItemAdded(Event, part_of=Item):
    name: str


class ItemHandler(EventHandler, part_of=Item):
    pass


@pytest.mark.no_test_domain
class TestDLQDiscoveryIntegration:
    def test_discovers_event_handlers(self):
        domain = Domain(__file__, "DiscoverEvents")
        try:
            domain.register(Widget)
            domain.register(WidgetCreated)
            domain.register(WidgetHandler)

            domain.init(traverse=False)

            infos = discover_subscriptions(domain)
            handler_names = [i.handler_name for i in infos]
            assert any("WidgetHandler" in n for n in handler_names)
        finally:
            domain.close()

    def test_discovers_command_handlers(self):
        domain = Domain(__file__, "DiscoverCommands")
        try:
            domain.register(Gadget)
            domain.register(CreateGadget)
            domain.register(GadgetCommandHandler)

            domain.init(traverse=False)

            infos = discover_subscriptions(domain)
            handler_names = [i.handler_name for i in infos]
            assert any("GadgetCommandHandler" in n for n in handler_names)
        finally:
            domain.close()

    def test_discovers_subscribers(self):
        domain = Domain(__file__, "DiscoverSubs")
        try:
            domain.register(WebhookSub)
            domain.init(traverse=False)

            infos = discover_subscriptions(domain)
            handler_names = [i.handler_name for i in infos]
            assert any("WebhookSub" in n for n in handler_names)
        finally:
            domain.close()

    def test_collect_dlq_streams_all_types(self):
        domain = Domain(__file__, "CollectAll")
        try:
            domain.register(Thing)
            domain.register(ThingCreated)
            domain.register(ThingHandler)
            domain.register(ExternalSub)
            domain.init(traverse=False)

            streams = collect_dlq_streams(domain)
            assert len(streams) >= 2
            assert all(s.endswith(":dlq") for s in streams)
            assert "external_events:dlq" in streams
        finally:
            domain.close()

    def test_priority_lanes_adds_backfill_dlq(self):
        domain = Domain(__file__, "LanesInteg")
        domain.config["server"] = {
            "priority_lanes": {
                "enabled": True,
                "backfill_suffix": "backfill",
            }
        }
        try:
            domain.register(Item)
            domain.register(ItemAdded)
            domain.register(ItemHandler)

            domain.init(traverse=False)

            streams = collect_dlq_streams(domain)
            backfill_streams = [s for s in streams if ":backfill:dlq" in s]
            assert len(backfill_streams) >= 1
        finally:
            domain.close()


class TestInlineBrokerDLQOperations:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(FailingSubscriberOnBrokerDLQTest)
        test_domain.init(traverse=False)

    def _populate_broker_dlq(self, broker, stream, consumer_group, count=3):
        for i in range(count):
            identifier = f"msg-{i}"
            message = {"data": f"payload-{i}", "index": i}
            broker._adapter._store_dlq_message(
                stream, consumer_group, identifier, message, "test_failure", 3
            )

    def test_dlq_get_returns_entry(self, test_domain):
        broker = test_domain.brokers["default"]
        self._populate_broker_dlq(broker, "broker_dlq_test", "test_group", count=1)

        entries = broker.dlq_list(["broker_dlq_test:dlq"], limit=10)
        assert len(entries) == 1
        dlq_id = entries[0].dlq_id

        entry = broker.dlq_get("broker_dlq_test:dlq", dlq_id)
        assert entry is not None
        assert entry.dlq_id == dlq_id
        assert entry.payload["data"] == "payload-0"

    def test_dlq_get_not_found(self, test_domain):
        broker = test_domain.brokers["default"]
        entry = broker.dlq_get("broker_dlq_test:dlq", "nonexistent")
        assert entry is None

    def test_dlq_replay_single_message(self, test_domain):
        broker = test_domain.brokers["default"]
        self._populate_broker_dlq(broker, "broker_dlq_test", "test_group", count=2)

        entries = broker.dlq_list(["broker_dlq_test:dlq"], limit=10)
        dlq_id = entries[0].dlq_id

        result = broker.dlq_replay("broker_dlq_test:dlq", dlq_id, "broker_dlq_test")
        assert result is True

        remaining = broker.dlq_list(["broker_dlq_test:dlq"], limit=10)
        assert len(remaining) == 1

        assert len(broker._adapter._messages["broker_dlq_test"]) >= 1

    def test_dlq_replay_all(self, test_domain):
        broker = test_domain.brokers["default"]
        self._populate_broker_dlq(broker, "broker_dlq_test", "test_group", count=3)

        count = broker.dlq_replay_all("broker_dlq_test:dlq", "broker_dlq_test")
        assert count == 3

        remaining = broker.dlq_list(["broker_dlq_test:dlq"], limit=10)
        assert len(remaining) == 0

    def test_dlq_purge(self, test_domain):
        broker = test_domain.brokers["default"]
        self._populate_broker_dlq(broker, "broker_dlq_test", "test_group", count=5)

        count = broker.dlq_purge("broker_dlq_test:dlq")
        assert count == 5

        remaining = broker.dlq_list(["broker_dlq_test:dlq"], limit=10)
        assert len(remaining) == 0

        assert broker.dlq_purge("nonexistent:dlq") == 0

    def test_dlq_list_reads_every_stream_up_to_the_limit(self, test_domain):
        broker = test_domain.brokers["default"]
        self._populate_broker_dlq(broker, "stream_a", "group_a", count=2)
        self._populate_broker_dlq(broker, "stream_b", "group_b", count=3)

        entries = broker.dlq_list(["stream_a:dlq", "stream_b:dlq"], limit=100)
        assert len(entries) == 5
        assert {(e.stream, e.dlq_stream) for e in entries} == {
            ("stream_a", "stream_a:dlq"),
            ("stream_b", "stream_b:dlq"),
        }

        assert len(broker.dlq_list(["stream_a:dlq", "stream_b:dlq"], limit=3)) == 3


FAILED_AT = datetime(2026, 11, 19, 12, 0, tzinfo=UTC)


class TestInlineDepthAndTrimOverEngineEntries:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(FailingSubscriberOnEngineDLQStream)
        test_domain.register(DLQTestAggregate)
        test_domain.register(DLQTestEvent)
        test_domain.register(AlwaysFailHandler)
        test_domain.init(traverse=False)
        test_domain.clock = FrozenClock(FAILED_AT)

    @pytest.mark.asyncio
    async def test_a_broker_subscription_entry_is_counted_and_trimmed(
        self, test_domain
    ):
        engine = Engine(test_domain, test_mode=True)
        broker = test_domain.brokers["default"]
        sub = BrokerSubscription(
            engine=engine,
            broker=broker,
            stream_name="engine_dlq_stream",
            handler=FailingSubscriberOnEngineDLQStream,
            max_retries=1,
            retry_delay_seconds=0,
        )
        await sub.initialize()
        # The adapter's publish only appends. The service's publish would also
        # call the subscriber in this process, which raises.
        broker._adapter.publish("engine_dlq_stream", {"data": "x"})

        for _ in range(3):
            messages = await sub.get_next_batch_of_messages()
            if messages:
                await sub.process_batch(messages)

        dlq_stream = "engine_dlq_stream:dlq"
        [entry] = broker.dlq_list([dlq_stream])
        assert entry.failed_at == FAILED_AT.isoformat()
        assert broker.dlq_depth(dlq_stream) == 1

        assert broker.dlq_trim(dlq_stream, FAILED_AT - timedelta(seconds=1)) == 0
        assert broker.dlq_depth(dlq_stream) == 1

        assert broker.dlq_trim(dlq_stream, FAILED_AT + timedelta(seconds=1)) == 1
        assert broker.dlq_depth(dlq_stream) == 0

    @pytest.mark.asyncio
    async def test_an_old_event_that_fails_now_is_kept_by_the_retention_trim(
        self, test_domain
    ):
        # The subscription stamps each DLQ entry with the time of the failure.
        # The retention trim measures age from that stamp.
        engine = Engine(test_domain, test_mode=True)
        sub = StreamSubscription(
            engine=engine,
            stream_category="engine_dlq_events",
            handler=AlwaysFailHandler,
            max_retries=1,
            retry_delay_seconds=0,
        )
        await sub.initialize()
        broker = test_domain.brokers["default"]
        raised_at = FAILED_AT - timedelta(days=10)
        payload = {
            "data": {"name": "old"},
            "metadata": {"headers": {"time": raised_at.isoformat()}},
        }

        await sub.handle_failed_message("old-event-1", payload)

        assert broker.dlq_depth(sub.dlq_stream) == 1
        [entry] = broker.dlq_list([sub.dlq_stream])
        assert entry.failed_at == FAILED_AT.isoformat()

        assert broker.dlq_trim(sub.dlq_stream, FAILED_AT - timedelta(days=7)) == 0
        assert broker.dlq_depth(sub.dlq_stream) == 1


class ErrorTrackingSubscriber(Subscriber, stream="error_track"):
    error_received = None

    def __call__(self, data: dict):
        raise ValueError("tracked error")

    @classmethod
    def handle_error(cls, exc, message):
        cls.error_received = exc


class BrokenErrorHandler(Subscriber, stream="broken_error"):
    def __call__(self, data: dict):
        raise RuntimeError("primary failure")

    @classmethod
    def handle_error(cls, exc, message):
        raise RuntimeError("error handler also broken")


class TestEngineErrorResilience:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(DLQTestAggregate)
        test_domain.register(DLQTestEvent)
        test_domain.register(AlwaysFailHandler)
        test_domain.register(FailingSubscriberOnResilienceTest)
        test_domain.init(traverse=False)

    @pytest.mark.asyncio
    async def test_engine_continues_after_handler_failure(self, test_domain):
        from protean.utils.eventing import Message

        engine = Engine(test_domain, test_mode=True)

        event = DLQTestEvent(name="test")
        msg = Message.from_domain_object(event)

        result = await engine.handle_message(AlwaysFailHandler, msg)
        assert result is False
        assert engine.shutting_down is False

    @pytest.mark.asyncio
    async def test_handle_error_callback_invoked(self, test_domain, caplog):
        ErrorTrackingSubscriber.error_received = None
        test_domain.register(ErrorTrackingSubscriber)
        test_domain.init(traverse=False)

        engine = Engine(test_domain, test_mode=True)

        await engine.handle_broker_message(
            ErrorTrackingSubscriber,
            {"data": "trigger"},
            message_id="err-1",
            stream="error_track",
        )

        assert ErrorTrackingSubscriber.error_received is not None
        assert isinstance(ErrorTrackingSubscriber.error_received, ValueError)

    @pytest.mark.asyncio
    async def test_handle_error_exception_caught(self, test_domain, caplog):
        test_domain.register(BrokenErrorHandler)
        test_domain.init(traverse=False)

        engine = Engine(test_domain, test_mode=True)

        with caplog.at_level(logging.ERROR):
            result = await engine.handle_broker_message(
                BrokenErrorHandler,
                {"data": "x"},
                message_id="brk-1",
                stream="broken_error",
            )

        assert result is False
        assert engine.shutting_down is False
        assert "broker.error_handler_failed" in caplog.text
