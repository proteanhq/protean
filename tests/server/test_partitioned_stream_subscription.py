"""Two-instance tests of the partitioned stream consumer on a live Redis (ADR-0028).

Two ``PartitionedStreamSubscription`` instances stand in for two engine
instances. They share one consumer group and have distinct owner ids. Redis
holds the ownership lease under ``{group}:{key}:__lease__`` with the value
``{owner_id}:{generation}``. This lease is the cross-instance in-progress marker
from the sequential processing ADR (ADR-0028). The instances coordinate only
through Redis and keep no coordination state in process memory. Two owner ids on
one Redis therefore model two processes.
To show that no two instances process one key at once, a test checks that
exactly one instance holds the key's lease.

The tests drive draining step by step with ``_auto_workers=False``, so ordering,
halt, fence, reclaim, discovery and reaping run without timing races. One
end-to-end test runs the real async poll loops to check the wiring.
"""

import asyncio
from collections import defaultdict
from uuid import uuid4

import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.event import BaseEvent
from protean.core.event_handler import BaseEventHandler
from protean.core.process_manager import BaseProcessManager
from protean.domain import Domain
from protean.fields import Identifier, Integer, String
from protean.port.broker import LeaseLostError
from protean.server import Engine
from protean.server.subscription.partitioned_stream_subscription import (
    PartitionedStreamSubscription,
)
from protean.utils.eventing import Message
from protean.utils.mixins import handle
from tests.shared import REDIS_URI

pytestmark = [pytest.mark.redis, pytest.mark.no_test_domain]

# The tests run in one process, so plain dicts record the order. The tests check
# cross-instance exclusion on the Redis lease.
processed: dict[str, list[int]] = defaultdict(list)
pm_processed: dict[str, list[str]] = defaultdict(list)
poison: dict[str, int] = {}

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


class OrderPlaced(BaseEvent):
    order_id = Identifier(identifier=True)
    client_id = String()
    seq = Integer()


class Order(BaseAggregate):
    client_id = String()
    seq = Integer()


class OrderTracker(BaseEventHandler):
    @handle(OrderPlaced)
    def track(self, event: OrderPlaced) -> None:
        # A poisoned (client_id, seq) pair fails on every attempt, so its partition
        # halts.
        if poison.get(event.client_id) == event.seq:
            raise RuntimeError(f"poison {event.client_id}:{event.seq}")
        processed[event.client_id].append(event.seq)


class PaymentReceived(BaseEvent):
    payment_id = Identifier(identifier=True)
    order_id = Identifier()
    seq = Integer()


class Payment(BaseAggregate):
    order_id = Identifier()


class OrderSaga(BaseProcessManager):
    @handle(OrderPlaced, start=True, correlate="order_id")
    def on_order(self, event: OrderPlaced) -> None:
        pm_processed[event.order_id].append(f"order:{event.seq}")

    @handle(PaymentReceived, correlate="order_id")
    def on_payment(self, event: PaymentReceived) -> None:
        pm_processed[event.order_id].append(f"payment:{event.seq}")


def _build_domain(
    name: str, db: int, *, with_pm: bool = False, lanes: bool = False
) -> Domain:
    # Every test's domain reuses the same element classes. Protean caches a
    # handler's ``_handlers`` on the class at the first registration. Protean derives
    # each event's ``__type__`` from the domain name. If a later domain had another
    # name, its message types would not match the cached handler map. This
    # function therefore names each domain by flavour, PM or plain, and ignores the
    # ``name`` argument.
    name = "PmSeq" if with_pm else "PartSeq"
    domain = _new_domain(name=name)
    domain.config["brokers"]["default"] = {
        "provider": "redis",
        "URI": f"{REDIS_URI}/{db}",
    }
    domain.config["command_processing"] = "sync"
    domain.config["event_processing"] = "sync"
    # Short intervals keep the reaping and lease tests fast.
    domain.config["server"] = {
        "partitioning": {
            "lease_ttl_ms": 3000,
            "heartbeat_interval_seconds": 0.3,
            "poll_interval_seconds": 0.02,
            "reap_idle_ms": 0,
        },
        "priority_lanes": {
            "enabled": lanes,
            "threshold": 0,
            "backfill_suffix": "backfill",
        },
    }
    domain._initialize()
    domain.register(Order)
    domain.register(OrderPlaced, part_of=Order)
    if with_pm:
        domain.register(Payment)
        domain.register(PaymentReceived, part_of=Payment)
        domain.register(OrderSaga, sequential_by=True)
    else:
        domain.register(OrderTracker, part_of=Order, sequential_by="client_id")
    domain.init(traverse=False)
    return domain


@pytest.fixture(autouse=True)
def _reset() -> None:
    processed.clear()
    pm_processed.clear()
    poison.clear()


@pytest.fixture
def domain() -> Domain:
    domain = _build_domain("PartTest", 11)
    with domain.domain_context():
        domain.brokers["default"].clear()
        yield domain
        domain.brokers["default"].clear()


