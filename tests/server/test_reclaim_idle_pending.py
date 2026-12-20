"""A starting subscription claims the messages a stopped worker left unhandled.

A worker cut off mid-batch leaves its unacknowledged entries pending under its
own consumer name in the Redis consumer group. Every start uses a new consumer
name, so no later read returns those entries. On startup a subscription claims
the group's entries that have sat unacknowledged for ``reclaim_idle_seconds``,
handles them, and keeps each entry's earlier deliveries toward ``max_retries``.

Each test stands in for the stopped worker by reading entries and leaving them
unacknowledged. Most tests read under a consumer name of their own. Tests that
need the stale-consumer cleanup to match the stopped worker read under the
stopped subscription's consumer name.

The trim tests check that a trim after the first batch keeps every entry still
pending in the group.
"""

import asyncio
import logging
import time
from uuid import uuid4

import pytest
import redis

from protean import Aggregate, Event, EventHandler, Subscriber
from protean.domain import Domain
from protean.fields import Boolean, Identifier, String
from protean.server import Engine
from protean.server.subscription.broker_subscription import BrokerSubscription
from protean.server.subscription.profiles import CircuitBreakerState
from protean.server.subscription.stream_subscription import StreamSubscription
from protean.utils.eventing import Message
from protean.utils.mixins import handle
from tests.server.subscription.test_stream_retention import _record_trims
from tests.server.test_trace_correlation import _attach_recording_redis
from tests.shared import REDIS_URI

pytestmark = [pytest.mark.redis, pytest.mark.no_test_domain]

STOPPED_CONSUMER = "stopped-worker"
# Short enough for a test to wait out, long enough to tell a fresh entry apart.
RECLAIM_IDLE_SECONDS = 0.05

handled: list[str] = []
# Labels the handler fails on while they are in this set.
failing_labels: set[str] = set()

_built_domains: list[Domain] = []


def _new_domain(*args, **kwargs) -> Domain:
    """Return a new domain that ``_close_built_domains`` closes after the test."""
    domain = Domain(*args, **kwargs)
    _built_domains.append(domain)
    return domain


@pytest.fixture(autouse=True)
def _close_built_domains():
    """Close each domain a test left open, so the next test can register its classes."""
    yield
    while _built_domains:
        domain = _built_domains.pop()
        if not domain._closed:
            domain.close()


class Shipment(Aggregate):
    label = String()


class ShipmentBooked(Event, part_of=Shipment):
    shipment_id = Identifier(identifier=True)
    label = String()
    fail = Boolean(default=False)


class ShipmentTracker(EventHandler, part_of=Shipment):
    @handle(ShipmentBooked)
    def track(self, event: ShipmentBooked) -> None:
        if event.fail or event.label in failing_labels:
            raise RuntimeError("intentional failure")
        handled.append(event.label)


class LabelPrinter(Subscriber, stream="labels"):
    def __call__(self, data: dict) -> None:
        if data["label"] in failing_labels:
            raise RuntimeError("intentional failure")
        handled.append(data["label"])


@pytest.fixture(autouse=True)
def _reset_handled():
    yield
    handled.clear()
    failing_labels.clear()


def _domain(**server: object) -> Domain:
    domain = _new_domain(name="ReclaimTest")
    domain.config["brokers"]["default"] = {
        "provider": "redis",
        "URI": f"{REDIS_URI}/10",
    }
    domain.config["command_processing"] = "sync"
    domain.config["event_processing"] = "sync"
    domain.config["server"]["reclaim_idle_seconds"] = RECLAIM_IDLE_SECONDS
    domain.config["server"].update(server)
    domain.register(Shipment)
    domain.register(ShipmentBooked)
    domain.register(ShipmentTracker)
    domain.register(LabelPrinter)
    domain.init(traverse=False)
    return domain


@pytest.fixture
def domain():
    domain = _domain()
    with domain.domain_context():
        domain.brokers["default"].clear()
        yield domain
        domain.brokers["default"].clear()


