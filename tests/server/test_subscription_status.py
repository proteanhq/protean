"""Subscription lag monitoring against real domains.

The core tests use the memory event store, the inline broker and the memory
database. The Redis tests need a live Redis. They set the Redis Streams broker as
the default broker. A ``sequential_by`` handler gives them a partitioned category.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import PropertyMock, patch
from uuid import uuid4

import pytest
import redis

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Event,
    EventHandler,
    ProcessManager,
    Projection,
    Projector,
    Subscriber,
)
from protean.adapters.broker.redis import get_field_value
from protean.cli.recover import _perform_resets, _verdict
from protean.domain import Domain
from protean.fields import auto, field
from protean.port.broker import BrokerCapabilities
from protean.server.engine import Engine
from protean.server.subscription.event_store_subscription import (
    EventStoreSubscription,
    checkpoint_ahead_of_failed_stream,
    reconstruct_unresolved,
)
from protean.server.subscription_status import (
    RecoveryCheckpointStatus,
    SubscriptionStatus,
    collect_recovery_checkpoint_statuses,
    collect_subscription_statuses,
    reset_checkpoint_to_head,
    reset_recovery_checkpoint,
)
from protean.utils import fqn
from protean.utils.eventing import DomainMeta, MessageHeaders, MessageType, Metadata
from protean.utils.mixins import handle
from protean.utils.outbox import Outbox
from tests.shared import REDIS_URI, FrozenClock

STATUS_LOGGER = "protean.server.subscription_status"


class Order(Aggregate):
    client_id: str | None = None


class OrderPlaced(Event, part_of=Order):
    order_id: str = field(identifier=True)
    client_id: str | None = None


class PlaceOrder(Command, part_of=Order):
    order_id: str = field(identifier=True)


class CancelOrder(Command, part_of=Order):
    order_id: str = field(identifier=True)


class Account(Aggregate):
    name: str | None = None


class LedgerAccount(Aggregate, database="ledger"):
    name: str | None = None


class AccountOpened(Event, part_of=Account):
    account_id: str = field(identifier=True)


class OpenAccount(Command, part_of=Account):
    account_id: str = field(identifier=True)


class OrderNotifier(EventHandler, part_of=Order):
    @handle(OrderPlaced)
    def on_placed(self, event: OrderPlaced) -> None:
        pass


class OrderNotifierOnAuditStream(EventHandler, stream_category="audit"):
    @handle(OrderPlaced)
    def on_placed(self, event: OrderPlaced) -> None:
        pass


class OrderNotifierOnOrderStream(EventHandler, stream_category="order"):
    @handle(OrderPlaced)
    def on_placed(self, event: OrderPlaced) -> None:
        pass


class OrderNotifierOfUnresolvedOrder(EventHandler, part_of="Order"):
    @handle(OrderPlaced)
    def on_placed(self, event: OrderPlaced) -> None:
        pass


class OrderMirror(EventHandler, part_of=Order, subscription_type="stream"):
    """Handle placed orders through a broker stream subscription."""

    @handle(OrderPlaced)
    def on_placed(self, event: OrderPlaced) -> None:
        pass


class OrderSequencer(
    EventHandler,
    part_of=Order,
    sequential_by="client_id",
    subscription_type="stream",
):
    """Process each client's placed orders in sequence."""

    @handle(OrderPlaced)
    def on_placed(self, event: OrderPlaced) -> None:
        pass


class AccountWatcher(EventHandler, part_of=Account, subscription_type="stream"):
    @handle(AccountOpened)
    def on_opened(self, event: AccountOpened) -> None:
        pass


class PlaceOrderHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder) -> None:
        pass


class PlaceOrderHandlerWithStreamSubscription(
    CommandHandler, part_of=Order, subscription_type="stream"
):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder) -> None:
        pass


class PlaceOrderHandlerOfUnresolvedOrder(CommandHandler, part_of="Order"):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder) -> None:
        pass


class CancelOrderHandler(CommandHandler, part_of=Order):
    @handle(CancelOrder)
    def cancel(self, command: CancelOrder) -> None:
        pass


class OpenAccountHandler(CommandHandler, part_of=Account, subscription_type="stream"):
    @handle(OpenAccount)
    def open(self, command: OpenAccount) -> None:
        pass


class OrderSummary(Projection):
    order_id: str = auto(identifier=True)


class OrderSummaryProjector(
    Projector,
    projector_for=OrderSummary,
    stream_categories=["test::order", "test::payment"],
):
    @handle(OrderPlaced)
    def on_placed(self, event: OrderPlaced) -> None:
        pass


class OrderSummaryProjectorWithStreamSubscription(
    Projector,
    projector_for=OrderSummary,
    stream_categories=["test::order"],
    subscription_type="stream",
):
    @handle(OrderPlaced)
    def on_placed(self, event: OrderPlaced) -> None:
        pass


class Fulfillment(ProcessManager, stream_categories=["test::order", "test::payment"]):
    order_id: str | None = None

    @handle(OrderPlaced, start=True, correlate="order_id")
    def on_placed(self, event: OrderPlaced) -> None:
        pass


class FulfillmentWithStreamSubscription(
    ProcessManager, stream_categories=["test::order"], subscription_type="stream"
):
    order_id: str | None = None

    @handle(OrderPlaced, start=True, correlate="order_id")
    def on_placed(self, event: OrderPlaced) -> None:
        pass


class PartnerFeed(Subscriber, stream="partner-feed", broker="default"):
    def __call__(self, payload: dict) -> None:
        pass


class PartnerFeedOnPartnerBroker(Subscriber, stream="partner-feed", broker="partner"):
    def __call__(self, payload: dict) -> None:
        pass


_built_domains: list[Domain] = []


def _new_domain(**kwargs: Any) -> Domain:
    """Return a new domain that ``_close_built_domains`` closes after the test."""
    domain = Domain(**kwargs)
    _built_domains.append(domain)
    return domain


def _run_streams_in_process(domain: Domain) -> None:
    """Accept stream handlers with no outbox, so no outbox processor gets a status."""
    domain.config["outbox"]["enabled"] = False
    domain.config["event_processing"] = "sync"
    domain.config["command_processing"] = "sync"


@pytest.fixture(autouse=True)
def _close_built_domains() -> Iterator[None]:
    """Close each domain a test left open, so the next test can register its classes."""
    yield
    while _built_domains:
        domain = _built_domains.pop()
        if not domain._closed:
            domain.close()


def _statuses(domain: Domain) -> dict[str, SubscriptionStatus]:
    return {status.name: status for status in collect_subscription_statuses(domain)}


def _register_order(domain: Domain) -> str:
    domain.register(Order)
    domain.register(OrderPlaced)
    return Order.meta_.stream_category


def _write_events(store, stream_category: str, count: int) -> None:
    with_metadata = {"headers": {"id": str(uuid4()), "type": "OrderPlaced"}}
    for n in range(count):
        store.write_message(
            f"{stream_category}-1", "OrderPlaced", {"n": n}, with_metadata
        )


def _write_checkpoint(store, position_stream: str, position: int) -> None:
    """Write the ``Read`` record a live subscription writes."""
    store.write_message(position_stream, "Read", {"position": position})


class TestSubscriptionStatusDataclass:
    def test_to_dict_returns_all_fields(self):
        status = SubscriptionStatus(
            name="handler-1",
            handler_name="OrderProjector",
            subscription_type="event_store",
            stream_category="order",
            lag=5,
            pending=0,
            current_position="10",
            head_position="15",
            status="lagging",
            consumer_count=0,
            dlq_depth=0,
        )
        d = status.to_dict()
        assert d["name"] == "handler-1"
        assert d["handler_name"] == "OrderProjector"
        assert d["subscription_type"] == "event_store"
        assert d["stream_category"] == "order"
        assert d["lag"] == 5
        assert d["pending"] == 0
        assert d["current_position"] == "10"
        assert d["head_position"] == "15"
        assert d["status"] == "lagging"
        assert d["consumer_count"] == 0
        assert d["dlq_depth"] == 0
        assert "last_updated" in d
        assert d["last_updated"] is None
        assert "lag_seconds" in d
        assert d["lag_seconds"] is None

    def test_to_dict_with_none_lag(self):
        status = SubscriptionStatus(
            name="handler-1",
            handler_name="Handler",
            subscription_type="stream",
            stream_category="test",
            lag=None,
            pending=0,
            current_position=None,
            head_position=None,
            status="unknown",
            consumer_count=0,
            dlq_depth=0,
        )
        d = status.to_dict()
        assert d["lag"] is None
        assert d["status"] == "unknown"