@pytest.fixture
def lanes_domain() -> Domain:
    domain = _build_domain("PartTest", 11, lanes=True)
    with domain.domain_context():
        domain.brokers["default"].clear()
        yield domain
        domain.brokers["default"].clear()


@pytest.fixture
def category(domain: Domain) -> str:
    return Order.meta_.stream_category


async def _make_sub(
    domain: Domain,
    *,
    correlated: bool = False,
    categories: list[str] | None = None,
    auto_workers: bool = False,
) -> PartitionedStreamSubscription:
    engine = Engine(domain=domain, test_mode=True)
    primary = (categories or [Order.meta_.stream_category])[0]
    handler = OrderSaga if correlated else OrderTracker
    sub = PartitionedStreamSubscription(
        engine=engine,
        stream_category=primary,
        handler=handler,
        stream_categories=categories or [Order.meta_.stream_category],
        correlated=correlated,
        max_retries=2,
        retry_delay_seconds=0,
    )
    sub._auto_workers = auto_workers
    await sub.initialize()
    return sub


def _publish(domain: Domain, category: str, event: BaseEvent, key: str) -> None:
    """Publish an event to its partition stream the way the outbox does."""
    broker = domain.brokers["default"]
    message = Message.from_domain_object(event)
    broker._record_partition(category, key)
    broker.publish(f"{category}:{key}", message.to_dict())


def _order_event(client_id: str, seq: int) -> OrderPlaced:
    return OrderPlaced(order_id=str(uuid4()), client_id=client_id, seq=seq)


def _publish_lane(
    domain: Domain, category: str, event: BaseEvent, key: str, *, backfill: bool = False
) -> None:
    broker = domain.brokers["default"]
    broker._record_partition(category, key)
    stream = f"{category}:{key}"
    if backfill:
        stream = f"{stream}:backfill"
    broker.publish(stream, Message.from_domain_object(event).to_dict())


async def _drain(
    sub: PartitionedStreamSubscription, partition_id: str, times: int = 30
) -> None:
    """Drain a partition until it halts or is empty, in at most ``times`` passes.

    A failed head returns 0 processed and leaves a retry in ``retry_counts``. A
    pass with 0 processed ends the loop only when no retry is outstanding.
    """
    owned = sub._owned[partition_id]
    await sub._reclaim(owned)
    for _ in range(times):
        if owned.halted:
            break
        processed_n = await sub._drain_once(owned)
        if processed_n == 0 and not owned.retry_counts:
            break


def test_factory_selects_partitioned_for_sequential_by(domain: Domain) -> None:
    engine = Engine(domain=domain, test_mode=True)
    subs = [
        s
        for s in engine._subscriptions.values()
        if isinstance(s, PartitionedStreamSubscription)
    ]
    assert len(subs) == 1
    assert subs[0].handler is OrderTracker


def test_non_sequential_pm_and_empty_categories_are_not_partitioned(
    domain: Domain,
) -> None:
    from types import SimpleNamespace

    engine = Engine(domain=domain, test_mode=True)
    not_opted_in = SimpleNamespace(
        meta_=SimpleNamespace(sequential_by=None, stream_categories=["x"])
    )
    no_categories = SimpleNamespace(
        meta_=SimpleNamespace(sequential_by=True, stream_categories=[])
    )
    assert engine._is_partitioned_process_manager(not_opted_in) is False
    assert engine._is_partitioned_process_manager(no_categories) is False


def test_non_partitioned_category_uses_plain_stream(domain: Domain) -> None:
    engine = Engine(domain=domain, test_mode=True)
    assert (
        engine.subscription_factory._is_partitioned_category("not::partitioned")
        is False
    )


def test_factory_plain_stream_when_broker_cannot_partition() -> None:
    # The inline broker does not advertise STREAM_PARTITIONING, so ``sequential_by``
    # has no effect and the handler keeps a plain stream subscription (ADR-0028,
    # decision 8).
    domain = _new_domain(name="InlinePart")
    domain.config["event_processing"] = "sync"
    domain._initialize()
    domain.register(Order)
    domain.register(OrderPlaced, part_of=Order)
    domain.register(OrderTracker, part_of=Order, sequential_by="client_id")
    domain.init(traverse=False)
    with domain.domain_context():
        engine = Engine(domain=domain, test_mode=True)
        trackers = [
            s
            for s in engine._subscriptions.values()
            if getattr(s, "handler", None) is OrderTracker
        ]
        assert len(trackers) == 1
        assert not isinstance(trackers[0], PartitionedStreamSubscription)


async def test_strict_per_key_order(domain: Domain, category: str) -> None:
    for seq in range(4):
        _publish(domain, category, _order_event("A", seq), "A")

    sub = await _make_sub(domain)
    await sub._discovery_pass()
    await _drain(sub, "A")

    assert processed["A"] == [0, 1, 2, 3]