@pytest.fixture
def lanes_domain():
    domain = _domain(priority_lanes={"enabled": True, "backfill_suffix": "backfill"})
    with domain.domain_context():
        domain.brokers["default"].clear()
        yield domain
        domain.brokers["default"].clear()


def _stream_subscription(domain: Domain, **kwargs: object) -> StreamSubscription:
    return StreamSubscription(
        engine=Engine(domain, test_mode=True),
        stream_category=Shipment.meta_.stream_category,
        handler=ShipmentTracker,
        retry_delay_seconds=0,
        **kwargs,
    )


def _publish(domain: Domain, stream: str, label: str, fail: bool = False) -> None:
    event = ShipmentBooked(shipment_id=str(uuid4()), label=label, fail=fail)
    domain.brokers["default"].publish(
        stream, Message.from_domain_object(event).to_dict()
    )


def _make_pending_idle(domain: Domain, stream: str, group: str) -> None:
    """Make every pending entry look idle for longer than the reclaim limit.

    The entries keep their consumers and their delivery counts.
    """
    client = domain.brokers["default"].get_connection()
    for entry in client.xpending_range(stream, group, "-", "+", 1000):
        client.xclaim(
            stream,
            group,
            entry["consumer"],
            min_idle_time=0,
            message_ids=[entry["message_id"]],
            idle=int(RECLAIM_IDLE_SECONDS * 2000),
            justid=True,
        )


def _leave_pending(domain: Domain, stream: str, group: str, count: int) -> None:
    """Read *count* entries as the stopped worker and never acknowledge them."""
    client = domain.brokers["default"].get_connection()
    client.xreadgroup(group, STOPPED_CONSUMER, {stream: ">"}, count=count)
    _make_pending_idle(domain, stream, group)


def _pending_by_consumer(domain: Domain, stream: str, group: str) -> dict[str, int]:
    return _pending_on(domain.brokers["default"].get_connection(), stream, group)


def _pending_on(client: redis.Redis, stream: str, group: str) -> dict[str, int]:
    summary = client.xpending(stream, group)
    return {
        (c["name"].decode() if isinstance(c["name"], bytes) else c["name"]): int(
            c["pending"]
        )
        for c in summary["consumers"]
    }


async def _start(subscription: StreamSubscription | BrokerSubscription) -> None:
    await subscription.initialize()


async def _read_and_process(subscription: StreamSubscription) -> int:
    messages = await subscription.get_next_batch_of_messages()
    return await subscription.process_batch(messages)


class TestStreamSubscription:
    async def test_handles_what_a_stopped_worker_left_pending(self, domain):
        category = Shipment.meta_.stream_category
        first = _stream_subscription(domain)
        await _start(first)
        for label in ("a", "b", "c"):
            _publish(domain, category, label)
        _leave_pending(domain, category, first.consumer_group, 3)

        second = _stream_subscription(domain, messages_per_tick=10)
        await _start(second)
        processed = await _read_and_process(second)

        assert processed == 3
        assert handled == ["a", "b", "c"]
        assert _pending_by_consumer(domain, category, second.consumer_group) == {}

    async def test_leaves_entries_younger_than_the_threshold(self, domain):
        category = Shipment.meta_.stream_category
        domain.config["server"]["reclaim_idle_seconds"] = 60
        first = _stream_subscription(domain)
        await _start(first)
        _publish(domain, category, "a")
        _leave_pending(domain, category, first.consumer_group, 1)

        second = _stream_subscription(domain)
        await _start(second)

        assert second.retry_counts == {}
        assert _pending_by_consumer(domain, category, second.consumer_group) == {
            STOPPED_CONSUMER: 1
        }

    async def test_a_claimed_message_keeps_its_earlier_deliveries(self, domain):
        # One earlier delivery plus one failure here reaches max_retries=2, so the
        # message goes to the dead-letter stream instead of a retry.
        category = Shipment.meta_.stream_category
        first = _stream_subscription(domain, max_retries=2)
        await _start(first)
        _publish(domain, category, "poison", fail=True)
        _leave_pending(domain, category, first.consumer_group, 1)

        second = _stream_subscription(domain, max_retries=2)
        await _start(second)
        assert list(second.retry_counts.values()) == [1]

        await _read_and_process(second)

        client = domain.brokers["default"].get_connection()
        assert client.xlen(second.dlq_stream) == 1
        assert _pending_by_consumer(domain, category, second.consumer_group) == {}

    async def test_claims_on_the_backfill_stream_too(self, lanes_domain):
        first = _stream_subscription(lanes_domain)
        await _start(first)
        _publish(lanes_domain, first.backfill_stream, "late")
        _leave_pending(lanes_domain, first.backfill_stream, first.consumer_group, 1)

        second = _stream_subscription(lanes_domain)
        await _start(second)

        assert _pending_by_consumer(
            lanes_domain, second.backfill_stream, second.consumer_group
        ) == {second.consumer_name: 1}
        primary, backfill = await second._read_lanes_blocking()
        assert primary == []
        await second.process_batch(backfill, stream=second.backfill_stream)
        assert handled == ["late"]