class TestDiscovery:
    def test_empty_domain_reports_nothing(self, test_domain):
        test_domain.init(traverse=False)
        assert collect_subscription_statuses(test_domain) == []

    def test_event_handler_is_read_from_the_event_store(self, test_domain):
        category = _register_order(test_domain)
        test_domain.register(OrderNotifier)
        test_domain.init(traverse=False)

        status = _statuses(test_domain)[fqn(OrderNotifier)]

        assert status.handler_name == "OrderNotifier"
        assert status.subscription_type == "event_store"
        assert status.stream_category == category
        assert status.position_stream == f"position-{fqn(OrderNotifier)}-{category}"

    def test_explicit_stream_category_wins(self, test_domain):
        _register_order(test_domain)
        test_domain.register(OrderNotifierOnAuditStream)
        test_domain.init(traverse=False)

        status = _statuses(test_domain)[fqn(OrderNotifierOnAuditStream)]

        assert status.stream_category == "test::audit"
        assert (
            status.position_stream
            == f"position-{fqn(OrderNotifierOnAuditStream)}-test::audit"
        )

    def test_stream_handler_without_a_redis_broker_is_unknown(self, test_domain):
        # The inline broker has no Redis client to read the stream with.
        category = _register_order(test_domain)
        test_domain.register(OrderMirror)
        _run_streams_in_process(test_domain)
        test_domain.init(traverse=False)

        status = _statuses(test_domain)[fqn(OrderMirror)]

        assert status.subscription_type == "stream"
        assert status.stream_category == category
        assert status.status == "unknown"
        assert status.lag is None
        assert status.position_stream is None

    def test_stream_dlq_depth_is_read_without_a_redis_broker(self, test_domain):
        category = _register_order(test_domain)
        test_domain.register(OrderMirror)
        _run_streams_in_process(test_domain)
        test_domain.init(traverse=False)
        test_domain.config["server"]["priority_lanes"] = {"enabled": True}
        broker = test_domain.brokers["default"]
        broker.publish(f"{category}:dlq", {"n": 1})
        broker.publish(f"{category}:backfill:dlq", {"n": 2})

        status = _statuses(test_domain)[fqn(OrderMirror)]

        assert status.status == "unknown"
        assert status.dlq_depth == 2

    def test_stream_dlq_depth_is_kept_when_a_later_read_fails(self, test_domain):
        category = _register_order(test_domain)
        test_domain.register(OrderMirror)
        _run_streams_in_process(test_domain)
        test_domain.init(traverse=False)
        broker = test_domain.brokers["default"]
        broker.publish(f"{category}:dlq", {"n": 1})

        with patch.object(broker, "get_connection", side_effect=RuntimeError("down")):
            status = _statuses(test_domain)[fqn(OrderMirror)]

        assert status.status == "unknown"
        assert status.dlq_depth == 1

    def test_sequential_by_on_a_non_partitioning_broker_reads_the_base_stream(
        self, test_domain
    ):
        category = _register_order(test_domain)
        test_domain.register(OrderSequencer)
        _run_streams_in_process(test_domain)
        test_domain.init(traverse=False)

        status = _statuses(test_domain)[fqn(OrderSequencer)]

        assert status.stream_category == category
        assert status.current_position is None
        assert status.status == "unknown"

    def test_a_partitioning_broker_without_a_redis_client_is_unknown(self, test_domain):
        # The status reads partitions through a Redis client.
        category = _register_order(test_domain)
        test_domain.register(OrderSequencer)
        _run_streams_in_process(test_domain)
        test_domain.init(traverse=False)
        broker = test_domain.brokers["default"]
        partitioning = broker.capabilities | BrokerCapabilities.STREAM_PARTITIONING

        with patch.object(
            type(broker._adapter),
            "capabilities",
            new_callable=PropertyMock,
            return_value=partitioning,
        ):
            status = _statuses(test_domain)[fqn(OrderSequencer)]

        assert status.stream_category == category
        assert status.subscription_type == "stream"
        assert status.lag is None
        assert status.head_position is None
        assert status.status == "unknown"

    def test_command_handlers_on_one_stream_share_one_dispatcher(self, test_domain):
        # The Engine runs one dispatcher per command stream. The status reads the
        # checkpoint of that dispatcher.
        _register_order(test_domain)
        test_domain.register(PlaceOrder)
        test_domain.register(CancelOrder)
        test_domain.register(PlaceOrderHandler)
        test_domain.register(CancelOrderHandler)
        test_domain.init(traverse=False)
        command_stream = f"{Order.meta_.stream_category}:command"

        statuses = collect_subscription_statuses(test_domain)

        assert [s.name for s in statuses] == [f"commands:{command_stream}"]
        assert statuses[0].handler_name == "PlaceOrderHandler"
        assert statuses[0].subscription_type == "event_store"
        assert statuses[0].stream_category == command_stream
        assert statuses[0].position_stream == (
            f"position-protean.server.engine.Commands:{command_stream}-{command_stream}"
        )

    def test_stream_command_handler_is_read_from_the_broker(self, test_domain):
        _register_order(test_domain)
        test_domain.register(PlaceOrder)
        test_domain.register(PlaceOrderHandlerWithStreamSubscription)
        _run_streams_in_process(test_domain)
        test_domain.init(traverse=False)
        command_stream = f"{Order.meta_.stream_category}:command"

        status = _statuses(test_domain)[f"commands:{command_stream}"]

        assert status.subscription_type == "stream"
        assert status.status == "unknown"

    def test_projector_reports_one_row_per_stream_category(self, test_domain):
        category = _register_order(test_domain)
        test_domain.register(OrderSummary)
        test_domain.register(OrderSummaryProjector)
        test_domain.init(traverse=False)
        name = fqn(OrderSummaryProjector)

        statuses = collect_subscription_statuses(test_domain)

        assert [(s.name, s.subscription_type, s.stream_category) for s in statuses] == [
            (f"{name}-{category}", "event_store", category),
            (f"{name}-test::payment", "event_store", "test::payment"),
        ]

    def test_stream_projector_is_read_from_the_broker(self, test_domain):
        category = _register_order(test_domain)
        test_domain.register(OrderSummary)
        test_domain.register(OrderSummaryProjectorWithStreamSubscription)
        _run_streams_in_process(test_domain)
        test_domain.init(traverse=False)
        name = fqn(OrderSummaryProjectorWithStreamSubscription)

        status = _statuses(test_domain)[f"{name}-{category}"]

        assert status.subscription_type == "stream"
        assert status.status == "unknown"

    def test_process_manager_reports_one_row_per_stream_category(self, test_domain):
        category = _register_order(test_domain)
        test_domain.register(Fulfillment)
        test_domain.init(traverse=False)
        name = fqn(Fulfillment)

        statuses = collect_subscription_statuses(test_domain)

        assert [(s.name, s.subscription_type, s.stream_category) for s in statuses] == [
            (f"{name}-{category}", "event_store", category),
            (f"{name}-test::payment", "event_store", "test::payment"),
        ]

    def test_stream_process_manager_is_read_from_the_broker(self, test_domain):
        category = _register_order(test_domain)
        test_domain.register(FulfillmentWithStreamSubscription)
        _run_streams_in_process(test_domain)
        test_domain.init(traverse=False)
        name = fqn(FulfillmentWithStreamSubscription)

        status = _statuses(test_domain)[f"{name}-{category}"]

        assert status.subscription_type == "stream"
        assert status.status == "unknown"

    @pytest.mark.no_test_domain
    def test_handlers_with_no_stream_category_are_left_out(self, caplog):
        """``part_of="Order"`` never resolves to an aggregate here, so the handler has no stream to read."""
        domain = _new_domain(name="Unresolved")
        try:
            domain.register(OrderNotifierOfUnresolvedOrder)
            domain.register(PlaceOrderHandlerOfUnresolvedOrder)

            with caplog.at_level(logging.DEBUG, logger=STATUS_LOGGER):
                result = collect_subscription_statuses(domain)

            assert result == []
            skipped = [
                r for r in caplog.records if "out of the subscription" in r.message
            ]
            assert [r.getMessage() for r in skipped] == [
                f"Leaving {fqn(OrderNotifierOfUnresolvedOrder)} out of the subscription status",
                f"Leaving {fqn(PlaceOrderHandlerOfUnresolvedOrder)} out of the subscription status",
            ]
            assert [r.levelno for r in skipped] == [logging.DEBUG, logging.DEBUG]
            assert [type(r.exc_info[1]) for r in skipped] == [ValueError, ValueError]
        finally:
            domain.close()


class TestEventStoreStatus:
    @pytest.fixture(autouse=True)
    def register(self, test_domain):
        self.category = _register_order(test_domain)
        test_domain.register(OrderNotifier)
        test_domain.init(traverse=False)
        self.store = test_domain.event_store._adapter
        self.position_stream = f"position-{fqn(OrderNotifier)}-{self.category}"

    def test_lag_is_head_minus_checkpoint(self, test_domain):
        test_domain.clock = FrozenClock(datetime(2026, 1, 1, 12, 0, tzinfo=UTC))
        _write_events(self.store, self.category, 5)
        _write_checkpoint(self.store, self.position_stream, 2)
        test_domain.clock.advance(timedelta(seconds=30))

        status = _statuses(test_domain)[fqn(OrderNotifier)]

        assert status.current_position == "2"
        assert status.head_position == "5"
        assert status.lag == 3
        assert status.status == "lagging"
        assert status.last_updated == "2026-01-01T12:00:00+00:00"
        assert status.lag_seconds == 30.0

    def test_caught_up_is_ok_with_zero_seconds(self, test_domain):
        test_domain.clock = FrozenClock(datetime(2026, 1, 1, 12, 0, tzinfo=UTC))
        _write_events(self.store, self.category, 3)
        _write_checkpoint(self.store, self.position_stream, 3)
        test_domain.clock.advance(timedelta(seconds=30))

        status = _statuses(test_domain)[fqn(OrderNotifier)]

        assert status.lag == 0
        assert status.status == "ok"
        assert status.lag_seconds == 0.0

    def test_clock_behind_the_checkpoint_clamps_seconds_to_zero(self, test_domain):
        test_domain.clock = FrozenClock(datetime(2026, 1, 1, 12, 0, tzinfo=UTC))
        _write_events(self.store, self.category, 3)
        _write_checkpoint(self.store, self.position_stream, 1)
        test_domain.clock = FrozenClock(datetime(2026, 1, 1, 11, 59, 57, tzinfo=UTC))

        status = _statuses(test_domain)[fqn(OrderNotifier)]

        assert status.lag == 2
        assert status.lag_seconds == 0.0

    def test_checkpoint_past_the_head_is_zero_lag(self, test_domain):
        # ``protean recover --reset-beyond-head`` repairs a checkpoint past the head.
        _write_events(self.store, self.category, 3)
        _write_checkpoint(self.store, self.position_stream, 10)

        status = _statuses(test_domain)[fqn(OrderNotifier)]

        assert status.current_position == "10"
        assert status.head_position == "3"
        assert status.lag == 0
        assert status.status == "ok"

    def test_no_checkpoint_counts_the_whole_stream_with_no_seconds(self, test_domain):
        # A subscription with no checkpoint counts its lag from position -1. It has no
        # write time, so ``lag_seconds`` is None.
        _write_events(self.store, self.category, 3)

        status = _statuses(test_domain)[fqn(OrderNotifier)]

        assert status.current_position == "-1"
        assert status.head_position == "3"
        assert status.lag == 4
        assert status.last_updated is None
        assert status.lag_seconds is None

    def test_empty_stream_is_unknown(self, test_domain):
        status = _statuses(test_domain)[fqn(OrderNotifier)]

        assert status.head_position == "-1"
        assert status.lag is None
        assert status.status == "unknown"
        assert status.lag_seconds is None

    def test_store_read_failure_is_unknown_and_keeps_recovery_streams(
        self, test_domain
    ):
        with patch.object(
            self.store,
            "get_last_stream_message",
            side_effect=RuntimeError("store down"),
        ):
            status = _statuses(test_domain)[fqn(OrderNotifier)]

        assert status.status == "unknown"
        assert status.lag is None
        assert status.recovery_checkpoint_stream == (
            f"recovery-checkpoint-{fqn(OrderNotifier)}-{self.category}"
        )
        assert status.failed_positions_stream == (
            f"failed-{fqn(OrderNotifier)}-{self.category}"
        )

    def test_reset_targets_the_stream_the_subscription_reads(self, test_domain):
        """A reset must write to the checkpoint stream of a live ``EventStoreSubscription``.

        The status and the subscription each build the ``position-...`` name. If the two
        names differ, a reset writes to a stream the engine never reads.
        """
        engine = Engine(test_domain, test_mode=True)
        subscription = EventStoreSubscription(engine, self.category, OrderNotifier)

        status = _statuses(test_domain)[fqn(OrderNotifier)]

        assert status.position_stream == subscription.subscriber_stream_name


@pytest.mark.no_test_domain
def test_event_store_status_is_unknown_when_the_domain_has_no_store():
    # ``protean recover`` scans the recovery streams, so the status names them even
    # with no store.
    domain = _new_domain(name="NoStore")
    domain.register(OrderNotifierOnOrderStream)

    status = _statuses(domain)[fqn(OrderNotifierOnOrderStream)]

    assert status.status == "unknown"
    assert status.subscription_type == "event_store"
    assert status.position_stream is None
    assert status.recovery_checkpoint_stream == (
        f"recovery-checkpoint-{fqn(OrderNotifierOnOrderStream)}-nostore::order"
    )
    assert status.failed_positions_stream == (
        f"failed-{fqn(OrderNotifierOnOrderStream)}-nostore::order"
    )