async def test_single_owner_across_instances(domain: Domain, category: str) -> None:
    _publish(domain, category, _order_event("A", 0), "A")

    sub_a = await _make_sub(domain)
    sub_b = await _make_sub(domain)

    await sub_a._discovery_pass()
    await sub_b._discovery_pass()

    owners = [s for s in (sub_a, sub_b) if "A" in s._owned]
    assert len(owners) == 1
    owner, other = owners[0], (sub_b if owners[0] is sub_a else sub_a)

    stream = f"{category}:A"
    lease_key = owner._lease_key("A")
    with pytest.raises(LeaseLostError):
        domain.brokers["default"]._read_partition_fenced(
            stream,
            owner.consumer_group,
            "intruder:99",
            lease_key,
            "intruder:99",
        )
    assert other


async def test_cross_key_parallelism(domain: Domain, category: str) -> None:
    # Each instance drains its own key while the other instance holds a lease. A
    # single global lock would stop sub_b from taking B while sub_a holds A. The
    # test therefore distinguishes per-key serialization from global serialization.
    _publish(domain, category, _order_event("A", 0), "A")
    _publish(domain, category, _order_event("B", 0), "B")

    sub_a = await _make_sub(domain)
    sub_b = await _make_sub(domain)

    await sub_a._acquire_new({"A": [(category, f"{category}:A")]})
    await sub_b._acquire_new({"B": [(category, f"{category}:B")]})

    assert "A" in sub_a._owned
    assert "B" in sub_b._owned
    assert "A" not in sub_b._owned
    assert "B" not in sub_a._owned

    await sub_a._drain_once(sub_a._owned["A"])
    await sub_b._drain_once(sub_b._owned["B"])
    assert processed["A"] == [0]
    assert processed["B"] == [0]
    assert "A" in sub_a._owned and "B" in sub_b._owned


async def test_halt_on_poison_is_partition_scoped(
    domain: Domain, category: str
) -> None:
    # Seq 1, the second event of A, fails on every attempt.
    poison["A"] = 1
    for seq in range(3):
        _publish(domain, category, _order_event("A", seq), "A")
    for seq in range(3):
        _publish(domain, category, _order_event("B", seq), "B")

    sub = await _make_sub(domain)
    await sub._discovery_pass()
    await _drain(sub, "A")
    await _drain(sub, "B")

    assert processed["A"] == [0]
    assert sub._owned["A"].halted is True
    assert processed["B"] == [0, 1, 2]
    assert sub._owned["B"].halted is False

    # Nothing moves the poison message to a DLQ. It stays pending as the head for
    # an operator to resolve. This check catches a regression that loses the
    # message by acking it before the halt.
    broker = domain.brokers["default"]
    assert broker.dlq_depth(f"{category}:A:dlq") == 0
    pending = broker.get_connection().xpending(f"{category}:A", sub.consumer_group)
    assert pending["pending"] == 1


async def test_crash_failover_reclaims_pending(domain: Domain, category: str) -> None:
    for seq in range(3):
        _publish(domain, category, _order_event("A", seq), "A")

    broker = domain.brokers["default"]
    sub_a = await _make_sub(domain)
    await sub_a._discovery_pass()
    owned_a = sub_a._owned["A"]
    stream = f"{category}:A"

    # A reads seq 0, runs its handler and crashes before the ack. The sequential
    # processing ADR (ADR-0028) says this applied but unacknowledged message has to
    # run again and never be lost.
    delivered = broker._read_partition_fenced(
        stream,
        sub_a.consumer_group,
        owned_a.consumer_name,
        owned_a.lease_key,
        owned_a.fence_token,
    )
    assert [m[1]["data"]["seq"] for m in delivered] == [0]
    await sub_a.engine.handle_message(
        sub_a.handler, Message.deserialize(delivered[0][1])
    )
    assert processed["A"] == [0]
    # Deleting the lease stands for its expiry after the crash.
    broker.get_connection().delete(owned_a.lease_key)

    sub_b = await _make_sub(domain)
    await sub_b._discovery_pass()
    assert "A" in sub_b._owned
    assert sub_b._owned["A"].generation > owned_a.generation
    await _drain(sub_b, "A")

    # Apply is at-least-once across the crash. Seq 0 ran on A without an ack and
    # ran again on B. The test therefore checks order and loss on the deduplicated
    # list.
    assert _dedup_in_order(processed["A"]) == [0, 1, 2]
    assert processed["A"].count(0) == 2


async def test_stall_failover_fence_holds(domain: Domain, category: str) -> None:
    for seq in range(3):
        _publish(domain, category, _order_event("A", seq), "A")

    broker = domain.brokers["default"]
    sub_a = await _make_sub(domain)
    await sub_a._discovery_pass()
    owned_a = sub_a._owned["A"]

    # A stalls until its lease expires.
    broker.get_connection().delete(owned_a.lease_key)
    sub_b = await _make_sub(domain)
    await sub_b._discovery_pass()
    owned_b = sub_b._owned["A"]
    assert owned_b.generation > owned_a.generation

    stream = f"{category}:A"
    with pytest.raises(LeaseLostError):
        broker._read_partition_fenced(
            stream,
            sub_a.consumer_group,
            owned_a.consumer_name,
            owned_a.lease_key,
            owned_a.fence_token,
        )
    with pytest.raises(LeaseLostError):
        broker._ack_partition_fenced(
            stream,
            "0-0",
            sub_a.consumer_group,
            owned_a.lease_key,
            owned_a.fence_token,
        )

    await _drain(sub_b, "A")
    assert processed["A"] == [0, 1, 2]