class TestStoppedWorkerStates:
    """A message a stopped worker still meant to retry is claimed like any other."""

    async def test_claims_a_message_waiting_for_its_retry(self, domain):
        category = Shipment.meta_.stream_category
        first = _stream_subscription(domain, max_retries=3)
        await _start(first)
        _publish(domain, category, "flaky")
        failing_labels.add("flaky")
        await _read_and_process(first)
        assert list(first.retry_counts.values()) == [1]
        assert _pending_by_consumer(domain, category, first.consumer_group) == {
            first.consumer_name: 1
        }
        _make_pending_idle(domain, category, first.consumer_group)
        failing_labels.clear()

        second = _stream_subscription(domain, max_retries=3)
        await _start(second)
        processed = await _read_and_process(second)

        assert processed == 1
        assert handled == ["flaky"]
        assert _pending_by_consumer(domain, category, second.consumer_group) == {}

    async def test_restarts_count_only_the_failed_attempts(self, domain):
        # Three workers each fail the message once and stop. With max_retries=4 the
        # third failure is still a retry.
        category = Shipment.meta_.stream_category
        _publish(domain, category, "flaky")
        failing_labels.add("flaky")
        for attempt in (1, 2, 3):
            worker = _stream_subscription(domain, max_retries=4)
            await _start(worker)
            await _read_and_process(worker)
            assert list(worker.retry_counts.values()) == [attempt]
            _make_pending_idle(domain, category, worker.consumer_group)

        client = domain.brokers["default"].get_connection()
        assert client.xlen(worker.dlq_stream) == 0

    async def test_claims_a_message_held_by_an_open_circuit_breaker(self, domain):
        category = Shipment.meta_.stream_category
        first = _stream_subscription(domain, circuit_breaker_threshold=1)
        await _start(first)
        _publish(domain, category, "held")
        failing_labels.add("held")
        await _read_and_process(first)
        assert first.circuit_state == CircuitBreakerState.OPEN
        assert _pending_by_consumer(domain, category, first.consumer_group) == {
            first.consumer_name: 1
        }
        _make_pending_idle(domain, category, first.consumer_group)
        failing_labels.clear()

        second = _stream_subscription(domain, circuit_breaker_threshold=1)
        await _start(second)
        processed = await _read_and_process(second)

        assert processed == 1
        assert handled == ["held"]
        assert _pending_by_consumer(domain, category, second.consumer_group) == {}