class TestBrokerStatusWithoutRedis:
    @pytest.fixture(autouse=True)
    def register(self, test_domain):
        test_domain.register(PartnerFeed)
        test_domain.init(traverse=False)
        self.broker = test_domain.brokers["default"]

    def test_counts_come_from_broker_consumer_groups(self, test_domain):
        # The inline broker counts a delivered, unacknowledged message as pending for
        # the group.
        self.broker.publish("partner-feed", {"n": 1})
        self.broker.get_next("partner-feed", fqn(PartnerFeed))
        group = self.broker._consumer_groups()[fqn(PartnerFeed)]

        status = _statuses(test_domain)[fqn(PartnerFeed)]

        assert status.subscription_type == "broker"
        assert status.stream_category == "partner-feed"
        assert status.lag == 1
        assert status.pending == 1
        assert status.consumer_count == group["consumer_count"]
        assert status.status == "lagging"
        assert status.head_position is None

    def test_pending_reported_by_broker_consumer_groups_is_lagging(self, test_domain):
        reply = {
            fqn(PartnerFeed): {
                "name": fqn(PartnerFeed),
                "pending": 2,
                "consumer_count": 1,
            }
        }

        with patch.object(self.broker, "_consumer_groups", return_value=reply):
            status = _statuses(test_domain)[fqn(PartnerFeed)]

        assert status.lag == 2
        assert status.pending == 2
        assert status.consumer_count == 1
        assert status.status == "lagging"

    def test_counts_a_broker_leaves_out_are_zero(self, test_domain):
        # A third-party adapter can omit ``pending`` and report ``consumer_count`` as None.
        reply = {fqn(PartnerFeed): {"name": fqn(PartnerFeed), "consumer_count": None}}

        with patch.object(self.broker, "_consumer_groups", return_value=reply):
            status = _statuses(test_domain)[fqn(PartnerFeed)]

        assert status.status == "ok"
        assert status.lag == 0
        assert status.pending == 0
        assert status.consumer_count == 0

    def test_consumer_groups_failure_is_unknown(self, test_domain):
        self.broker.publish("partner-feed:dlq", {"n": 1})

        with patch.object(
            self.broker, "_consumer_groups", side_effect=RuntimeError("down")
        ):
            status = _statuses(test_domain)[fqn(PartnerFeed)]

        assert status.subscription_type == "broker"
        assert status.status == "unknown"
        assert status.lag is None
        assert status.dlq_depth == 1

    def test_dlq_depth_is_the_length_of_the_dlq_stream(self, test_domain):
        assert _statuses(test_domain)[fqn(PartnerFeed)].dlq_depth == 0

        self.broker.publish("partner-feed:dlq", {"n": 1})
        self.broker.publish("partner-feed:dlq", {"n": 2})

        assert _statuses(test_domain)[fqn(PartnerFeed)].dlq_depth == 2

    def test_dlq_depth_leaves_out_a_backfill_dlq(self, test_domain):
        # A subscriber has no backfill lane.
        test_domain.config["server"]["priority_lanes"] = {"enabled": True}
        self.broker.publish("partner-feed:backfill:dlq", {"n": 1})

        assert _statuses(test_domain)[fqn(PartnerFeed)].dlq_depth == 0

    def test_dlq_depth_is_zero_on_a_broker_without_dead_letter_queues(
        self, test_domain, caplog
    ):
        self.broker.publish("partner-feed:dlq", {"n": 1})

        with (
            patch.object(
                type(self.broker._adapter),
                "capabilities",
                new_callable=PropertyMock,
                return_value=BrokerCapabilities.RELIABLE_MESSAGING,
            ),
            caplog.at_level(logging.WARNING),
        ):
            status = _statuses(test_domain)[fqn(PartnerFeed)]

        assert status.status == "ok"
        assert status.dlq_depth == 0
        assert "does not support DLQ management" not in caplog.text

    def test_dlq_depth_that_cannot_be_read_is_zero(self, test_domain, caplog):
        error = RuntimeError("down")

        with (
            patch.object(self.broker, "dlq_depth", side_effect=error),
            caplog.at_level(logging.DEBUG, logger=STATUS_LOGGER),
        ):
            status = _statuses(test_domain)[fqn(PartnerFeed)]

        assert status.status == "ok"
        assert status.dlq_depth == 0
        assert f"Could not read depth of partner-feed:dlq: {error!r}" in caplog.messages


@pytest.mark.no_test_domain
def test_subscriber_dlq_depth_is_read_from_the_subscribers_own_broker():
    domain = _new_domain(name="TwoBrokers")
    domain.config["brokers"]["partner"] = {"provider": "inline"}
    domain._initialize()
    domain.register(PartnerFeed)
    domain.register(PartnerFeedOnPartnerBroker)
    domain.init(traverse=False)
    with domain.domain_context():
        domain.brokers["default"].publish("partner-feed:dlq", {"n": 1})
        for n in range(2):
            domain.brokers["partner"].publish("partner-feed:dlq", {"n": n})

        statuses = _statuses(domain)

    assert statuses[fqn(PartnerFeed)].dlq_depth == 1
    assert statuses[fqn(PartnerFeedOnPartnerBroker)].dlq_depth == 2


def test_stream_status_is_unknown_when_the_domain_has_no_default_broker(test_domain):
    _register_order(test_domain)
    test_domain.register(OrderMirror)
    _run_streams_in_process(test_domain)
    test_domain.init(traverse=False)

    with patch.object(type(test_domain.brokers), "get", return_value=None):
        status = _statuses(test_domain)[fqn(OrderMirror)]

    assert status.subscription_type == "stream"
    assert status.status == "unknown"
    assert status.dlq_depth == 0


@pytest.mark.no_test_domain
def test_broker_subscriber_on_an_unconfigured_broker_is_unknown():
    domain = _new_domain(name="NoBroker")
    domain.register(PartnerFeedOnPartnerBroker)

    status = _statuses(domain)[fqn(PartnerFeedOnPartnerBroker)]

    assert status.subscription_type == "broker"
    assert status.stream_category == "partner-feed"
    assert status.status == "unknown"


def _outbox_domain(*, external_brokers: list[str] | None = None) -> Domain:
    domain = _new_domain(name="OutboxStatus")
    domain.config["server"] = {"default_subscription_type": "stream"}
    domain.config["databases"]["unmanaged"] = {"provider": "memory", "managed": False}
    domain.config["outbox"] = {
        "enabled": True,
        "broker": "default",
        "external_brokers": external_brokers or [],
    }
    for broker_name in external_brokers or []:
        domain.config["brokers"][broker_name] = {"provider": "inline"}
    domain._initialize()
    _register_order(domain)
    return domain


def _add_outbox_rows(domain: Domain, provider: str, rows: list[tuple[str, str]]):
    """Add one outbox row per ``(status, target_broker)`` pair."""
    metadata = Metadata(
        headers=MessageHeaders(
            id="status-test", type="OrderPlaced", time=datetime.now(UTC), stream="s"
        ),
        domain=DomainMeta(
            fqn="tests.OrderPlaced",
            kind="event",
            origin_stream="order-1",
            version="1.0",
            sequence_id="1",
        ),
    )
    repo = domain._get_outbox_repo(provider)
    for n, (row_status, target_broker) in enumerate(rows):
        row = Outbox.create_message(
            message_id=f"{provider}-{n}",
            stream_name="order-1",
            message_type="OrderPlaced",
            data={},
            metadata=metadata,
            target_broker=target_broker,
        )
        row.status = row_status
        repo.add(row)


@pytest.mark.no_test_domain
class TestOutboxStatus:
    def test_no_outbox_means_no_rows(self, test_domain):
        domain = _new_domain(name="NoOutbox")
        domain._initialize()
        _register_order(domain)
        domain.init(traverse=False)

        assert collect_subscription_statuses(domain) == []

    def test_one_row_per_provider_an_aggregate_uses(self):
        """No aggregate uses the memory provider. The unmanaged provider runs no processor."""
        domain = _outbox_domain()
        domain.init(traverse=False)
        with domain.domain_context():
            _add_outbox_rows(
                domain,
                "default",
                [
                    ("pending", "default"),
                    ("pending", "default"),
                    ("processing", "default"),
                    ("failed", "default"),
                    ("abandoned", "default"),
                    ("published", "default"),
                ],
            )

        statuses = collect_subscription_statuses(domain)

        assert [s.name for s in statuses] == ["outbox-processor-default-to-default"]
        status = statuses[0]
        assert status.handler_name == "OutboxProcessor"
        assert status.subscription_type == "outbox"
        assert status.stream_category == "default → default"
        assert status.lag == 3
        assert status.pending == 2
        assert status.dlq_depth == 2
        assert status.status == "lagging"

    def test_drained_outbox_is_ok(self):
        domain = _outbox_domain()
        domain.init(traverse=False)
        with domain.domain_context():
            _add_outbox_rows(domain, "default", [("published", "default")])

        [status] = collect_subscription_statuses(domain)

        assert status.lag == 0
        assert status.status == "ok"

    def test_every_provider_an_aggregate_uses_gets_a_row(self):
        domain = _outbox_domain(external_brokers=["partner"])
        domain.config["databases"]["ledger"] = {"provider": "memory"}
        domain._initialize()
        _register_order(domain)
        domain.register(LedgerAccount)
        domain.init(traverse=False)

        names = [s.name for s in collect_subscription_statuses(domain)]

        assert names == [
            "outbox-processor-default-to-default",
            "outbox-processor-ledger-to-default",
            "outbox-processor-default-to-partner-external",
            "outbox-processor-ledger-to-partner-external",
        ]

    def test_each_processor_counts_only_rows_for_its_broker(self):
        domain = _outbox_domain(external_brokers=["partner", "analytics"])
        domain.init(traverse=False)
        with domain.domain_context():
            _add_outbox_rows(
                domain,
                "default",
                [
                    ("pending", "default"),
                    ("pending", "partner"),
                    ("pending", "partner"),
                    ("failed", "partner"),
                ],
            )

        statuses = collect_subscription_statuses(domain)

        assert [(s.name, s.stream_category, s.lag, s.dlq_depth) for s in statuses] == [
            (
                "outbox-processor-default-to-default",
                "default → default",
                1,
                0,
            ),
            (
                "outbox-processor-default-to-partner-external",
                "default → partner (external)",
                2,
                1,
            ),
            (
                "outbox-processor-default-to-analytics-external",
                "default → analytics (external)",
                0,
                0,
            ),
        ]

    def test_without_external_brokers_every_row_is_counted(self):
        """The single processor owns every row, whatever its target broker."""
        domain = _outbox_domain()
        domain.init(traverse=False)
        with domain.domain_context():
            _add_outbox_rows(
                domain, "default", [("pending", "default"), ("pending", "partner")]
            )

        [status] = collect_subscription_statuses(domain)

        assert status.lag == 2

    def test_count_failure_is_unknown(self):
        domain = _outbox_domain()
        domain.init(traverse=False)
        with domain.domain_context():
            repo = domain._get_outbox_repo("default")

        with patch.object(repo, "count_by_status", side_effect=RuntimeError("db")):
            [status] = collect_subscription_statuses(domain)

        assert status.name == "outbox-processor-default-to-default"
        assert status.status == "unknown"
        assert status.lag is None


def _redis_domain() -> Domain:
    domain = _new_domain(name="StatusRedis")
    domain.config["brokers"]["default"] = {
        "provider": "redis",
        "URI": f"{REDIS_URI}/13",
    }
    _run_streams_in_process(domain)
    domain._initialize()
    _register_order(domain)
    domain.register(Account)
    domain.register(AccountOpened)
    domain.register(OpenAccount)
    domain.register(OrderSequencer)
    domain.register(AccountWatcher)
    domain.register(OpenAccountHandler)
    domain.register(PartnerFeed)
    domain.init(traverse=False)
    return domain


@pytest.fixture
def redis_domain():
    domain = _redis_domain()
    with domain.domain_context():
        domain.brokers["default"].clear()
        yield domain
        domain.brokers["default"].clear()


def _raise_on(real, stream: str, exc: Exception):
    def side_effect(name, *args, **kwargs):
        if name == stream:
            raise exc
        return real(name, *args, **kwargs)

    return side_effect


def _lose_native_lag(broker, stream: str, group: str) -> None:
    """Publish four entries, read the first as ``group``, then delete the third.

    Redis 7 cannot compute a lag across a deleted entry, so ``XINFO GROUPS``
    reports ``lag`` as nil. Two entries are left after the last-delivered id.
    """
    for n in range(4):
        broker.publish(stream, {"n": n})
    broker.get_next(stream, group)
    third_id = broker.get_connection().xrange(stream)[2][0]
    broker.get_connection().xdel(stream, third_id)
    [info] = [
        g
        for g in broker.get_connection().xinfo_groups(stream)
        if g["name"] == group.encode()
    ]
    assert info["lag"] is None


def _messages_about(caplog, *streams: str) -> list[str]:
    """Return the status log lines that name one of ``streams`` exactly.

    Every other subscription in the domain logs about its own stream in the same call.
    """
    patterns = [re.compile(rf" {re.escape(stream)}(: |$)") for stream in streams]
    return [
        r.getMessage()
        for r in caplog.records
        if r.name == STATUS_LOGGER
        and any(pattern.search(r.getMessage()) for pattern in patterns)
    ]