async def test_dynamic_discovery(domain: Domain, category: str) -> None:
    _publish(domain, category, _order_event("A", 0), "A")
    sub = await _make_sub(domain)
    await sub._discovery_pass()
    assert set(sub._owned) == {"A"}

    _publish(domain, category, _order_event("B", 0), "B")
    await sub._discovery_pass()
    assert set(sub._owned) == {"A", "B"}


async def test_cold_partition_reaping(domain: Domain, category: str) -> None:
    _publish(domain, category, _order_event("A", 0), "A")
    sub = await _make_sub(domain)
    await sub._discovery_pass()
    await _drain(sub, "A")
    assert processed["A"] == [0]

    broker = domain.brokers["default"]
    assert "A" in broker._partition_keys(category)

    # The fixture sets ``reap_idle_ms`` to 0, so a drained partition retires at once.
    retired = await sub._retire(sub._owned["A"])
    assert retired is True
    assert "A" not in broker._partition_keys(category)
    assert "A" not in sub._owned


async def test_reaped_key_is_rediscovered_when_republished(
    domain: Domain, category: str
) -> None:
    # After a reap, publishing the key again adds it back to the index. No message
    # then sits on a stream that discovery cannot find. The publisher keeps no
    # cache that could skip the re-add. The outbox tests check that the outbox
    # always records the key.
    broker = domain.brokers["default"]
    _publish(domain, category, _order_event("A", 0), "A")
    sub = await _make_sub(domain)
    await sub._discovery_pass()
    await _drain(sub, "A")
    assert await sub._retire(sub._owned["A"]) is True
    assert "A" not in broker._partition_keys(category)

    _publish(domain, category, _order_event("A", 1), "A")
    assert "A" in broker._partition_keys(category)
    await sub._discovery_pass()
    assert "A" in sub._owned
    await _drain(sub, "A")
    assert processed["A"] == [0, 1]


async def test_backfill_lane_partition_is_consumed(lanes_domain: Domain) -> None:
    # A low-priority partitioned event goes to ``{category}:{key}:backfill``. The
    # consumer has to read that lane, or nothing handles the event.
    category = Order.meta_.stream_category
    _publish_lane(lanes_domain, category, _order_event("A", 0), "A", backfill=True)
    sub = await _make_sub(lanes_domain)
    assert sub._lanes_enabled
    await sub._discovery_pass()
    await _drain(sub, "A")
    assert processed["A"] == [0]


async def test_primary_lane_drained_before_backfill(lanes_domain: Domain) -> None:
    category = Order.meta_.stream_category
    _publish_lane(lanes_domain, category, _order_event("A", 0), "A")
    _publish_lane(lanes_domain, category, _order_event("A", 1), "A", backfill=True)
    sub = await _make_sub(lanes_domain)
    await sub._discovery_pass()
    await _drain(sub, "A")
    assert processed["A"] == [0, 1]


async def test_retire_covers_backfill_lane(lanes_domain: Domain) -> None:
    # Retirement reaps a key only after both lanes are drained. It deletes the
    # backfill stream as well.
    category = Order.meta_.stream_category
    broker = lanes_domain.brokers["default"]
    _publish_lane(lanes_domain, category, _order_event("A", 0), "A")
    _publish_lane(lanes_domain, category, _order_event("A", 1), "A", backfill=True)
    sub = await _make_sub(lanes_domain)
    await sub._discovery_pass()
    await _drain(sub, "A")
    assert processed["A"] == [0, 1]

    assert await sub._retire(sub._owned["A"]) is True
    assert "A" not in broker._partition_keys(category)
    assert broker.get_connection().exists(f"{category}:A:backfill") == 0


async def test_process_manager_serializes_per_correlation() -> None:
    domain = _build_domain("PmTest", 11, with_pm=True)
    with domain.domain_context():
        broker = domain.brokers["default"]
        broker.clear()
        order_cat = Order.meta_.stream_category
        pay_cat = Payment.meta_.stream_category

        oid1, oid2 = "corr-1", "corr-2"
        broker._record_partition(order_cat, oid1)
        broker.publish(
            f"{order_cat}:{oid1}",
            Message.from_domain_object(_pm_order(oid1, 0)).to_dict(),
        )
        broker._record_partition(pay_cat, oid1)
        broker.publish(
            f"{pay_cat}:{oid1}",
            Message.from_domain_object(_pm_payment(oid1, 1)).to_dict(),
        )
        broker._record_partition(order_cat, oid2)
        broker.publish(
            f"{order_cat}:{oid2}",
            Message.from_domain_object(_pm_order(oid2, 0)).to_dict(),
        )

        sub = await _make_sub(domain, correlated=True, categories=[order_cat, pay_cat])
        await sub._discovery_pass()

        assert set(sub._owned) == {oid1, oid2}
        assert {c for c, _ in sub._owned[oid1].streams} == {order_cat, pay_cat}

        await _drain(sub, oid1)
        await _drain(sub, oid2)

        # Order across categories is not promised. The single owning worker only keeps
        # one correlation's events from overlapping, so the test compares sets.
        assert set(pm_processed[oid1]) == {"order:0", "payment:1"}
        assert pm_processed[oid2] == ["order:0"]

        broker.clear()