def _pause_handling(subscription: StreamSubscription, pause: dict[str, float]):
    """Make the engine wait *pause[label]* seconds after handling that label.

    A negative pause holds the batch until it is cancelled.
    """
    engine = subscription.engine
    handle_message = engine.handle_message

    async def handle_then_pause(handler, message, **kwargs):
        result = await handle_message(handler, message, **kwargs)
        wait = pause.get(message.data["label"])
        if wait is not None and wait < 0:
            await asyncio.Event().wait()
        elif wait is not None:
            await asyncio.sleep(wait)
        return result

    engine.handle_message = handle_then_pause  # type: ignore[method-assign]


class TestShutdownMidBatch:
    """A shutdown that starts mid-batch on a Redis stream subscription."""

    async def test_batch_that_finishes_in_the_drain_window_is_all_acked(
        self, domain, caplog
    ):
        category = Shipment.meta_.stream_category
        domain.config["server"]["drain_timeout"] = 5
        sub = _stream_subscription(domain, messages_per_tick=10)
        await _start(sub)
        for label in ("a", "b", "c"):
            _publish(domain, category, label)
        _pause_handling(sub, {"a": 0.05})
        # Shutdown closes the broker's connection.
        client = domain.brokers["default"].get_connection()

        messages = await sub.get_next_batch_of_messages()
        assert len(messages) == 3
        batch = asyncio.ensure_future(sub.process_batch(messages))
        await asyncio.sleep(0.01)
        with caplog.at_level(logging.WARNING):
            await sub.engine.shutdown()

        assert batch.result() == 3
        assert handled == ["a", "b", "c"]
        assert _pending_on(client, category, sub.consumer_group) == {}
        assert client.xlen(sub.dlq_stream) == 0
        assert not [r for r in caplog.records if "Failed" in r.getMessage()]

    async def test_drain_timeout_leaves_the_rest_pending_without_failing_it(
        self, domain
    ):
        category = Shipment.meta_.stream_category
        domain.config["server"]["drain_timeout"] = 0.1
        sub = _stream_subscription(
            domain, messages_per_tick=10, circuit_breaker_threshold=1
        )
        sub.retry_delay_seconds = 5
        await _start(sub)
        for label in ("a", "b", "c"):
            _publish(domain, category, label)
        traces = _attach_recording_redis(sub.engine.emitter)
        _pause_handling(sub, {"a": 0.05, "b": -1})
        # Shutdown closes the broker's connection.
        client = domain.brokers["default"].get_connection()

        messages = await sub.get_next_batch_of_messages()
        batch = asyncio.ensure_future(sub.process_batch(messages))
        await asyncio.sleep(0.01)
        started = time.monotonic()
        await sub.engine.shutdown()

        assert batch.cancelled()
        assert time.monotonic() - started < 2
        # "a" was acked. "b" was handled but cancelled before its ack. "c" was never
        # reached. Both stay pending for a later start to claim.
        assert handled == ["a", "b"]
        assert _pending_on(client, category, sub.consumer_group) == {
            sub.consumer_name: 2
        }
        assert sub.retry_counts == {}
        assert sub.consecutive_handler_failures == 0
        assert sub.circuit_state == CircuitBreakerState.CLOSED
        assert [t for t in traces.traces() if t["event"] == "message.nacked"] == []