@pytest.mark.redis
@pytest.mark.no_test_domain
class TestRedisStreamStatus:
    @pytest.fixture(autouse=True)
    def setup(self, redis_domain):
        self.domain = redis_domain
        self.broker = redis_domain.brokers["default"]
        self.redis = self.broker.get_connection()
        self.stream = Account.meta_.stream_category
        self.group = fqn(AccountWatcher)

    def _status(self) -> SubscriptionStatus:
        return _statuses(self.domain)[self.group]

    def test_lag_pending_and_consumers_come_from_the_group(self, caplog):
        for n in range(4):
            self.broker.publish(self.stream, {"n": n})
        first_id, _ = self.broker.get_next(self.stream, self.group)

        with caplog.at_level(logging.DEBUG, logger=STATUS_LOGGER):
            status = self._status()

        assert status.subscription_type == "stream"
        assert status.stream_category == self.stream
        assert status.lag == 3
        assert status.pending == 1
        assert status.consumer_count == 1
        assert status.head_position == "4"
        assert status.current_position == first_id
        assert status.status == "lagging"
        assert _messages_about(caplog, self.stream) == []

    def test_caught_up_group_is_ok(self):
        self.broker.publish(self.stream, {"n": 1})
        self.redis.xgroup_create(self.stream, self.group, id="$")

        status = self._status()

        assert status.lag == 0
        assert status.pending == 0
        assert status.status == "ok"

    def test_stream_without_the_group_is_unknown(self):
        """With no consumer group there is no reading, and a lag of 0 would show a caught-up subscription."""
        self.broker.publish(self.stream, {"n": 1})

        status = self._status()

        assert status.head_position == "1"
        assert status.current_position is None
        assert status.lag is None
        assert status.pending == 0
        assert status.status == "unknown"

    def test_another_group_on_the_stream_is_ignored(self):
        self.broker.publish(self.stream, {"n": 1})
        self.broker.publish(self.stream, {"n": 2})
        self.broker.get_next(self.stream, "someone-else")
        self.redis.xgroup_create(self.stream, self.group, id="$")

        status = self._status()

        assert status.lag == 0
        assert status.pending == 0
        assert status.consumer_count == 0

    def test_dlq_depth_is_the_length_of_the_dlq_stream(self):
        self.broker.publish(self.stream, {"n": 1})
        self.redis.xgroup_create(self.stream, self.group, id="$")
        self.redis.xadd(f"{self.stream}:dlq", {"n": 1})
        self.redis.xadd(f"{self.stream}:dlq", {"n": 2})

        assert self._status().dlq_depth == 2

    def test_dlq_depth_adds_the_backfill_dlq_when_lanes_are_on(self):
        self.redis.xadd(f"{self.stream}:dlq", {"n": 1})
        self.redis.xadd(f"{self.stream}:bulk:dlq", {"n": 2})
        self.redis.xadd(f"{self.stream}:bulk:dlq", {"n": 3})
        lanes = {"enabled": False, "backfill_suffix": "bulk"}
        self.domain.config["server"]["priority_lanes"] = lanes

        assert self._status().dlq_depth == 1

        lanes["enabled"] = True

        assert self._status().dlq_depth == 3

    def test_an_unreadable_dlq_stream_leaves_the_other_one_counted(self, caplog):
        self.redis.set(f"{self.stream}:dlq", "not a stream")
        self.redis.xadd(f"{self.stream}:backfill:dlq", {"n": 1})
        self.domain.config["server"]["priority_lanes"] = {"enabled": True}

        with caplog.at_level(logging.DEBUG, logger=STATUS_LOGGER):
            status = self._status()

        assert status.dlq_depth == 1
        [message] = _messages_about(caplog, f"{self.stream}:dlq")
        assert message.startswith(f"Could not read depth of {self.stream}:dlq: ")

    def test_command_dispatcher_group_is_read(self):
        command_stream = f"{self.stream}:command"
        dispatcher = f"protean.server.engine.Commands:{command_stream}"
        self.broker.publish(command_stream, {"n": 1})
        self.broker.publish(command_stream, {"n": 2})
        self.broker.get_next(command_stream, dispatcher)

        status = _statuses(self.domain)[f"commands:{command_stream}"]

        assert status.handler_name == "OpenAccountHandler"
        assert status.lag == 1
        assert status.pending == 1
        assert status.consumer_count == 1

    def test_unreadable_lengths_show_zero_and_are_logged(self, caplog):
        self.broker.publish(self.stream, {"n": 1})
        self.redis.xgroup_create(self.stream, self.group, id="$")
        error = redis.ConnectionError("length gone")

        with (
            patch.object(self.redis, "xlen", side_effect=error),
            caplog.at_level(logging.DEBUG, logger=STATUS_LOGGER),
        ):
            status = self._status()

        assert status.head_position == "0"
        assert status.dlq_depth == 0
        assert status.lag == 0
        assert _messages_about(caplog, self.stream, f"{self.stream}:dlq") == [
            f"Could not read depth of {self.stream}:dlq: {error!r}",
            f"Could not read length of {self.stream}: {error!r}",
        ]

    def test_unreadable_groups_are_unknown_and_logged(self, caplog):
        self.broker.publish(self.stream, {"n": 1})
        self.broker.get_next(self.stream, self.group)

        with (
            patch.object(
                self.redis,
                "xinfo_groups",
                side_effect=redis.ConnectionError("redis down"),
            ),
            caplog.at_level(logging.DEBUG, logger=STATUS_LOGGER),
        ):
            status = self._status()

        assert status.lag is None
        assert status.pending == 0
        assert status.status == "unknown"
        [record] = [
            r
            for r in caplog.records
            if r.getMessage()
            == f"Could not read group {self.group} on stream {self.stream}"
        ]
        assert record.levelno == logging.DEBUG
        assert str(record.exc_info[1]) == "redis down"

    def test_lag_redis_cannot_report_is_counted_after_the_last_delivered_entry(
        self,
    ):
        """Redis 7 sends a nil ``lag`` once an entry past the last-delivered id is deleted."""
        _lose_native_lag(self.broker, self.stream, self.group)

        status = self._status()

        assert status.lag == 2
        assert status.pending == 1
        assert status.status == "lagging"

    def test_lag_that_cannot_be_counted_is_unknown_and_logged(self, caplog):
        """With nothing pending, a failed count read as 0 would show a caught-up subscription."""
        _lose_native_lag(self.broker, self.stream, self.group)
        self.redis.xack(self.stream, self.group, self._status().current_position)
        error = redis.ConnectionError("range gone")

        with (
            patch.object(self.redis, "xrange", side_effect=error),
            caplog.at_level(logging.DEBUG, logger=STATUS_LOGGER),
        ):
            status = self._status()

        assert status.lag is None
        assert status.pending == 0
        assert status.status == "unknown"
        assert _messages_about(caplog, self.stream) == [
            f"Could not count lag of {self.stream}: {error!r}"
        ]

    def test_group_fields_read_before_a_failing_field_are_kept(self, caplog):
        """The lag is counted after the last-delivered id when the ``lag`` value cannot be decoded."""
        for n in range(4):
            self.broker.publish(self.stream, {"n": n})
        first_id, _ = self.broker.get_next(self.stream, self.group)
        real = get_field_value
        error = UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid start byte")

        def fail_on_lag(info, field_name, *args, **kwargs):
            if field_name == "lag":
                raise error
            return real(info, field_name, *args, **kwargs)

        with (
            patch(
                "protean.adapters.broker.redis.get_field_value",
                side_effect=fail_on_lag,
            ),
            caplog.at_level(logging.DEBUG, logger=STATUS_LOGGER),
        ):
            status = self._status()

        assert status.pending == 1
        assert status.current_position == first_id
        assert status.lag == 3
        assert status.consumer_count == 0
        assert status.status == "lagging"
        assert (
            f"Could not read group {self.group} on stream {self.stream}"
            in _messages_about(caplog, self.stream)
        )


@pytest.mark.redis
@pytest.mark.no_test_domain
class TestRedisBrokerSubscriberStatus:
    @pytest.fixture(autouse=True)
    def setup(self, redis_domain):
        self.domain = redis_domain
        self.broker = redis_domain.brokers["default"]
        self.redis = self.broker.get_connection()
        self.group = fqn(PartnerFeed)

    def _status(self) -> SubscriptionStatus:
        return _statuses(self.domain)[self.group]

    def test_lag_pending_and_consumers_come_from_the_group(self):
        for n in range(3):
            self.broker.publish("partner-feed", {"n": n})
        first_id, _ = self.broker.get_next("partner-feed", self.group)

        status = self._status()

        assert status.subscription_type == "broker"
        assert status.stream_category == "partner-feed"
        assert status.lag == 2
        assert status.pending == 1
        assert status.consumer_count == 1
        assert status.head_position == "3"
        assert status.current_position == first_id
        assert status.status == "lagging"

    def test_another_group_on_the_stream_is_ignored(self):
        self.broker.publish("partner-feed", {"n": 1})
        self.broker.get_next("partner-feed", "someone-else")

        status = self._status()

        assert status.lag is None
        assert status.pending == 0
        assert status.consumer_count == 0
        assert status.status == "unknown"

    def test_unreadable_length_shows_zero_and_is_logged(self, caplog):
        self.broker.publish("partner-feed", {"n": 1})
        self.broker.get_next("partner-feed", self.group)
        error = redis.ConnectionError("length gone")

        with (
            patch.object(self.redis, "xlen", side_effect=error),
            caplog.at_level(logging.DEBUG, logger=STATUS_LOGGER),
        ):
            status = self._status()

        assert status.head_position == "0"
        assert status.dlq_depth == 0
        assert status.lag == 0
        assert _messages_about(caplog, "partner-feed", "partner-feed:dlq") == [
            f"Could not read depth of partner-feed:dlq: {error!r}",
            f"Could not read length of partner-feed: {error!r}",
        ]

    def test_dlq_depth_is_the_length_of_the_dlq_stream(self):
        self.broker.publish("partner-feed", {"n": 1})
        self.broker.get_next("partner-feed", self.group)
        self.broker.publish("partner-feed:dlq", {"n": 1})
        self.broker.publish("partner-feed:dlq", {"n": 2})

        assert self._status().dlq_depth == 2

    def test_unreadable_groups_are_unknown_and_logged(self, caplog):
        self.broker.publish("partner-feed", {"n": 1})

        with (
            patch.object(
                self.redis,
                "xinfo_groups",
                side_effect=redis.ConnectionError("redis down"),
            ),
            caplog.at_level(logging.DEBUG, logger=STATUS_LOGGER),
        ):
            status = self._status()

        assert status.lag is None
        assert status.pending == 0
        [record] = [
            r
            for r in caplog.records
            if r.getMessage()
            == f"Could not read group {self.group} on stream partner-feed"
        ]
        assert record.levelno == logging.DEBUG
        assert str(record.exc_info[1]) == "redis down"

    def test_lag_redis_cannot_report_is_counted_after_the_last_delivered_entry(
        self,
    ):
        _lose_native_lag(self.broker, "partner-feed", self.group)

        status = self._status()

        assert status.lag == 2
        assert status.pending == 1
        assert status.status == "lagging"

    def test_lag_that_cannot_be_counted_is_unknown_and_logged(self, caplog):
        _lose_native_lag(self.broker, "partner-feed", self.group)
        error = redis.ConnectionError("range gone")

        with (
            patch.object(self.redis, "xrange", side_effect=error),
            caplog.at_level(logging.DEBUG, logger=STATUS_LOGGER),
        ):
            status = self._status()

        assert status.lag is None
        assert status.pending == 1
        assert status.status == "unknown"
        assert _messages_about(caplog, "partner-feed") == [
            f"Could not count lag of partner-feed: {error!r}"
        ]