async def test_process_manager_single_owner_across_instances() -> None:
    domain = _build_domain("PmExcl", 11, with_pm=True)
    with domain.domain_context():
        broker = domain.brokers["default"]
        broker.clear()
        order_cat = Order.meta_.stream_category
        pay_cat = Payment.meta_.stream_category
        oid = "corr-1"
        _pm_publish(broker, order_cat, _pm_order(oid, 0), oid)
        _pm_publish(broker, pay_cat, _pm_payment(oid, 1), oid)

        sub_a = await _make_sub(
            domain, correlated=True, categories=[order_cat, pay_cat]
        )
        sub_b = await _make_sub(
            domain, correlated=True, categories=[order_cat, pay_cat]
        )
        await sub_a._discovery_pass()
        await sub_b._discovery_pass()

        owners = [s for s in (sub_a, sub_b) if oid in s._owned]
        assert len(owners) == 1
        owner = owners[0]
        assert {c for c, _ in owner._owned[oid].streams} == {order_cat, pay_cat}

        lease_key = owner._lease_key(oid)
        for cat in (order_cat, pay_cat):
            with pytest.raises(LeaseLostError):
                broker._read_partition_fenced(
                    f"{cat}:{oid}",
                    owner.consumer_group,
                    "intruder:99",
                    lease_key,
                    "intruder:99",
                )
        broker.clear()


async def test_process_manager_absorbs_late_category_stream() -> None:
    # A payment can arrive after its order, when a PM unit already owns the
    # correlation value. The unit has to add the late category stream.
    # Otherwise nothing reads that stream.
    domain = _build_domain("PmLate", 11, with_pm=True)
    with domain.domain_context():
        broker = domain.brokers["default"]
        broker.clear()
        order_cat = Order.meta_.stream_category
        pay_cat = Payment.meta_.stream_category
        oid = "corr-1"

        _pm_publish(broker, order_cat, _pm_order(oid, 0), oid)
        sub = await _make_sub(domain, correlated=True, categories=[order_cat, pay_cat])
        await sub._discovery_pass()
        assert {c for c, _ in sub._owned[oid].streams} == {order_cat}
        await _drain(sub, oid)
        assert pm_processed[oid] == ["order:0"]

        _pm_publish(broker, pay_cat, _pm_payment(oid, 1), oid)
        await sub._discovery_pass()
        assert [c for c, _ in sub._owned[oid].streams] == [order_cat, pay_cat]
        await _drain(sub, oid)
        assert set(pm_processed[oid]) == {"order:0", "payment:1"}
        broker.clear()


def _pm_order(order_id: str, seq: int) -> OrderPlaced:
    return OrderPlaced(order_id=order_id, client_id="c", seq=seq)


def _pm_payment(order_id: str, seq: int) -> PaymentReceived:
    return PaymentReceived(payment_id=str(uuid4()), order_id=order_id, seq=seq)


def _pm_publish(broker, category: str, event: BaseEvent, corr: str) -> None:
    broker._record_partition(category, corr)
    broker.publish(f"{category}:{corr}", Message.from_domain_object(event).to_dict())


async def test_end_to_end_async_poll_loops(domain: Domain, category: str) -> None:
    for seq in range(3):
        _publish(domain, category, _order_event("A", seq), "A")
        _publish(domain, category, _order_event("B", seq), "B")

    sub_a = await _make_sub(domain, auto_workers=True)
    sub_b = await _make_sub(domain, auto_workers=True)
    task_a = asyncio.get_event_loop().create_task(sub_a.poll())
    task_b = asyncio.get_event_loop().create_task(sub_b.poll())

    async def _done() -> bool:
        return processed["A"] == [0, 1, 2] and processed["B"] == [0, 1, 2]

    for _ in range(100):
        if await _done():
            break
        await asyncio.sleep(0.1)

    sub_a.keep_going = False
    sub_b.keep_going = False
    await sub_a.cleanup()
    await sub_b.cleanup()
    task_a.cancel()
    task_b.cancel()

    assert processed["A"] == [0, 1, 2]
    assert processed["B"] == [0, 1, 2]


# In production the discovery loop and the per-partition workers run as asyncio
# tasks. The tests below await them directly, so the backoff, cancel, fence-out,
# retire-fail and error-handling branches run without timing races.


async def test_initialize_without_broker_raises(domain: Domain, monkeypatch) -> None:
    sub = await _make_sub(domain)
    # Only ``get`` is patched, because the fixture teardown reads
    # ``brokers["default"]``.
    monkeypatch.setattr(sub.engine.domain.brokers, "get", lambda name: None)
    with pytest.raises(RuntimeError):
        await sub.initialize()