class TestBrokerSubscription:
    async def test_handles_what_a_stopped_worker_left_pending(self, domain):
        broker = domain.brokers["default"]
        engine = Engine(domain, test_mode=True)
        first = BrokerSubscription(engine, broker, "labels", LabelPrinter)
        broker.publish("labels", {"label": "x"})
        broker.publish("labels", {"label": "y"})
        _leave_pending(domain, "labels", first.subscriber_name, 2)

        second = BrokerSubscription(engine, broker, "labels", LabelPrinter)
        await _start(second)
        messages = await second.get_next_batch_of_messages()
        await second.process_batch(messages)

        assert sorted(handled) == ["x", "y"]
        assert _pending_by_consumer(domain, "labels", second.subscriber_name) == {}

    async def test_restart_counts_only_the_failed_attempts(self, domain):
        # A lone message fails once, then the worker stops. A read that returns
        # fewer entries than asked for must not deliver the same entry twice.
        # Otherwise the restarted worker counts two failed attempts, and the second
        # failure dead-letters the message with max_retries=3.
        broker = domain.brokers["default"]
        engine = Engine(domain, test_mode=True)
        broker.publish("labels", {"label": "flaky"})
        failing_labels.add("flaky")
        first = BrokerSubscription(
            engine, broker, "labels", LabelPrinter, max_retries=3, retry_delay_seconds=0
        )
        await first.process_batch(await first.get_next_batch_of_messages())
        assert list(first.retry_counts.values()) == [1]

        # A restarted process reads under a new consumer name.
        broker._adapter._consumer_name = "restarted-worker"
        _make_pending_idle(domain, "labels", first.subscriber_name)
        second = BrokerSubscription(
            engine, broker, "labels", LabelPrinter, max_retries=3, retry_delay_seconds=0
        )
        await _start(second)
        assert list(second.retry_counts.values()) == [1]
        await second.process_batch(await second.get_next_batch_of_messages())

        assert list(second.retry_counts.values()) == [2]
        assert broker.get_connection().xlen(second.dlq_stream) == 0

    async def test_handles_claimed_entries_while_new_ones_fill_a_batch(self, domain):
        broker = domain.brokers["default"]
        engine = Engine(domain, test_mode=True)
        first = BrokerSubscription(engine, broker, "labels", LabelPrinter)
        broker.publish("labels", {"label": "x"})
        broker.publish("labels", {"label": "y"})
        _leave_pending(domain, "labels", first.subscriber_name, 2)
        for i in range(10):
            broker.publish("labels", {"label": f"new-{i}"})

        second = BrokerSubscription(engine, broker, "labels", LabelPrinter)
        assert second.messages_per_tick == 10
        await _start(second)
        await second.process_batch(await second.get_next_batch_of_messages())

        assert handled == ["x", "y"] + [f"new-{i}" for i in range(8)]
        assert _pending_by_consumer(domain, "labels", second.subscriber_name) == {}

    async def test_a_nacked_entry_comes_back_on_a_busy_stream(self, domain):
        broker = domain.brokers["default"]
        engine = Engine(domain, test_mode=True)
        broker.publish("labels", {"label": "flaky"})
        failing_labels.add("flaky")
        subscription = BrokerSubscription(
            engine, broker, "labels", LabelPrinter, max_retries=3, retry_delay_seconds=0
        )
        await subscription.process_batch(
            await subscription.get_next_batch_of_messages()
        )
        assert list(subscription.retry_counts.values()) == [1]
        failing_labels.clear()
        for i in range(10):
            broker.publish("labels", {"label": f"new-{i}"})

        messages = await subscription.get_next_batch_of_messages()
        expected = ["flaky"] + [f"new-{i}" for i in range(9)]
        assert [payload["label"] for _, payload in messages] == expected
        await subscription.process_batch(messages)

        assert handled == expected


