"""Subscription startup runs the broker's blocking calls on a worker thread.

A long claim of idle pending entries or a slow consumer-group call must not
hold the event loop while the other subscriptions and the health server start.
Each test records the thread of every broker call that ``initialize`` makes.
"""

import logging
import threading

import pytest

from protean import handle
from protean.core.aggregate import BaseAggregate
from protean.core.event import BaseEvent
from protean.core.event_handler import BaseEventHandler
from protean.core.subscriber import BaseSubscriber
from protean.fields import Identifier
from protean.server.engine import Engine
from protean.server.subscription.broker_subscription import BrokerSubscription
from protean.server.subscription.stream_subscription import StreamSubscription


class Parcel(BaseAggregate):
    parcel_id = Identifier()


class ParcelSent(BaseEvent):
    parcel_id = Identifier()


class ParcelHandler(BaseEventHandler):
    @handle(ParcelSent)
    def on_sent(self, event: ParcelSent) -> None:
        pass


class ParcelSubscriber(BaseSubscriber):
    def __call__(self, data: dict) -> None:
        pass


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Parcel)
    test_domain.register(ParcelSent, part_of=Parcel)
    test_domain.register(ParcelHandler, part_of=Parcel)
    test_domain.register(ParcelSubscriber, stream="parcels")
    test_domain.init(traverse=False)


BLOCKING_CALLS = ("_create_group", "_reclaim_idle_pending", "_remove_stale_consumers")


def _record_calls(broker, monkeypatch, reclaimed=None):
    """Record ``(name, stream, thread)`` for each blocking broker call.

    ``reclaimed`` maps a stream to the counts its claim returns. Without it,
    each call runs the real broker method.
    """
    calls: list[tuple[str, str, threading.Thread]] = []

    def _recorder(name):
        real = getattr(broker, name)

        def _call(stream, *args):
            calls.append((name, stream, threading.current_thread()))
            if name == "_reclaim_idle_pending" and reclaimed is not None:
                return dict(reclaimed.get(stream, {}))
            return real(stream, *args)

        return _call

    for name in BLOCKING_CALLS:
        monkeypatch.setattr(broker, name, _recorder(name))
    return calls


def _lanes_subscription(test_domain) -> StreamSubscription:
    """Build a lanes-on subscription.

    The engine creates the subscriber's group while it starts, so tests that
    record calls install the recorder after this returns.
    """
    test_domain.config["server"]["priority_lanes"] = {
        "enabled": True,
        "backfill_suffix": "backfill",
    }
    return StreamSubscription(
        engine=Engine(test_domain, test_mode=True),
        stream_category="parcels_stream",
        handler=ParcelHandler,
    )


async def test_stream_subscription_runs_each_call_off_the_loop(
    test_domain, monkeypatch
):
    sub = _lanes_subscription(test_domain)
    calls = _record_calls(test_domain.brokers["default"], monkeypatch)

    await sub.initialize()

    assert calls
    assert {(name, stream) for name, stream, _ in calls} == {
        (name, stream)
        for name in BLOCKING_CALLS
        for stream in (sub.stream_category, sub.backfill_stream)
    }
    loop_thread = threading.current_thread()
    assert all(thread is not loop_thread for _, _, thread in calls)


async def test_stream_subscription_keeps_the_call_order(test_domain, monkeypatch):
    sub = _lanes_subscription(test_domain)
    calls = _record_calls(test_domain.brokers["default"], monkeypatch)

    await sub.initialize()

    assert [(name, stream) for name, stream, _ in calls] == [
        ("_create_group", sub.stream_category),
        ("_reclaim_idle_pending", sub.stream_category),
        ("_remove_stale_consumers", sub.stream_category),
        ("_create_group", sub.backfill_stream),
        ("_reclaim_idle_pending", sub.backfill_stream),
        ("_remove_stale_consumers", sub.backfill_stream),
    ]


async def test_stream_subscription_seeds_claimed_counts_per_stream(
    test_domain, monkeypatch
):
    sub = _lanes_subscription(test_domain)
    _record_calls(
        test_domain.brokers["default"],
        monkeypatch,
        reclaimed={
            "parcels_stream": {"1-0": 2},
            "parcels_stream:backfill": {"1-0": 1},
        },
    )

    await sub.initialize()

    assert sub.retry_counts == {
        "parcels_stream:1-0": 2,
        "parcels_stream:backfill:1-0": 1,
    }


async def test_failed_backfill_group_stops_startup(test_domain, monkeypatch, caplog):
    logger = "protean.server.subscription.stream_subscription"
    caplog.set_level(logging.ERROR, logger=logger)
    broker = test_domain.brokers["default"]
    real_create_group = broker._create_group

    def _create_group(stream, group_name):
        if stream.endswith(":backfill"):
            raise ConnectionError("redis down")
        return real_create_group(stream, group_name)

    monkeypatch.setattr(broker, "_create_group", _create_group)
    sub = _lanes_subscription(test_domain)

    with pytest.raises(ConnectionError, match="redis down"):
        await sub.initialize()

    [message] = [
        r.getMessage()
        for r in caplog.records
        if r.name == logger and r.levelno == logging.ERROR
    ]
    assert message.startswith("Failed to ensure backfill consumer group")


async def test_broker_subscription_claims_off_the_loop(test_domain, monkeypatch):
    broker = test_domain.brokers["default"]
    sub = BrokerSubscription(
        Engine(test_domain, test_mode=True), broker, "parcels", ParcelSubscriber
    )
    # Installed after construction: ``__init__`` creates the group on the
    # caller's thread.
    calls = _record_calls(broker, monkeypatch, reclaimed={"parcels": {"1-0": 3}})

    await sub.initialize()

    [(name, stream, thread)] = calls
    assert (name, stream) == ("_reclaim_idle_pending", "parcels")
    assert thread is not threading.current_thread()
    assert sub.retry_counts == {"1-0": 3}