@pytest.mark.redis
@pytest.mark.no_test_domain
class TestRedisPartitionedStatus:
    """``OrderSequencer`` declares ``sequential_by``, so its category gets one ``{category}:{key}`` stream per key."""

    @pytest.fixture(autouse=True)
    def setup(self, redis_domain):
        self.domain = redis_domain
        self.broker = redis_domain.brokers["default"]
        self.redis = self.broker.get_connection()
        self.category = Order.meta_.stream_category
        self.group = fqn(OrderSequencer)
        self.streams = (self.category, f"{self.category}:a", f"{self.category}:b")

    def _status(self) -> SubscriptionStatus:
        return _statuses(self.domain)[self.group]

    def _publish(self, key: str, count: int, *, group_at: str | None = "0") -> str:
        partition = f"{self.category}:{key}"
        self.broker._record_partition(self.category, key)
        for n in range(count):
            self.broker.publish(partition, {"key": key, "n": n})
        if group_at is not None:
            self.redis.xgroup_create(partition, self.group, id=group_at)
        return partition

    def _read(self, partition: str, consumer: str, count: int) -> None:
        self.redis.xreadgroup(self.group, consumer, {partition: ">"}, count=count)

    def test_lag_and_length_are_summed_across_partitions(self, caplog):
        self._publish("a", 3)
        self._publish("b", 4)

        with caplog.at_level(logging.DEBUG, logger=STATUS_LOGGER):
            status = self._status()

        assert status.subscription_type == "stream"
        assert status.stream_category == self.category
        assert status.current_position == "2 partition(s)"
        assert status.head_position == "7"
        assert status.lag == 7
        assert status.pending == 0
        assert status.consumer_count == 0
        assert status.status == "lagging"
        assert _messages_about(caplog, *self.streams) == []

    def test_caught_up_partitions_are_ok(self):
        self._publish("a", 2, group_at="$")
        self._publish("b", 1, group_at="$")

        status = self._status()

        assert status.lag == 0
        assert status.pending == 0
        assert status.status == "ok"

    def test_pending_is_summed_and_one_worker_counts_once(self):
        a = self._publish("a", 3)
        b = self._publish("b", 4)
        self._read(a, "worker-1", 2)
        self._read(b, "worker-1", 3)

        status = self._status()

        assert status.pending == 5
        assert status.lag == 2
        assert status.consumer_count == 1

    def test_distinct_workers_are_counted(self):
        a = self._publish("a", 1)
        b = self._publish("b", 1)
        self._read(a, "worker-1", 1)
        self._read(b, "worker-2", 1)

        status = self._status()

        assert status.consumer_count == 2
        assert status.lag == 0
        assert status.pending == 2
        assert status.status == "lagging"

    def test_no_partitions_yet_is_zero_lag(self):
        status = self._status()

        assert status.lag == 0
        assert status.pending == 0
        assert status.head_position == "0"
        assert status.current_position is None
        assert status.status == "ok"

    def test_dlq_depth_is_the_length_of_the_category_dlq(self):
        self._publish("a", 1, group_at="$")
        self.redis.xadd(f"{self.category}:dlq", {"n": 1})

        assert self._status().dlq_depth == 1

    def test_dlq_depth_adds_the_backfill_dlq_when_lanes_are_on(self):
        self.domain.config["server"]["priority_lanes"] = {"enabled": True}
        self._publish("a", 1, group_at="$")
        self.redis.xadd(f"{self.category}:dlq", {"n": 1})
        self.redis.xadd(f"{self.category}:backfill:dlq", {"n": 2})

        assert self._status().dlq_depth == 2

    def test_dlq_depth_is_read_when_no_partition_is_left(self):
        self.redis.xadd(f"{self.category}:dlq", {"n": 1})

        status = self._status()

        assert status.status == "ok"
        assert status.head_position == "0"
        assert status.dlq_depth == 1

    def test_an_unreadable_partition_is_skipped_and_logged(self, caplog):
        """Partition ``a`` was recorded and its stream never created, so Redis rejects the group read."""
        self._publish("a", 0, group_at=None)
        b = self._publish("b", 9)
        self._read(b, "worker-1", 1)

        with caplog.at_level(logging.DEBUG, logger=STATUS_LOGGER):
            status = self._status()

        assert status.current_position == "2 partition(s)"
        assert status.lag == 8
        assert status.pending == 1
        assert status.consumer_count == 1
        [record] = [
            r
            for r in caplog.records
            if r.getMessage() == f"Could not read groups of partition {self.category}:a"
        ]
        assert record.levelno == logging.DEBUG
        assert isinstance(record.exc_info[1], redis.ResponseError)

    def test_no_readable_partition_is_unknown(self):
        self._publish("a", 0, group_at=None)

        status = self._status()

        assert status.lag is None
        assert status.status == "unknown"

    def test_another_groups_entries_are_ignored(self):
        partition = self._publish("a", 3, group_at=None)
        self.redis.xgroup_create(partition, "someone-else", id="0")
        self.redis.xreadgroup("someone-else", "worker-9", {partition: ">"}, count=1)

        status = self._status()

        assert status.lag is None
        assert status.pending == 0
        assert status.consumer_count == 0
        assert status.status == "unknown"

    def test_group_read_failure_on_one_partition_is_logged(self, caplog):
        self._publish("a", 2)
        self._publish("b", 3)

        with (
            patch.object(
                self.redis,
                "xinfo_groups",
                side_effect=_raise_on(
                    self.redis.xinfo_groups,
                    f"{self.category}:a",
                    redis.ConnectionError("redis down"),
                ),
            ),
            caplog.at_level(logging.DEBUG, logger=STATUS_LOGGER),
        ):
            status = self._status()

        assert status.lag == 3
        [record] = [
            r
            for r in caplog.records
            if r.getMessage() == f"Could not read groups of partition {self.category}:a"
        ]
        assert str(record.exc_info[1]) == "redis down"

    def test_unreadable_consumers_count_nobody_and_are_logged(self, caplog):
        a = self._publish("a", 4)
        self._read(a, "worker-1", 1)
        error = redis.ConnectionError("consumers gone")

        with (
            patch.object(self.redis, "xinfo_consumers", side_effect=error),
            caplog.at_level(logging.DEBUG, logger=STATUS_LOGGER),
        ):
            status = self._status()

        assert status.lag == 3
        assert status.pending == 1
        assert status.consumer_count == 0
        assert _messages_about(caplog, *self.streams) == [
            f"Could not read consumers of {self.category}:a: {error!r}"
        ]

    def test_unreadable_lengths_show_zero_and_are_logged(self, caplog):
        self._publish("a", 2)
        error = redis.ConnectionError("length gone")

        with (
            patch.object(self.redis, "xlen", side_effect=error),
            caplog.at_level(logging.DEBUG, logger=STATUS_LOGGER),
        ):
            status = self._status()

        assert status.head_position == "0"
        assert status.dlq_depth == 0
        assert status.lag == 2
        assert _messages_about(caplog, *self.streams, f"{self.category}:dlq") == [
            f"Could not read depth of {self.category}:dlq: {error!r}",
            f"Could not read length of {self.category}:a: {error!r}",
        ]

    def test_unreadable_partition_index_is_unknown(self, caplog):
        self._publish("a", 2)
        self.redis.xadd(f"{self.category}:dlq", {"n": 1})

        with (
            patch.object(
                self.broker,
                "_partition_keys",
                side_effect=redis.ConnectionError("index gone"),
            ),
            caplog.at_level(logging.DEBUG, logger=STATUS_LOGGER),
        ):
            status = self._status()

        assert status.lag is None
        assert status.status == "unknown"
        assert status.dlq_depth == 1
        assert _messages_about(caplog, *self.streams) == [
            f"Error listing partitions for {self.category}: index gone"
        ]

    def test_lag_redis_cannot_report_is_counted_per_partition(self):
        """Redis 7 reports no native ``lag`` for a group created in the middle of partition ``a``."""
        a = self._publish("a", 4, group_at=None)
        second_id = self.redis.xrange(a)[1][0]
        self.redis.xgroup_create(a, self.group, id=second_id)
        self._publish("b", 3)

        status = self._status()

        assert status.lag == 2 + 3
        assert status.status == "lagging"

    def test_partition_lag_that_cannot_be_counted_adds_nothing(self, caplog):
        """Partition ``a`` has no native lag and its count fails, so only ``b`` adds to the sum."""
        a = self._publish("a", 4, group_at=None)
        self.redis.xgroup_create(a, self.group, id=self.redis.xrange(a)[1][0])
        error = redis.ConnectionError("range gone")

        with patch.object(self.redis, "xrange", side_effect=error):
            assert self._status().status == "unknown"

        self._publish("b", 3)
        with (
            patch.object(self.redis, "xrange", side_effect=error),
            caplog.at_level(logging.DEBUG, logger=STATUS_LOGGER),
        ):
            status = self._status()

        assert status.lag == 3
        assert _messages_about(caplog, *self.streams) == [
            f"Could not count lag of {a}: {error!r}"
        ]

    def test_a_group_name_that_is_not_utf8_makes_the_category_unknown(self, caplog):
        """Another client can name a group with bytes the partition reader cannot decode as UTF-8."""
        a = self._publish("a", 2)
        self.redis.xgroup_create(a, b"a\xff", id="0")

        with caplog.at_level(logging.DEBUG, logger=STATUS_LOGGER):
            status = self._status()

        assert status.lag is None
        assert status.status == "unknown"
        [message] = [
            r.getMessage()
            for r in caplog.records
            if r.getMessage().startswith(
                f"Error collecting stream subscription status for {self.group}: "
            )
        ]
        assert "can't decode byte 0xff" in message

    def test_an_unpartitioned_category_on_the_same_domain_reads_its_base_stream(
        self,
    ):
        # The status check treats a category as partitioned only when a handler on it
        # declares ``sequential_by``. ``AccountWatcher`` declares none, so it reads from
        # its base stream.
        self._publish("a", 2)
        account_stream = Account.meta_.stream_category
        self.broker.publish(account_stream, {"n": 1})
        first_id, _ = self.broker.get_next(account_stream, fqn(AccountWatcher))

        status = _statuses(self.domain)[fqn(AccountWatcher)]

        assert status.current_position == first_id
        assert status.head_position == "1"


def _es_status(
    *,
    name: str = "sub",
    handler_name: str = "Handler",
    subscription_type: str = "event_store",
    stream_category: str = "order",
    current_position: str | None = "999",
    head_position: str | None = "0",
    position_stream: str | None = "position-Handler-order",
) -> SubscriptionStatus:
    return SubscriptionStatus(
        name=name,
        handler_name=handler_name,
        subscription_type=subscription_type,
        stream_category=stream_category,
        lag=0,
        pending=0,
        current_position=current_position,
        head_position=head_position,
        status="ok",
        consumer_count=0,
        dlq_depth=0,
        position_stream=position_stream,
    )


def _seed_checkpoint(store, position_stream: str, position: int) -> None:
    """Write the ``Read`` record a live subscription writes."""
    store.write_message(position_stream, "Read", {"position": position})