async def test_poll_runs_a_pass_then_stops(domain: Domain, monkeypatch) -> None:
    sub = await _make_sub(domain)
    calls: list[int] = []

    async def _once() -> None:
        calls.append(1)
        sub.keep_going = False

    monkeypatch.setattr(sub, "_discovery_pass", _once)
    await sub.poll()
    assert calls == [1]


async def test_discovery_keeps_running_while_draining(
    domain: Domain, monkeypatch
) -> None:
    sub = await _make_sub(domain)
    # The loop renews held leases, so it has to keep running while draining.
    sub.engine.draining = True
    calls: list[int] = []

    async def _once() -> None:
        calls.append(1)
        sub.keep_going = False

    monkeypatch.setattr(sub, "_discovery_pass", _once)
    await sub.poll()
    assert calls == [1]

    sub2 = await _make_sub(domain)
    sub2.engine.shutting_down = True
    calls2: list[int] = []

    async def _never() -> None:
        calls2.append(1)

    monkeypatch.setattr(sub2, "_discovery_pass", _never)
    await sub2.poll()
    assert calls2 == []


async def test_held_lease_is_renewed_while_draining(
    domain: Domain, category: str
) -> None:
    _publish(domain, category, _order_event("A", 0), "A")
    sub = await _make_sub(domain)
    await sub._discovery_pass()
    lease_key = sub._owned["A"].lease_key
    connection = sub.broker.get_connection()
    # Half the lease TTL leaves the lease time to survive until the renewal,
    # and the renewed TTL time to stay above the mark until the assertion.
    shortened_ms = sub.lease_ttl_ms // 2
    connection.pexpire(lease_key, shortened_ms)

    sub.engine.draining = True
    await sub._discovery_pass()

    assert connection.pttl(lease_key) > shortened_ms


async def test_acquire_new_skips_partitions_while_draining(
    domain: Domain, category: str
) -> None:
    _publish(domain, category, _order_event("A", 0), "A")
    sub = await _make_sub(domain)
    await sub._discovery_pass()
    assert "A" in sub._owned
    fence_before = sub._owned["A"].fence_token

    _publish(domain, category, _order_event("B", 0), "B")
    sub.engine.draining = True
    await sub._discovery_pass()

    assert "A" in sub._owned
    assert sub._owned["A"].fence_token == fence_before
    assert "B" not in sub._owned


async def test_acquire_new_releases_a_lease_won_as_draining_began(
    domain: Domain, category: str, monkeypatch
) -> None:
    # Lease acquisition awaits, so a drain can start while it runs. A lease held
    # idle through the drain would block a healthy peer from taking the partition.
    _publish(domain, category, _order_event("A", 0), "A")
    sub = await _make_sub(domain)
    real_acquire = sub.broker._acquire_partition_lease

    def _acquire_then_drain(*args, **kwargs):
        generation = real_acquire(*args, **kwargs)
        # POST /drainz arrives during the acquisition.
        sub.engine.draining = True
        return generation

    monkeypatch.setattr(sub.broker, "_acquire_partition_lease", _acquire_then_drain)
    await sub._discovery_pass()
    assert "A" not in sub._owned

    monkeypatch.undo()
    peer = await _make_sub(domain)
    await peer._discovery_pass()
    assert "A" in peer._owned


async def test_drain_once_stops_before_reading_the_next_stream() -> None:
    # Draining gates each read as well as the gap between passes, so the second
    # message stays for the next process.
    domain = _build_domain("PmDrain", 11, with_pm=True)
    with domain.domain_context():
        broker = domain.brokers["default"]
        broker.clear()
        order_cat = Order.meta_.stream_category
        pay_cat = Payment.meta_.stream_category
        oid = "corr-drain"
        _pm_publish(broker, order_cat, _pm_order(oid, 0), oid)
        _pm_publish(broker, pay_cat, _pm_payment(oid, 1), oid)

        sub = await _make_sub(domain, correlated=True, categories=[order_cat, pay_cat])
        await sub._discovery_pass()
        owned = sub._owned[oid]
        assert len(owned.streams) == 2

        real_process = sub._process_message

        async def _process_then_drain(*args, **kwargs):
            succeeded = await real_process(*args, **kwargs)
            # POST /drainz arrives during the pass.
            sub.engine.draining = True
            return succeeded

        sub._process_message = _process_then_drain
        processed = await sub._drain_once(owned)

        assert processed == 1
        assert len(pm_processed[oid]) == 1

        broker.clear()


async def test_read_head_skips_the_new_read_when_a_drain_lands_between_reads(
    domain: Domain, category: str, monkeypatch
) -> None:
    # ``_read_head`` reads pending messages, then new ones. Here the pending read
    # comes back empty, so no message is in flight. When a drain starts between the
    # two reads, ``_read_head`` skips the ``>`` read. That read would take new work.
    sub = await _make_sub(domain)
    _publish(domain, category, _order_event("A", 0), "A")
    await sub._discovery_pass()
    owned = sub._owned["A"]
    stream = owned.streams[0][1]

    real_read = sub.broker._read_partition_fenced
    reads: list[bool] = []

    def _read_then_drain(*args, new_messages=False, **kwargs):
        reads.append(new_messages)
        messages = real_read(*args, new_messages=new_messages, **kwargs)
        if not new_messages:
            # POST /drainz arrives after the pending read comes back empty.
            sub.engine.draining = True
        return messages

    monkeypatch.setattr(sub.broker, "_read_partition_fenced", _read_then_drain)
    head = await sub._read_head(owned, stream)

    assert head is None
    assert reads == [False]

    monkeypatch.undo()
    sub.engine.draining = False
    assert await sub._read_head(owned, stream) is not None