class TestBrokerReclaim:
    def test_pages_through_more_entries_than_one_claim_returns(self, domain):
        """The claim loop follows the cursor past the first page of entries."""
        broker = domain.brokers["default"]._adapter
        broker.create_group("bulk", "group")
        for i in range(250):
            broker.redis_instance.xadd("bulk", {"i": str(i)})
        _leave_pending(domain, "bulk", "group", 250)

        counts = broker.reclaim_idle_pending("bulk", "group", "new", 10)

        assert len(counts) == 250
        assert set(counts.values()) == {1}
        assert _pending_by_consumer(domain, "bulk", "group") == {"new": 250}

    def test_a_claim_does_not_count_as_a_delivery(self, domain):
        broker = domain.brokers["default"]._adapter
        broker.create_group("again", "group")
        broker.redis_instance.xadd("again", {"i": "1"})
        _leave_pending(domain, "again", "group", 1)

        assert list(
            broker.reclaim_idle_pending("again", "group", "a", 10).values()
        ) == [1]
        _make_pending_idle(domain, "again", "group")
        assert list(
            broker.reclaim_idle_pending("again", "group", "b", 10).values()
        ) == [1]

    def test_missing_group_claims_nothing(self, domain):
        broker = domain.brokers["default"]._adapter
        broker.redis_instance.xadd("orphan", {"i": "1"})

        assert broker.reclaim_idle_pending("orphan", "group", "new", 10) == {}

    def test_group_deleted_after_caching_claims_nothing_and_recreates_it(self, domain):
        # The test deletes the group in Redis while the broker's group cache still
        # lists it, so the claim fails with NOGROUP.
        broker = domain.brokers["default"]._adapter
        broker.create_group("dropped", "group")
        broker.redis_instance.xadd("dropped", {"i": "1"})
        broker.redis_instance.xgroup_destroy("dropped", "group")

        assert broker.reclaim_idle_pending("dropped", "group", "new", 10) == {}
        groups = broker.redis_instance.xinfo_groups("dropped")
        assert [
            g["name"].decode() if isinstance(g["name"], bytes) else g["name"]
            for g in groups
        ] == ["group"]

    def test_other_claim_errors_are_raised(self, domain):
        broker = domain.brokers["default"]._adapter
        broker.redis_instance.set("not-a-stream", "x")

        with pytest.raises(redis.ResponseError, match="WRONGTYPE"):
            broker.reclaim_idle_pending("not-a-stream", "group", "new", 10)

    def test_error_after_a_claimed_page_returns_that_pages_counts(self, domain, caplog):
        # A broker error on the second page stops the scan. The entries that the
        # first page claimed keep their delivery counts. Each page reads its counts
        # in the same call that claims it.
        broker = domain.brokers["default"]._adapter
        broker.create_group("partial", "group")
        for i in range(150):
            broker.redis_instance.xadd("partial", {"i": str(i)})
        _leave_pending(domain, "partial", "group", 150)
        # A second delivery of every entry to the stopped worker.
        broker.redis_instance.xreadgroup(
            "group", STOPPED_CONSUMER, {"partial": "0"}, count=150
        )
        _make_pending_idle(domain, "partial", "group")

        claim = broker._lua_autoclaim_justid
        calls = 0

        def fail_second_page(*args, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise redis.ConnectionError("connection lost")
            return claim(*args, **kwargs)

        broker._lua_autoclaim_justid = fail_second_page
        with caplog.at_level(logging.WARNING, logger="protean.adapters.broker.redis"):
            counts = broker.reclaim_idle_pending("partial", "group", "new", 10)

        assert len(counts) == 100
        assert set(counts.values()) == {2}
        assert "Stopped claiming idle entries for group on partial after 100" in (
            caplog.text
        )

    def test_none_claims_into_the_brokers_own_consumer(self, domain):
        broker = domain.brokers["default"]._adapter
        broker.create_group("own", "group")
        broker.redis_instance.xadd("own", {"i": "1"})
        _leave_pending(domain, "own", "group", 1)

        assert len(broker.reclaim_idle_pending("own", "group", None, 10)) == 1
        assert _pending_by_consumer(domain, "own", "group") == {
            broker._consumer_name: 1
        }


async def test_claiming_first_lets_cleanup_remove_the_stopped_consumer(domain):
    # The stale-consumer cleanup skips a consumer with pending entries. The claim
    # empties the stopped consumer first, so the same start removes it.
    category = Shipment.meta_.stream_category
    first = _stream_subscription(domain)
    await _start(first)
    _publish(domain, category, "a")
    client = domain.brokers["default"].get_connection()
    client.xreadgroup(first.consumer_group, first.consumer_name, {category: ">"})
    _make_pending_idle(domain, category, first.consumer_group)

    second = _stream_subscription(domain)
    await _start(second)

    consumers = client.xinfo_consumers(category, second.consumer_group)
    names = {
        c["name"].decode() if isinstance(c["name"], bytes) else c["name"]
        for c in consumers
    }
    assert first.consumer_name not in names
    assert _pending_by_consumer(domain, category, second.consumer_group) == {
        second.consumer_name: 1
    }


def _run_one_batch_per_poll(subscription: StreamSubscription) -> None:
    """Make each ``poll()`` stop after the batch it processes and trims."""
    process_batch = subscription.process_batch

    async def process_then_stop(messages, stream=None):
        result = await process_batch(messages, stream=stream)
        subscription.keep_going = False
        return result

    subscription.process_batch = process_then_stop  # type: ignore[method-assign]


async def _poll_one_batch(subscription: StreamSubscription) -> None:
    # A poll that finds nothing to read loops until the timeout fails the test.
    subscription.keep_going = True
    await asyncio.wait_for(subscription.poll(), timeout=5)


class TestTrimAfterRestart:
    """A trim after a batch keeps the entries still pending in the group.

    The trim is approximate (``MINID ~``), so Redis removes only whole stream
    nodes, by default of up to 100 entries or 4,096 bytes. Each test publishes
    1,000 entries and handles them in batches of 250. The first test leaves
    all 1,000 pending and the second leaves 300. A trim bounded by the last
    delivered entry instead of the oldest pending one removes whole nodes of
    entries nobody has handled.
    """

    async def test_reclaimed_backlog_larger_than_one_batch_keeps_its_payloads(
        self, domain
    ):
        category = Shipment.meta_.stream_category
        labels = [str(i) for i in range(1000)]
        first = _stream_subscription(domain)
        await _start(first)
        for label in labels:
            _publish(domain, category, label)
        _leave_pending(domain, category, first.consumer_group, 1000)

        second = _stream_subscription(domain, messages_per_tick=250)
        trims = _record_trims(domain)
        _run_one_batch_per_poll(second)
        await _start(second)
        group = second.consumer_group
        assert _pending_by_consumer(domain, category, group) == {
            second.consumer_name: 1000
        }

        await _poll_one_batch(second)

        assert handled == labels[:250]
        assert len(trims) == 1
        assert trims[0][0] == category
        assert trims[0][1] > 0
        client = domain.brokers["default"].get_connection()
        pending_ids = {
            entry["message_id"]
            for entry in client.xpending_range(category, group, "-", "+", 1000)
        }
        assert len(pending_ids) == 750
        kept = dict(client.xrange(category))
        assert pending_ids <= kept.keys()

        for _ in range(3):
            await _poll_one_batch(second)

        assert handled == labels
        assert _pending_by_consumer(domain, category, group) == {}

    async def test_fast_restart_keeps_the_entries_it_skipped(self, domain):
        # The stopped worker's entries are too young to claim, so the new worker
        # reads past them. They stay pending, and the trim keeps them.
        category = Shipment.meta_.stream_category
        domain.config["server"]["reclaim_idle_seconds"] = 60
        labels = [str(i) for i in range(1000)]
        first = _stream_subscription(domain)
        await _start(first)
        for label in labels:
            _publish(domain, category, label)
        client = domain.brokers["default"].get_connection()
        reply = client.xreadgroup(
            first.consumer_group, first.consumer_name, {category: ">"}, count=300
        )
        skipped_ids = [entry_id for entry_id, _ in reply[0][1]]
        assert len(skipped_ids) == 300

        second = _stream_subscription(domain, messages_per_tick=250)
        trims = _record_trims(domain)
        _run_one_batch_per_poll(second)
        await _start(second)
        await _poll_one_batch(second)

        group = second.consumer_group
        assert _pending_by_consumer(domain, category, group) == {
            first.consumer_name: 300
        }
        assert trims == [(category, 0)]
        assert handled == labels[300:550]
        claimed = client.xclaim(
            category,
            group,
            second.consumer_name,
            min_idle_time=0,
            message_ids=skipped_ids,
        )
        assert len(claimed) == 300
        assert all(entry and entry[1] for entry in claimed)