class TestResetCheckpointToHead:
    def test_writes_status_head_to_checkpoint_stream(self, test_domain):
        """The reset writes the head the status recorded at verification, with no fresh store read."""
        store = test_domain.event_store._adapter
        with test_domain.domain_context():
            # The live head is 2 and the status head is 7, so the written value shows
            # which head the reset used.
            store.write_message("order-1", "Placed", {"n": 1})
            store.write_message("order-1", "Placed", {"n": 2})
            assert test_domain.event_store.category_head_position("order") == 2
            _seed_checkpoint(store, "position-Handler-order", 99)

        status = _es_status(
            stream_category="order",
            current_position="99",
            head_position="7",
            position_stream="position-Handler-order",
        )
        new_position = reset_checkpoint_to_head(test_domain, status)

        assert new_position == 7
        with test_domain.domain_context():
            last = store.get_last_stream_message("position-Handler-order")
        assert last is not None
        assert last["data"]["position"] == 7
        # `EventStoreSubscription.write_position` writes the same record type.
        assert last["type"] == "Read"

    def test_reset_then_verify_reads_consistent(self, test_domain):
        store = test_domain.event_store._adapter
        with test_domain.domain_context():
            store.write_message("order-1", "Placed", {"n": 1})
            head = test_domain.event_store.category_head_position("order")
            _seed_checkpoint(store, "position-RT-order", head + 5)

        stale = _es_status(
            stream_category="order",
            current_position=str(head + 5),
            head_position=str(head),
            position_stream="position-RT-order",
        )
        assert _verdict(stale) == "beyond_head"

        reset_checkpoint_to_head(test_domain, stale)

        with test_domain.domain_context():
            written = store.get_last_stream_message("position-RT-order")["data"][
                "position"
            ]
        verified = _es_status(
            stream_category="order",
            current_position=str(written),
            head_position=str(head),
            position_stream="position-RT-order",
        )
        assert _verdict(verified) == "consistent"

    def test_empty_stream_resets_to_minus_one(self, test_domain):
        """A reset to head ``-1`` makes the subscription read a restored, empty stream from the start."""
        store = test_domain.event_store._adapter
        with test_domain.domain_context():
            head = test_domain.event_store.category_head_position("empty")
        assert head == -1

        status = _es_status(
            stream_category="empty",
            current_position="4",
            head_position="-1",
            position_stream="position-Handler-empty",
        )
        new_position = reset_checkpoint_to_head(test_domain, status)

        assert new_position == -1
        with test_domain.domain_context():
            last = store.get_last_stream_message("position-Handler-empty")
        assert last is not None
        assert last["data"]["position"] == -1

    def test_raises_for_non_event_store_status(self, test_domain):
        status = _es_status(subscription_type="broker")
        with pytest.raises(ValueError, match="not an event-store"):
            reset_checkpoint_to_head(test_domain, status)

    def test_raises_when_checkpoint_stream_missing(self, test_domain):
        status = _es_status(position_stream=None)
        with pytest.raises(ValueError, match="no checkpoint stream"):
            reset_checkpoint_to_head(test_domain, status)

    def test_raises_when_head_position_unknown(self, test_domain):
        status = _es_status(head_position=None)
        with pytest.raises(ValueError, match="stream head is unknown"):
            reset_checkpoint_to_head(test_domain, status)

    def test_raises_when_head_position_not_numeric(self, test_domain):
        status = _es_status(head_position="abc")
        with pytest.raises(ValueError, match="not a number"):
            reset_checkpoint_to_head(test_domain, status)

    @pytest.mark.no_test_domain
    def test_raises_when_store_not_configured(self):
        domain = _new_domain(name="NoStore")

        status = _es_status()
        with pytest.raises(ValueError, match="no.*event store"):
            reset_checkpoint_to_head(domain, status)


class TestPerformResetsScope:
    def test_only_beyond_head_checkpoint_is_modified(self, test_domain):
        store = test_domain.event_store._adapter
        with test_domain.domain_context():
            store.write_message("order-1", "Placed", {"n": 1})
            store.write_message("payment-1", "Paid", {"n": 1})
            order_head = test_domain.event_store.category_head_position("order")
            payment_head = test_domain.event_store.category_head_position("payment")

            _seed_checkpoint(store, "position-Healthy-payment", payment_head)
            _seed_checkpoint(store, "position-Unknown-order", 3)
            _seed_checkpoint(store, "position-Bad-order", order_head + 5)
            healthy_before = store.get_last_stream_message("position-Healthy-payment")
            unknown_before = store.get_last_stream_message("position-Unknown-order")

        bad = _es_status(
            name="bad",
            handler_name="Bad",
            stream_category="order",
            current_position=str(order_head + 5),
            head_position=str(order_head),
            position_stream="position-Bad-order",
        )
        healthy = _es_status(
            name="healthy",
            handler_name="Healthy",
            stream_category="payment",
            current_position=str(payment_head),
            head_position=str(payment_head),
            position_stream="position-Healthy-payment",
        )
        unknown = _es_status(
            name="unknown",
            handler_name="Unknown",
            stream_category="order",
            current_position=None,
            head_position=None,
            position_stream="position-Unknown-order",
        )

        resets, failures = _perform_resets(
            test_domain,
            [bad, healthy, unknown],
            ["beyond_head", "consistent", "unknown"],
        )

        assert failures == []
        assert len(resets) == 1
        assert resets[0]["name"] == "bad"
        assert resets[0]["previous_position"] == str(order_head + 5)
        assert resets[0]["new_position"] == str(order_head)

        with test_domain.domain_context():
            bad_after = store.get_last_stream_message("position-Bad-order")
            healthy_after = store.get_last_stream_message("position-Healthy-payment")
            unknown_after = store.get_last_stream_message("position-Unknown-order")

        assert bad_after["data"]["position"] == order_head
        # A stray append would raise the global position.
        assert healthy_after["global_position"] == healthy_before["global_position"]
        assert healthy_after["data"]["position"] == payment_head
        assert unknown_after["global_position"] == unknown_before["global_position"]
        assert unknown_after["data"]["position"] == 3


def _rec_status(
    *,
    name: str = "sub",
    handler_name: str = "Handler",
    subscription_type: str = "event_store",
    stream_category: str = "order",
    head_position: str | None = "2",
    recovery_checkpoint_stream: str | None = "recovery-checkpoint-Handler-order",
    failed_positions_stream: str | None = "failed-Handler-order",
) -> SubscriptionStatus:
    return SubscriptionStatus(
        name=name,
        handler_name=handler_name,
        subscription_type=subscription_type,
        stream_category=stream_category,
        lag=0,
        pending=0,
        current_position=head_position,
        head_position=head_position,
        status="ok",
        consumer_count=0,
        dlq_depth=0,
        recovery_checkpoint_stream=recovery_checkpoint_stream,
        failed_positions_stream=failed_positions_stream,
    )


def _seed_recovery_checkpoint(
    store, recovery_stream: str, watermark: int, unresolved: dict, category="order"
) -> None:
    """Write the ``Checkpoint`` record a live subscription writes."""
    store.write_message(
        recovery_stream,
        "Checkpoint",
        {"watermark": watermark, "unresolved": unresolved},
        metadata={
            "headers": {
                "id": str(uuid4()),
                "type": "Checkpoint",
                "time": "2026-01-01T00:00:00+00:00",
                "stream": recovery_stream,
            },
            "domain": {
                "kind": MessageType.READ_POSITION.value,
                "origin_stream": category,
            },
        },
    )


def _seed_failed_record(
    store,
    failed_stream: str,
    record_type: str,
    position: int,
    category="order",
    stream_name=None,
    stream_position=None,
) -> None:
    """Write a ``Failed``, ``Resolved`` or ``Exhausted`` record to the failed stream.

    With no ``stream_name``, the recovery re-read falls back to the category stream at
    ``position``.
    """
    store.write_message(
        failed_stream,
        record_type,
        {
            "position": position,
            "message_type": "Placed",
            "message_id": "abc",
            "retry_count": 1,
            "stream_name": stream_name,
            "stream_position": stream_position,
        },
        metadata={
            "headers": {
                "id": str(uuid4()),
                "type": record_type,
                "time": "2026-01-01T00:00:00+00:00",
                "stream": failed_stream,
            },
            "domain": {
                "kind": MessageType.READ_POSITION.value,
                "origin_stream": category,
            },
        },
    )


def _seed_event(
    store, stream_name: str, event_type: str, data: dict, category="order"
) -> None:
    """Write a domain event with the metadata the recovery re-read needs to deserialize it."""
    store.write_message(
        stream_name,
        event_type,
        data,
        metadata={
            "headers": {
                "id": str(uuid4()),
                "type": event_type,
                "time": "2026-01-01T00:00:00+00:00",
                "stream": stream_name,
            },
            "domain": {
                "kind": MessageType.EVENT.value,
                "origin_stream": category,
            },
        },
    )


class TestReconstructUnresolved:
    # ``protean recover`` calls ``reconstruct_unresolved``. The ``protean eventstore``
    # command also calls ``reconstruct_unresolved`` when it lists failed positions.
    def test_snapshot_only(self, test_domain):
        store = test_domain.event_store._adapter
        with test_domain.domain_context():
            _seed_recovery_checkpoint(
                store,
                "recovery-checkpoint-Handler-order",
                watermark=0,
                unresolved={
                    "5": {
                        "retry_count": 1,
                        "stream_name": "order-9",
                        "stream_position": 0,
                    },
                },
            )
            unresolved, watermark, _read = reconstruct_unresolved(
                test_domain.event_store,
                "recovery-checkpoint-Handler-order",
                "failed-Handler-order",
            )

        assert set(unresolved) == {5}
        assert watermark == 0

    def test_failed_stream_after_watermark_is_merged(self, test_domain):
        store = test_domain.event_store._adapter
        with test_domain.domain_context():
            _seed_recovery_checkpoint(
                store,
                "recovery-checkpoint-Handler-order",
                watermark=0,
                unresolved={
                    "3": {
                        "retry_count": 1,
                        "stream_name": None,
                        "stream_position": None,
                    },
                    "8": {
                        "retry_count": 1,
                        "stream_name": None,
                        "stream_position": None,
                    },
                },
            )
            _seed_failed_record(store, "failed-Handler-order", "Failed", 9)
            _seed_failed_record(store, "failed-Handler-order", "Resolved", 8)

            unresolved, watermark, _read = reconstruct_unresolved(
                test_domain.event_store,
                "recovery-checkpoint-Handler-order",
                "failed-Handler-order",
            )

        # 3 stays from the snapshot, Failed adds 9 and Resolved removes 8. The
        # watermark moves past the two records read at positions 0 and 1.
        assert set(unresolved) == {3, 9}
        assert watermark == 2

    def test_no_checkpoint_reads_failed_stream_from_zero(self, test_domain):
        store = test_domain.event_store._adapter
        with test_domain.domain_context():
            _seed_failed_record(store, "failed-Handler-order", "Failed", 4)
            unresolved, watermark, _read = reconstruct_unresolved(
                test_domain.event_store,
                "recovery-checkpoint-Handler-order",
                "failed-Handler-order",
            )

        assert set(unresolved) == {4}
        assert watermark == 1

    def test_pages_through_the_whole_stream(self, test_domain):
        store = test_domain.event_store._adapter
        with test_domain.domain_context():
            for pos in (4, 5, 6, 7, 8):
                _seed_failed_record(store, "failed-Handler-order", "Failed", pos)
            # Five records at a page size of 2 take three pages.
            unresolved, watermark, records_read = reconstruct_unresolved(
                test_domain.event_store,
                "recovery-checkpoint-Handler-order",
                "failed-Handler-order",
                page_size=2,
            )

        assert set(unresolved) == {4, 5, 6, 7, 8}
        assert records_read == 5
        # The five records have positions 0 to 4.
        assert watermark == 5

    def test_stale_high_watermark_keeps_snapshot_and_does_not_resurrect(
        self, test_domain
    ):
        # A restore can leave the watermark ahead of the failed stream. Reconstruction is
        # best-effort: it keeps the snapshot and reads only from the stored watermark. A
        # failed record below the watermark may have lost its terminal row in the restore.
        # If reconstruction re-read that record, it would mark a resolved position
        # unresolved again.
        store = test_domain.event_store._adapter
        with test_domain.domain_context():
            # The restore rolled back the Resolved row that followed this Failed(5).
            _seed_failed_record(store, "failed-Handler-order", "Failed", 5)
            # Position 5 was resolved before the restore, so the snapshot leaves it out.
            _seed_recovery_checkpoint(
                store,
                "recovery-checkpoint-Handler-order",
                watermark=10,
                unresolved={
                    "99": {
                        "retry_count": 1,
                        "stream_name": None,
                        "stream_position": None,
                    },
                },
            )
            unresolved, watermark, records_read = reconstruct_unresolved(
                test_domain.event_store,
                "recovery-checkpoint-Handler-order",
                "failed-Handler-order",
            )

        assert set(unresolved) == {99}
        assert watermark == 10
        assert records_read == 0

    def test_merges_records_after_watermark(self, test_domain):
        store = test_domain.event_store._adapter
        with test_domain.domain_context():
            # Three failed-stream records at per-stream positions 0, 1, 2.
            _seed_failed_record(store, "failed-Handler-order", "Failed", 7)
            _seed_failed_record(store, "failed-Handler-order", "Failed", 8)
            _seed_failed_record(store, "failed-Handler-order", "Failed", 9)
            # Watermark 2 covers positions 0 and 1, so only the record for 9 is after it.
            _seed_recovery_checkpoint(
                store,
                "recovery-checkpoint-Handler-order",
                watermark=2,
                unresolved={
                    "5": {
                        "retry_count": 1,
                        "stream_name": None,
                        "stream_position": None,
                    },
                },
            )
            unresolved, watermark, records_read = reconstruct_unresolved(
                test_domain.event_store,
                "recovery-checkpoint-Handler-order",
                "failed-Handler-order",
            )

        assert set(unresolved) == {5, 9}
        assert watermark == 3
        assert records_read == 1

    def test_float_watermark_is_read_from_zero(self, test_domain):
        """Read as a cursor, 1.5 would skip positions 0 and 1 and return an incomplete set as if clean."""
        store = test_domain.event_store._adapter
        with test_domain.domain_context():
            # Two failed records at per-stream positions 0 and 1.
            _seed_failed_record(store, "failed-Handler-order", "Failed", 3)
            _seed_failed_record(store, "failed-Handler-order", "Failed", 4)
            _seed_recovery_checkpoint(
                store,
                "recovery-checkpoint-Handler-order",
                watermark=1.5,
                unresolved={},
            )
            unresolved, watermark, records_read = reconstruct_unresolved(
                test_domain.event_store,
                "recovery-checkpoint-Handler-order",
                "failed-Handler-order",
            )

        assert set(unresolved) == {3, 4}
        assert watermark == 2
        assert type(watermark) is int
        assert records_read == 2

    def test_bool_watermark_is_read_from_zero(self, test_domain):
        """``bool`` is an ``int`` subclass, so a ``True`` watermark passes an int check and would skip position 0."""
        store = test_domain.event_store._adapter
        with test_domain.domain_context():
            # One failed record at per-stream position 0.
            _seed_failed_record(store, "failed-Handler-order", "Failed", 3)
            _seed_recovery_checkpoint(
                store,
                "recovery-checkpoint-Handler-order",
                watermark=True,
                unresolved={},
            )
            unresolved, watermark, records_read = reconstruct_unresolved(
                test_domain.event_store,
                "recovery-checkpoint-Handler-order",
                "failed-Handler-order",
            )

        assert set(unresolved) == {3}
        assert watermark == 1
        assert records_read == 1