async def test_poll_breaks_on_cancel(domain: Domain, monkeypatch) -> None:
    sub = await _make_sub(domain)

    async def _cancel() -> None:
        raise asyncio.CancelledError

    monkeypatch.setattr(sub, "_discovery_pass", _cancel)
    # The loop catches CancelledError and stops.
    await sub.poll()


async def test_poll_backs_off_on_error(domain: Domain, monkeypatch) -> None:
    sub = await _make_sub(domain)
    sub.heartbeat_interval = 0
    n = {"i": 0}

    async def _boom() -> None:
        n["i"] += 1
        if n["i"] == 1:
            raise RuntimeError("discovery blew up")
        sub.keep_going = False

    monkeypatch.setattr(asyncio, "sleep", _noop_sleep)
    monkeypatch.setattr(sub, "_discovery_pass", _boom)
    await sub.poll()
    assert n["i"] == 2


async def test_cleanup_cancels_workers_and_releases(
    domain: Domain, category: str
) -> None:
    _publish(domain, category, _order_event("A", 0), "A")
    sub = await _make_sub(domain)
    await sub._discovery_pass()
    owned = sub._owned["A"]
    owned.task = asyncio.get_running_loop().create_task(asyncio.sleep(30))

    await sub.cleanup()
    assert sub._owned == {}
    assert owned.task.cancelling() or owned.task.cancelled()


async def test_discover_units_swallows_broker_error(
    domain: Domain, monkeypatch
) -> None:
    sub = await _make_sub(domain)
    monkeypatch.setattr(sub.broker, "_partition_keys", _raiser(RuntimeError("x")))
    assert sub._discover_units() == {}


async def test_ack_noop_is_counted_and_logged(
    domain: Domain, category: str, monkeypatch
) -> None:
    # The fenced ack removes nothing. This happens when the entry leaves the
    # pending entries list (PEL) while this instance holds the lease. The handled
    # message still counts.
    _publish(domain, category, _order_event("A", 0), "A")
    sub = await _make_sub(domain)
    await sub._discovery_pass()
    owned = sub._owned["A"]
    head = await sub._read_head(owned, f"{category}:A")
    assert head is not None
    physical, identifier, payload = head
    monkeypatch.setattr(sub.broker, "_ack_partition_fenced", lambda *a, **k: False)
    assert (
        await sub._process_message(owned, category, physical, identifier, payload)
        is True
    )


async def test_drop_owned_is_idempotent(domain: Domain) -> None:
    sub = await _make_sub(domain)
    await sub._drop_owned("never-owned")
    assert sub._owned == {}


async def test_renew_drops_lost_lease(domain: Domain, category: str) -> None:
    _publish(domain, category, _order_event("A", 0), "A")
    sub = await _make_sub(domain)
    await sub._discovery_pass()
    owned = sub._owned["A"]
    owned.task = asyncio.get_running_loop().create_task(asyncio.sleep(30))

    domain.brokers["default"].get_connection().delete(owned.lease_key)
    await sub._renew_owned()
    assert "A" not in sub._owned
    assert owned.task.cancelling() or owned.task.cancelled()


async def test_release_lease_swallows_error(
    domain: Domain, category: str, monkeypatch
) -> None:
    _publish(domain, category, _order_event("A", 0), "A")
    sub = await _make_sub(domain)
    await sub._discovery_pass()
    owned = sub._owned["A"]
    monkeypatch.setattr(
        sub.broker, "_release_partition_lease", _raiser(RuntimeError("x"))
    )
    await sub._release_lease(owned)


async def test_run_partition_drains_then_retires(domain: Domain, category: str) -> None:
    for seq in range(2):
        _publish(domain, category, _order_event("A", seq), "A")
    # The fixture sets ``reap_idle_ms`` to 0, so the drained partition retires.
    sub = await _make_sub(domain)
    await sub._discovery_pass()
    await asyncio.wait_for(sub._run_partition(sub._owned["A"]), timeout=5)
    assert processed["A"] == [0, 1]
    assert "A" not in sub._owned


async def test_run_partition_gives_up_when_fenced(
    domain: Domain, category: str
) -> None:
    _publish(domain, category, _order_event("A", 0), "A")
    sub = await _make_sub(domain)
    # Reaping is off, so the partition can leave ``_owned`` only through the
    # fence-out path after a lost lease.
    sub.reap_idle_ms = 10_000_000
    await sub._discovery_pass()
    owned = sub._owned["A"]
    domain.brokers["default"].get_connection().delete(owned.lease_key)
    await asyncio.wait_for(sub._run_partition(owned), timeout=5)
    assert "A" not in sub._owned
    # The fence-out came before handling, so the event never ran.
    assert processed["A"] == []