class TestCheckpointAheadOfFailedStream:
    # ``protean recover`` runs this check before it rebuilds the unresolved set.
    def test_no_checkpoint_is_not_ahead(self, test_domain):
        assert (
            checkpoint_ahead_of_failed_stream(test_domain.event_store, "rec", "failed")
            is False
        )

    def test_non_integer_watermark_is_not_ahead(self, test_domain):
        # ``reconstruct_unresolved`` reads the corrupt checkpoint after this check.
        # The check would raise if it compared a string watermark
        # with the integer tail.
        store = test_domain.event_store._adapter
        store.write_message("rec", "Checkpoint", {"watermark": "oops"})
        assert (
            checkpoint_ahead_of_failed_stream(test_domain.event_store, "rec", "failed")
            is False
        )


class TestCollectRecoveryCheckpointStatuses:
    def _seed_order_head(self, store) -> int:
        _seed_event(store, "order-1", "Placed", {"n": 1})
        _seed_event(store, "order-1", "Placed", {"n": 2})
        return store.domain.event_store.category_head_position("order")

    def test_flags_beyond_head_unresolved_entry(self, test_domain):
        store = test_domain.event_store._adapter
        with test_domain.domain_context():
            head = self._seed_order_head(store)
            _seed_recovery_checkpoint(
                store,
                "recovery-checkpoint-Handler-order",
                watermark=0,
                unresolved={
                    str(head + 3): {
                        "retry_count": 1,
                        "stream_name": None,
                        "stream_position": None,
                    },
                    "1": {
                        "retry_count": 1,
                        "stream_name": None,
                        "stream_position": None,
                    },
                },
            )

        findings = collect_recovery_checkpoint_statuses(
            test_domain, [_rec_status(head_position=str(head))]
        )

        assert len(findings) == 1
        assert findings[0].name == "sub"
        assert findings[0].handler_name == "Handler"
        assert findings[0].verdict == "stale"
        assert findings[0].stale_positions == [head + 3]
        assert findings[0].head_position == head

    def test_checkpoint_ahead_of_failed_stream_is_unknown(self, test_domain):
        """A restore can leave the watermark ahead of the failed stream, and that state cannot be rebuilt reliably.

        After the truncation the failed stream reuses positions. The snapshot holds no
        tombstones for resolved positions. Reset refuses any finding that is not stale, so
        it never writes to this checkpoint.
        """
        store = test_domain.event_store._adapter
        with test_domain.domain_context():
            head = self._seed_order_head(store)
            # The failed stream is empty, so its tail is -1 and watermark 10 is ahead.
            _seed_recovery_checkpoint(
                store,
                "recovery-checkpoint-Handler-order",
                watermark=10,
                unresolved={
                    str(head + 3): {
                        "retry_count": 1,
                        "stream_name": None,
                        "stream_position": None,
                    },
                },
            )

        findings = collect_recovery_checkpoint_statuses(
            test_domain, [_rec_status(head_position=str(head))]
        )

        assert len(findings) == 1
        assert findings[0].verdict == "unknown"
        assert findings[0].stale_positions == []

    def test_ahead_checkpoint_with_surviving_failed_row_is_unknown(self, test_domain):
        """Replaying the surviving ``Failed(5)`` would mark resolved position 5 unresolved, which causes a duplicate delivery or a false stale report."""
        store = test_domain.event_store._adapter
        with test_domain.domain_context():
            head = self._seed_order_head(store)
            # The restore rolled back the Resolved(5) row that followed this one.
            _seed_failed_record(store, "failed-Handler-order", "Failed", 5)
            # Watermark 2 is past the truncated tail at 0, and the snapshot leaves out 5.
            _seed_recovery_checkpoint(
                store,
                "recovery-checkpoint-Handler-order",
                watermark=2,
                unresolved={},
            )

        findings = collect_recovery_checkpoint_statuses(
            test_domain, [_rec_status(head_position=str(head))]
        )

        assert len(findings) == 1
        assert findings[0].verdict == "unknown"
        assert findings[0].stale_positions == []

    def test_watermark_at_tail_is_not_flagged_unknown(self, test_domain):
        store = test_domain.event_store._adapter
        with test_domain.domain_context():
            head = self._seed_order_head(store)
            _seed_failed_record(store, "failed-Handler-order", "Failed", 7)
            _seed_failed_record(store, "failed-Handler-order", "Failed", 8)
            # The two records put the tail at 1. Watermark 2 is one past the tail,
            # which is the consistent case.
            _seed_recovery_checkpoint(
                store,
                "recovery-checkpoint-Handler-order",
                watermark=2,
                unresolved={
                    str(head + 3): {
                        "retry_count": 1,
                        "stream_name": None,
                        "stream_position": None,
                    },
                },
            )

        findings = collect_recovery_checkpoint_statuses(
            test_domain, [_rec_status(head_position=str(head))]
        )

        assert len(findings) == 1
        assert findings[0].verdict == "stale"
        assert findings[0].stale_positions == [head + 3]

    def test_empty_category_head_minus_one_flags_every_tracked_position(
        self, test_domain
    ):
        store = test_domain.event_store._adapter
        with test_domain.domain_context():
            head = test_domain.event_store.category_head_position("order")
            assert head == -1
            _seed_recovery_checkpoint(
                store,
                "recovery-checkpoint-Handler-order",
                watermark=0,
                unresolved={
                    "0": {
                        "retry_count": 1,
                        "stream_name": None,
                        "stream_position": None,
                    },
                },
            )

        findings = collect_recovery_checkpoint_statuses(
            test_domain, [_rec_status(head_position="-1")]
        )

        assert len(findings) == 1
        assert findings[0].stale_positions == [0]

    def test_category_entries_with_present_messages_not_flagged(self, test_domain):
        # The re-read decides staleness, so a position below or at the head passes when
        # its message is present.
        store = test_domain.event_store._adapter
        with test_domain.domain_context():
            head = self._seed_order_head(store)
            _seed_recovery_checkpoint(
                store,
                "recovery-checkpoint-Handler-order",
                watermark=0,
                unresolved={
                    str(head): {
                        "retry_count": 1,
                        "stream_name": None,
                        "stream_position": None,
                    },
                    "0": {
                        "retry_count": 1,
                        "stream_name": None,
                        "stream_position": None,
                    },
                },
            )

        findings = collect_recovery_checkpoint_statuses(
            test_domain, [_rec_status(head_position=str(head))]
        )

        assert findings == []

    def test_stale_only_in_failed_stream_is_caught(self, test_domain):
        # A position that began failing after the last checkpoint is recorded only in the
        # failed stream. Reconstruction merges it, and the re-read of the category stream
        # at that position finds nothing.
        store = test_domain.event_store._adapter
        with test_domain.domain_context():
            head = self._seed_order_head(store)
            _seed_recovery_checkpoint(
                store, "recovery-checkpoint-Handler-order", watermark=0, unresolved={}
            )
            _seed_failed_record(store, "failed-Handler-order", "Failed", head + 7)

        findings = collect_recovery_checkpoint_statuses(
            test_domain, [_rec_status(head_position=str(head))]
        )

        assert len(findings) == 1
        assert findings[0].stale_positions == [head + 7]

    def test_removed_specific_stream_below_head_is_flagged(self, test_domain):
        # A restore removed the record's own stream. A later event keeps the category
        # head above position 1. A comparison with the head would miss the position, and
        # a re-read of its own stream finds it gone.
        store = test_domain.event_store._adapter
        with test_domain.domain_context():
            head = self._seed_order_head(store)  # order-1 holds events; head == 2
            # A tracked position at global_position 1 (<= head) whose own stream
            # `order-removed` no longer exists.
            _seed_recovery_checkpoint(
                store,
                "recovery-checkpoint-Handler-order",
                watermark=0,
                unresolved={
                    "1": {
                        "retry_count": 1,
                        "stream_name": "order-removed",
                        "stream_position": 0,
                    },
                },
            )

        findings = collect_recovery_checkpoint_statuses(
            test_domain, [_rec_status(head_position=str(head))]
        )

        assert len(findings) == 1
        assert findings[0].verdict == "stale"
        assert findings[0].stale_positions == [1]

    def test_present_specific_stream_is_not_flagged(self, test_domain):
        store = test_domain.event_store._adapter
        with test_domain.domain_context():
            head = self._seed_order_head(store)  # order-1 holds events at pos 0, 1
            _seed_recovery_checkpoint(
                store,
                "recovery-checkpoint-Handler-order",
                watermark=0,
                unresolved={
                    "1": {
                        "retry_count": 1,
                        "stream_name": "order-1",
                        "stream_position": 0,
                    },
                },
            )

        findings = collect_recovery_checkpoint_statuses(
            test_domain, [_rec_status(head_position=str(head))]
        )

        assert findings == []

    @pytest.mark.no_test_domain
    def test_non_event_store_subscription_skipped(self):
        # A broker subscription is skipped before any domain access.

        findings = collect_recovery_checkpoint_statuses(
            None, [_rec_status(subscription_type="broker")]
        )
        assert findings == []

    def test_scans_when_read_position_head_is_unknown(self, test_domain):
        # The recovery lane reads the head itself, so an unreadable read-position
        # checkpoint never hides recovery tracking.
        store = test_domain.event_store._adapter
        with test_domain.domain_context():
            head = self._seed_order_head(store)
            _seed_recovery_checkpoint(
                store,
                "recovery-checkpoint-Handler-order",
                watermark=0,
                unresolved={
                    str(head + 3): {
                        "retry_count": 1,
                        "stream_name": None,
                        "stream_position": None,
                    },
                },
            )

        # head_position None models a read-position collection that failed but
        # still carried the derived recovery stream names.
        findings = collect_recovery_checkpoint_statuses(
            test_domain, [_rec_status(head_position=None)]
        )

        assert len(findings) == 1
        assert findings[0].verdict == "stale"
        assert findings[0].stale_positions == [head + 3]
        assert findings[0].head_position == head

    @pytest.mark.no_test_domain
    def test_missing_recovery_streams_skipped(self):
        # A status with no recovery streams is skipped before any domain access.

        findings = collect_recovery_checkpoint_statuses(
            None, [_rec_status(recovery_checkpoint_stream=None)]
        )
        assert findings == []

    def test_no_tracking_returns_no_finding(self, test_domain):
        store = test_domain.event_store._adapter
        with test_domain.domain_context():
            head = self._seed_order_head(store)

        findings = collect_recovery_checkpoint_statuses(
            test_domain, [_rec_status(head_position=str(head))]
        )
        assert findings == []

    def test_store_read_failure_is_reported_unknown(self, test_domain):
        store = test_domain.event_store._adapter
        # The head read fails too, so ``collect_recovery_checkpoint_statuses`` uses
        # the status head. A non-numeric head from a foreign store reads as -1.
        with (
            patch.object(
                store, "get_last_stream_message", side_effect=RuntimeError("boom")
            ),
            patch.object(
                test_domain.event_store,
                "category_head_position",
                side_effect=RuntimeError("head boom"),
            ),
        ):
            findings = collect_recovery_checkpoint_statuses(
                test_domain, [_rec_status(head_position="abc")]
            )
        assert len(findings) == 1
        assert findings[0].verdict == "unknown"
        assert findings[0].stale_positions == []
        assert findings[0].head_position == -1

    def test_reuses_status_head_and_skips_the_store_read(self, test_domain):
        # Reading the store head can be expensive, so the recovery lane reuses the head
        # the status recorded.
        store = test_domain.event_store._adapter
        # No event exists at position 5, so its re-read finds nothing.
        with test_domain.domain_context():
            _seed_recovery_checkpoint(
                store,
                "recovery-checkpoint-Handler-order",
                watermark=0,
                unresolved={
                    "5": {
                        "retry_count": 1,
                        "stream_name": None,
                        "stream_position": None,
                    }
                },
            )

        with patch.object(
            test_domain.event_store,
            "category_head_position",
            side_effect=RuntimeError("head boom"),
        ) as head_read:
            findings = collect_recovery_checkpoint_statuses(
                test_domain, [_rec_status(head_position="7")]
            )

        assert len(findings) == 1
        assert findings[0].verdict == "stale"
        assert findings[0].stale_positions == [5]
        assert findings[0].head_position == 7
        head_read.assert_not_called()

    @pytest.mark.no_test_domain
    def test_store_not_configured_is_reported_unknown(self):
        domain = _new_domain(name="NoStore")
        findings = collect_recovery_checkpoint_statuses(domain, [_rec_status()])
        assert len(findings) == 1
        assert findings[0].verdict == "unknown"

    def test_corrupt_checkpoint_record_is_reported_unknown(self, test_domain):
        # A restore can leave a checkpoint record with malformed ``data``.
        store = test_domain.event_store._adapter
        # ``unresolved`` is a list, so reading its entries as a mapping raises.
        with test_domain.domain_context():
            _seed_recovery_checkpoint(
                store,
                "recovery-checkpoint-Handler-order",
                watermark=0,
                unresolved=["not", "a", "dict"],
            )
        findings = collect_recovery_checkpoint_statuses(test_domain, [_rec_status()])
        assert len(findings) == 1
        assert findings[0].verdict == "unknown"

    def test_read_error_on_one_position_keeps_confirmed_stale(self, test_domain):
        store = test_domain.event_store._adapter
        with test_domain.domain_context():
            head = self._seed_order_head(store)
            # A metadata-less message makes ``test_domain.event_store.read``
            # raise on that stream.
            store.write_message("order-corrupt", "Placed", {"n": 1})
            _seed_recovery_checkpoint(
                store,
                "recovery-checkpoint-Handler-order",
                watermark=0,
                unresolved={
                    "5": {
                        "retry_count": 1,
                        "stream_name": "order-removed",
                        "stream_position": 0,
                    },
                    "6": {
                        "retry_count": 1,
                        "stream_name": "order-corrupt",
                        "stream_position": 0,
                    },
                },
            )

        findings = collect_recovery_checkpoint_statuses(
            test_domain, [_rec_status(head_position=str(head))]
        )

        assert len(findings) == 1
        assert findings[0].verdict == "stale"
        assert findings[0].stale_positions == [5]

    def test_read_error_with_no_confirmed_stale_is_unknown(self, test_domain):
        store = test_domain.event_store._adapter
        with test_domain.domain_context():
            head = self._seed_order_head(store)
            store.write_message("order-corrupt", "Placed", {"n": 1})
            _seed_recovery_checkpoint(
                store,
                "recovery-checkpoint-Handler-order",
                watermark=0,
                unresolved={
                    "6": {
                        "retry_count": 1,
                        "stream_name": "order-corrupt",
                        "stream_position": 0,
                    },
                },
            )

        findings = collect_recovery_checkpoint_statuses(
            test_domain, [_rec_status(head_position=str(head))]
        )

        assert len(findings) == 1
        assert findings[0].verdict == "unknown"

    def test_malformed_failed_record_is_skipped(self, test_domain):
        store = test_domain.event_store._adapter
        with test_domain.domain_context():
            head = self._seed_order_head(store)
            store.write_message(
                "failed-Handler-order",
                "Failed",
                {"position": None, "retry_count": 1},
                metadata={
                    "headers": {
                        "id": "x",
                        "type": "Failed",
                        "time": "2026-01-01T00:00:00+00:00",
                        "stream": "failed-Handler-order",
                    },
                    "domain": {
                        "kind": MessageType.READ_POSITION.value,
                        "origin_stream": "order",
                    },
                },
            )

        findings = collect_recovery_checkpoint_statuses(
            test_domain, [_rec_status(head_position=str(head))]
        )
        assert findings == []

    def test_collect_does_not_modify_any_stream(self, test_domain):
        store = test_domain.event_store._adapter
        with test_domain.domain_context():
            head = self._seed_order_head(store)
            _seed_recovery_checkpoint(
                store,
                "recovery-checkpoint-Handler-order",
                watermark=0,
                unresolved={
                    str(head + 3): {
                        "retry_count": 1,
                        "stream_name": None,
                        "stream_position": None,
                    },
                },
            )
            before = store.get_last_stream_message("recovery-checkpoint-Handler-order")

        collect_recovery_checkpoint_statuses(
            test_domain, [_rec_status(head_position=str(head))]
        )

        with test_domain.domain_context():
            after = store.get_last_stream_message("recovery-checkpoint-Handler-order")

        # An appended record would raise the global position.
        assert after["global_position"] == before["global_position"]
        assert after["data"] == before["data"]