async def test_run_partition_propagates_cancel(
    domain: Domain, category: str, monkeypatch
) -> None:
    _publish(domain, category, _order_event("A", 0), "A")
    sub = await _make_sub(domain)
    await sub._discovery_pass()
    owned = sub._owned["A"]

    async def _cancel(_owned) -> int:
        raise asyncio.CancelledError

    monkeypatch.setattr(sub, "_drain_once", _cancel)
    with pytest.raises(asyncio.CancelledError):
        await sub._run_partition(owned)


async def test_run_partition_logs_unexpected_error(
    domain: Domain, category: str, monkeypatch
) -> None:
    _publish(domain, category, _order_event("A", 0), "A")
    sub = await _make_sub(domain)
    await sub._discovery_pass()
    owned = sub._owned["A"]

    async def _boom(_owned) -> int:
        raise RuntimeError("drain blew up")

    monkeypatch.setattr(sub, "_drain_once", _boom)
    await asyncio.wait_for(sub._run_partition(owned), timeout=5)
    # A transient worker error gives up ownership, so the lease lapses and another
    # worker can acquire the partition. Otherwise the dead worker would keep the
    # partition, and no live worker could acquire it.
    assert "A" not in sub._owned


async def test_run_partition_resets_idle_when_retire_fails(
    domain: Domain, category: str, monkeypatch
) -> None:
    _publish(domain, category, _order_event("A", 0), "A")
    sub = await _make_sub(domain)
    await sub._discovery_pass()
    owned = sub._owned["A"]
    calls = {"n": 0}

    async def _retire_fail(_owned) -> bool:
        calls["n"] += 1
        sub.keep_going = False
        return False

    monkeypatch.setattr(sub, "_retire", _retire_fail)
    await asyncio.wait_for(sub._run_partition(owned), timeout=5)
    assert calls["n"] == 1


async def test_reclaim_propagates_lease_lost(
    domain: Domain, category: str, monkeypatch
) -> None:
    _publish(domain, category, _order_event("A", 0), "A")
    sub = await _make_sub(domain)
    await sub._discovery_pass()
    owned = sub._owned["A"]
    monkeypatch.setattr(
        sub.broker, "_reclaim_partition_pending", _raiser(LeaseLostError("gone"))
    )
    with pytest.raises(LeaseLostError):
        await sub._reclaim(owned)


async def test_reclaim_propagates_generic_error(
    domain: Domain, category: str, monkeypatch
) -> None:
    # Reclaim is a correctness precondition. A failed reclaim raises into
    # ``_run_partition``, and ``_run_partition`` drops ownership. A swallowed
    # failure would let the worker drain out of order.
    _publish(domain, category, _order_event("A", 0), "A")
    sub = await _make_sub(domain)
    await sub._discovery_pass()
    owned = sub._owned["A"]
    monkeypatch.setattr(
        sub.broker, "_reclaim_partition_pending", _raiser(RuntimeError("x"))
    )
    with pytest.raises(RuntimeError):
        await sub._reclaim(owned)


async def test_deserialize_failure_is_a_processing_failure(
    domain: Domain, category: str
) -> None:
    broker = domain.brokers["default"]
    broker._record_partition(category, "A")
    broker.publish(f"{category}:A", {"not": "a valid message envelope"})
    sub = await _make_sub(domain)
    await sub._discovery_pass()
    owned = sub._owned["A"]

    await sub._drain_once(owned)
    assert owned.retry_counts
    assert broker.dlq_depth(f"{category}:A:dlq") == 0
    pending = broker.get_connection().xpending(f"{category}:A", sub.consumer_group)
    assert pending["pending"] == 1


async def test_drain_once_breaks_when_halted(domain: Domain, category: str) -> None:
    _publish(domain, category, _order_event("A", 0), "A")
    sub = await _make_sub(domain)
    await sub._discovery_pass()
    owned = sub._owned["A"]
    owned.halted = True
    assert await sub._drain_once(owned) == 0


async def test_retire_returns_false_when_reap_blocked(
    domain: Domain, category: str, monkeypatch
) -> None:
    _publish(domain, category, _order_event("A", 0), "A")
    sub = await _make_sub(domain)
    await sub._discovery_pass()
    owned = sub._owned["A"]
    monkeypatch.setattr(sub.broker, "_reap_partition", _raiser(RuntimeError("x")))
    assert await sub._retire(owned) is False
    assert "A" in sub._owned


def _raiser(exc: Exception):
    def _fn(*args, **kwargs):
        raise exc

    return _fn


async def _noop_sleep(*args, **kwargs) -> None:
    return None


def _dedup_in_order(seq: list[int]) -> list[int]:
    """Return the first occurrence of each value, in order.

    A test reads the result as the committed order of an at-least-once run.
    """
    seen: set[int] = set()
    out: list[int] = []
    for value in seq:
        if value not in seen:
            seen.add(value)
            out.append(value)
    return out