class TestResetRecoveryCheckpoint:
    def _seed_order_head(self, store) -> int:
        _seed_event(store, "order-1", "Placed", {"n": 1})
        _seed_event(store, "order-1", "Placed", {"n": 2})
        return store.domain.event_store.category_head_position("order")

    def test_drops_stale_keeps_healthy_and_reverifies_clean(self, test_domain):
        # The category re-read finds nothing at head+3, and the re-read of ``order-1``
        # finds position 1.
        store = test_domain.event_store._adapter
        with test_domain.domain_context():
            head = self._seed_order_head(store)
            _seed_recovery_checkpoint(
                store,
                "recovery-checkpoint-Handler-order",
                watermark=0,
                unresolved={
                    str(head + 3): {
                        "retry_count": 1,
                        "stream_name": None,
                        "stream_position": None,
                    },
                    "1": {
                        "retry_count": 2,
                        "stream_name": "order-1",
                        "stream_position": 0,
                    },
                },
            )

        status = _rec_status(head_position=str(head))
        findings = collect_recovery_checkpoint_statuses(test_domain, [status])
        assert findings[0].stale_positions == [head + 3]

        cleared = reset_recovery_checkpoint(test_domain, findings[0])
        assert cleared == [head + 3]

        with test_domain.domain_context():
            last = store.get_last_stream_message("recovery-checkpoint-Handler-order")
        assert set(last["data"]["unresolved"]) == {"1"}

        assert collect_recovery_checkpoint_statuses(test_domain, [status]) == []

    def test_reset_holds_when_stale_only_in_failed_stream(self, test_domain):
        store = test_domain.event_store._adapter
        with test_domain.domain_context():
            head = self._seed_order_head(store)
            _seed_recovery_checkpoint(
                store, "recovery-checkpoint-Handler-order", watermark=0, unresolved={}
            )
            _seed_failed_record(store, "failed-Handler-order", "Failed", head + 7)

        status = _rec_status(head_position=str(head))
        findings = collect_recovery_checkpoint_statuses(test_domain, [status])
        assert findings[0].stale_positions == [head + 7]

        reset_recovery_checkpoint(test_domain, findings[0])

        # Reconstruction reads only after the watermark, so it skips the cleared
        # failed record.
        with test_domain.domain_context():
            last = store.get_last_stream_message("recovery-checkpoint-Handler-order")
        assert last["data"]["watermark"] == 1
        assert last["data"]["unresolved"] == {}
        assert collect_recovery_checkpoint_statuses(test_domain, [status]) == []

    @pytest.mark.no_test_domain
    def test_raises_when_store_not_configured(self):
        domain = _new_domain(name="NoStore")

        finding = RecoveryCheckpointStatus(
            name="sub",
            handler_name="Handler",
            stream_category="order",
            recovery_checkpoint_stream="recovery-checkpoint-Handler-order",
            head_position=2,
            verdict="stale",
            stale_positions=[5],
            unresolved={
                5: {"retry_count": 1, "stream_name": None, "stream_position": None}
            },
            watermark=0,
        )
        with pytest.raises(ValueError, match="no event store"):
            reset_recovery_checkpoint(domain, finding)

    def test_refuses_to_reset_an_unknown_finding(self, test_domain):
        """An unknown finding carries an empty snapshot, and a reset would write it over the real recovery state."""
        store = test_domain.event_store._adapter
        with test_domain.domain_context():
            _seed_recovery_checkpoint(
                store,
                "recovery-checkpoint-Handler-order",
                watermark=3,
                unresolved={
                    "5": {
                        "retry_count": 1,
                        "stream_name": None,
                        "stream_position": None,
                    }
                },
            )
            before = store.get_last_stream_message("recovery-checkpoint-Handler-order")

        finding = RecoveryCheckpointStatus(
            name="sub",
            handler_name="Handler",
            stream_category="order",
            recovery_checkpoint_stream="recovery-checkpoint-Handler-order",
            head_position=2,
            verdict="unknown",
            stale_positions=[],
            unresolved={},
            watermark=0,
        )
        with pytest.raises(ValueError, match="not 'stale'"):
            reset_recovery_checkpoint(test_domain, finding)

        with test_domain.domain_context():
            after = store.get_last_stream_message("recovery-checkpoint-Handler-order")
        assert after["data"] == before["data"]
