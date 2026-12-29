"""Protean fills ``timestamp(on=...)`` fields at construction and refreshes ``on="save"`` at each save."""

import datetime
from datetime import UTC, timedelta
from uuid import uuid4

import pytest

from protean import (
    Aggregate,
    Command,
    Entity,
    Event,
    ProcessManager,
    Projection,
    apply,
)
from protean.core.entity import invariant
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import DateTime, auto, field, timestamp
from protean.infra.event_store import _aggregate_from_snapshot
from protean.utils.mixins import handle
from tests.shared import FrozenClock

T0 = datetime.datetime(2026, 1, 1, 8, 0, tzinfo=UTC)
T1 = datetime.datetime(2026, 3, 1, 9, 30, tzinfo=UTC)
T2 = T1 + timedelta(hours=1)
T3 = T1 + timedelta(hours=2)
E = datetime.datetime(2030, 5, 5, 5, 5, tzinfo=UTC)


class SteppingClock:
    """A clock that moves forward one second on each ``now()`` call."""

    def __init__(self, instant: datetime.datetime) -> None:
        self._instant = instant

    def now(self) -> datetime.datetime:
        instant = self._instant
        self._instant += timedelta(seconds=1)
        return instant


class Order(Aggregate):
    name: str | None = field(max_length=50, default=None)
    placed_at: datetime.datetime = timestamp(on="create")
    updated_at: datetime.datetime = timestamp(on="save")


class Ticket(Aggregate):
    name: str | None = field(max_length=50, default=None)
    opened_at: datetime.datetime = timestamp(on="create", init=False)
    touched_at: datetime.datetime = timestamp(on="save", init=False)


class Shipment(Aggregate):
    name: str | None = field(max_length=50, default=None)
    placed_at: datetime.datetime = timestamp(on="create")

    @invariant.post
    def placed_in_the_past_year(self):
        if self.placed_at.year != T1.year:
            raise ValidationError({"placed_at": ["is outside the current year"]})


class Reading(Aggregate):
    name: str | None = field(max_length=50, default=None)
    stamped_at = DateTime(auto_now=True)
    refreshed_at: datetime.datetime = timestamp(on="save")

    @invariant.post
    def stamped_before_2031(self):
        if self.refreshed_at is not None and self.refreshed_at.year >= 2031:
            raise ValidationError({"refreshed_at": ["is past 2030"]})


class Gauge(Aggregate):
    name: str | None = field(max_length=50, default=None)
    refreshed_at: datetime.datetime = timestamp(on="save")

    @invariant.post
    def refreshed_before_2031(self):
        if self.refreshed_at.year >= 2031:
            raise ValidationError({"refreshed_at": ["is past 2030"]})


class Line(Entity, part_of="Basket"):
    sku: str | None = field(max_length=20, default=None)
    changed_at: datetime.datetime = timestamp(on="save")


class Basket(Aggregate):
    name: str | None = field(max_length=50, default=None)
    lines: list[Line] = field(default_factory=list)
    updated_at: datetime.datetime = timestamp(on="save")


class OrderBoard(Projection):
    order_id: str = auto(identifier=True)
    name: str | None = field(max_length=50, default=None)
    built_at: datetime.datetime = timestamp(on="create")
    refreshed_at: datetime.datetime = timestamp(on="save")


class Step(Entity, part_of="Journal"):
    note: str | None = field(max_length=20, default=None)
    changed_at: datetime.datetime = timestamp(on="save")


class JournalOpened(Event, part_of="Journal"):
    journal_id: str | None = None
    name: str | None = field(max_length=50, default=None)


class Journal(Aggregate, event_sourced=True):
    name: str | None = field(max_length=50, default=None)
    opened_at: datetime.datetime = timestamp(on="create")
    changed_at: datetime.datetime = timestamp(on="save")
    steps: list[Step] = field(default_factory=list)

    @apply
    def opened(self, event: JournalOpened) -> None:
        self.id = event.journal_id
        self.name = event.name


class Entry(Entity, part_of="Ledger"):
    note: str | None = field(max_length=20, default=None)
    changed_at: datetime.datetime = timestamp(on="save")


class LedgerOpened(Event, part_of="Ledger"):
    ledger_id: str | None = None
    name: str | None = field(max_length=50, default=None)


class Ledger(Aggregate, event_sourced=True, fact_events=True):
    name: str | None = field(max_length=50, default=None)
    opened_at: datetime.datetime = timestamp(on="create")
    entries: list[Entry] = field(default_factory=list)

    @apply
    def opened(self, event: LedgerOpened) -> None:
        self.id = event.ledger_id
        self.name = event.name


class Placed(Event, part_of=Order):
    order_id: str | None = None
    placed_at: datetime.datetime = timestamp(on="create")


class Place(Command, part_of=Order):
    order_id: str | None = None
    requested_at: datetime.datetime = timestamp(on="create")


class Delivery(Aggregate):
    delivery_id: str | None = None


class DeliveryBooked(Event, part_of=Delivery):
    delivery_id: str | None = None


class DeliveryMoved(Event, part_of=Delivery):
    delivery_id: str | None = None


class DeliveryFlow(ProcessManager, stream_categories=["test::delivery"]):
    delivery_id: str | None = None
    started_at: datetime.datetime = timestamp(on="create")
    moved_at: datetime.datetime = timestamp(on="save")

    @handle(DeliveryBooked, start=True, correlate="delivery_id")
    def on_booked(self, event: DeliveryBooked) -> None:
        self.delivery_id = event.delivery_id

    @handle(DeliveryMoved, correlate="delivery_id")
    def on_moved(self, event: DeliveryMoved) -> None:
        pass


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    for element in (
        Order,
        Ticket,
        Shipment,
        Reading,
        Gauge,
        Basket,
        Line,
        OrderBoard,
        Journal,
        Step,
        JournalOpened,
        Entry,
        LedgerOpened,
        Ledger,
        Placed,
        Place,
        Delivery,
        DeliveryBooked,
        DeliveryMoved,
        DeliveryFlow,
    ):
        test_domain.register(element)
    test_domain.init(traverse=False)


@pytest.fixture
def clock(test_domain):
    test_domain.clock = FrozenClock(T1)
    return test_domain.clock


class TestConstruction:
    def test_both_roles_hold_the_clock_time_before_save(self, clock):
        order = Order(name="a")

        assert order.placed_at == T1
        assert order.updated_at == T1

    def test_the_fill_reads_the_clock_once(self, test_domain):
        test_domain.clock = SteppingClock(T1)

        order = Order(name="a")

        assert order.placed_at == T1
        assert order.updated_at == T1

    def test_an_invariant_sees_the_filled_time(self, test_domain):
        test_domain.clock = FrozenClock(T1)
        assert Shipment(name="a").placed_at == T1

        test_domain.clock = FrozenClock(T1.replace(year=2025))
        with pytest.raises(ValidationError) as exc:
            Shipment(name="a")

        assert exc.value.messages == {"placed_at": ["is outside the current year"]}

    def test_passed_values_are_kept(self, clock):
        order = Order(name="a", placed_at=T0, updated_at=T0)

        assert order.placed_at == T0
        assert order.updated_at == T0

    def test_an_init_false_role_passed_to_the_constructor_raises(self, clock):
        with pytest.raises(TypeError, match="opened_at"):
            Ticket(name="t", opened_at=T0)

    def test_a_passed_none_raises_on_the_field(self, clock):
        with pytest.raises(ValidationError) as exc:
            Order(name="a", placed_at=None)

        assert "placed_at" in exc.value.messages


class TestSave:
    def test_a_load_keeps_the_stored_values(self, test_domain, clock):
        order = Order(name="a")
        ticket = Ticket(name="t")
        test_domain.repository_for(Order).add(order)
        test_domain.repository_for(Ticket).add(ticket)

        clock.advance(T2 - T1)
        loaded_order = test_domain.repository_for(Order).get(order.id)
        loaded_ticket = test_domain.repository_for(Ticket).get(ticket.id)

        assert loaded_order.placed_at == T1
        assert loaded_order.updated_at == T1
        assert loaded_ticket.opened_at == T1
        assert loaded_ticket.touched_at == T1

    def test_an_assigned_create_value_is_stored(self, test_domain, clock):
        order = Order(name="a")
        order.placed_at = T0
        test_domain.repository_for(Order).add(order)

        assert test_domain.repository_for(Order).get(order.id).placed_at == T0

    def test_save_refreshes_save_and_keeps_create(self, test_domain, clock):
        order = Order(name="a")
        clock.advance(T2 - T1)

        test_domain.repository_for(Order).add(order)

        stored = test_domain.repository_for(Order).get(order.id)
        assert stored.placed_at == T1
        assert stored.updated_at == T2
        assert order.updated_at == T2

    def test_an_update_overwrites_an_assigned_save_value(self, test_domain, clock):
        order = Order(name="a")
        test_domain.repository_for(Order).add(order)
        order.updated_at = T0
        clock.advance(T3 - T1)

        test_domain.repository_for(Order).add(order)

        stored = test_domain.repository_for(Order).get(order.id)
        assert stored.updated_at == T3
        assert stored.placed_at == T1

    def test_an_enricher_runs_after_the_refresh(self, test_domain, clock):
        seen = []

        def stamp_e(aggregate):
            if isinstance(aggregate, Order):
                seen.append(aggregate.updated_at)
                aggregate.updated_at = E

        test_domain.register_aggregate_enricher(stamp_e)
        order = Order(name="a")
        clock.advance(T2 - T1)

        test_domain.repository_for(Order).add(order)

        assert seen == [T2]
        assert test_domain.repository_for(Order).get(order.id).updated_at == E

    def test_the_refresh_shares_one_reading_with_auto_now(self, test_domain):
        test_domain.clock = SteppingClock(T1)
        reading = Reading(name="r")

        test_domain.repository_for(Reading).add(reading)

        stored = test_domain.repository_for(Reading).get(reading.id)
        assert stored.refreshed_at == T1 + timedelta(seconds=1)
        assert stored.stamped_at == stored.refreshed_at

    def test_a_failed_check_names_both_steps_in_the_location(self, test_domain):
        test_domain.clock = FrozenClock(T1.replace(year=2031))
        reading = Reading(name="r", refreshed_at=T1)

        with pytest.raises(ValidationError) as exc:
            test_domain.repository_for(Reading).add(reading)

        assert exc.value.location == (
            "auto_now stamping of stamped_at and timestamp refresh of "
            "refreshed_at on Reading"
        )

    def test_a_failed_check_names_the_refresh_in_the_location(self, test_domain):
        test_domain.clock = FrozenClock(T1.replace(year=2031))
        gauge = Gauge(name="g", refreshed_at=T1)

        with pytest.raises(ValidationError) as exc:
            test_domain.repository_for(Gauge).add(gauge)

        assert exc.value.location == "timestamp refresh of refreshed_at on Gauge"

    def test_apply_hooks_false_keeps_the_construction_time(self, test_domain, clock):
        order = Order(name="a")
        clock.advance(T2 - T1)
        dao = test_domain.repository_for(Order)._dao

        dao.save(order, apply_hooks=False)

        assert dao.get(order.id).updated_at == T1

    def test_a_child_entity_save_role_is_refreshed(self, test_domain, clock):
        basket = Basket(name="b", lines=[Line(sku="s")])
        test_domain.repository_for(Basket).add(basket)
        assert basket.lines[0].changed_at == T1

        clock.advance(T2 - T1)
        basket.lines[0].sku = "t"
        test_domain.repository_for(Basket).add(basket)

        stored = test_domain.repository_for(Basket).get(basket.id)
        assert stored.lines[0].changed_at == T2

    def test_adding_a_child_refreshes_the_save_role_of_the_aggregate(
        self, test_domain, clock
    ):
        repo = test_domain.repository_for(Basket)
        basket = Basket()
        repo.add(basket)

        clock.advance(T2 - T1)
        loaded = repo.get(basket.id)
        loaded.lines.append(Line())
        repo.add(loaded)

        assert repo.get(basket.id).updated_at == T2

    def test_a_database_projection_save_role_is_refreshed(self, test_domain, clock):
        board = OrderBoard(order_id="o1", name="a")
        clock.advance(T2 - T1)

        test_domain.repository_for(OrderBoard).add(board)

        stored = test_domain.repository_for(OrderBoard).get("o1")
        assert stored.built_at == T1
        assert stored.refreshed_at == T2


class TestEventSourced:
    def test_the_aggregate_and_its_child_build_without_a_value(self, clock):
        journal = Journal(name="j", steps=[Step(note="n")])

        with pytest.raises(IncorrectUsageError):
            journal.opened_at
        with pytest.raises(IncorrectUsageError):
            journal.changed_at
        with pytest.raises(IncorrectUsageError):
            journal.steps[0].changed_at

    def test_a_passed_none_raises(self, clock):
        with pytest.raises(TypeError, match="opened_at"):
            Journal(name="j", opened_at=None)
        with pytest.raises(TypeError, match="changed_at"):
            Step(note="n", changed_at=None)

    def test_a_save_raises_a_fact_event_with_the_event_times(self, test_domain, clock):
        ledger = Ledger(name="l", entries=[Entry(note="n")])
        ledger.raise_(LedgerOpened(ledger_id=ledger.id, name="l"))
        opened_time = ledger._events[-1]._metadata.headers.time

        test_domain.repository_for(Ledger).add(ledger)

        category = Ledger.meta_.stream_category
        facts = test_domain.event_store.read(f"{category}-fact-{ledger.id}")
        assert len(facts) == 1
        fact = facts[0].to_domain_object()
        assert fact.opened_at == opened_time
        # The constructor added the entry outside an ``@apply`` handler, so
        # no event set its time.
        assert len(fact.entries) == 1
        assert fact.entries[0].changed_at is None

    def test_a_snapshot_rebuilds_with_the_event_times(self, test_domain, clock):
        journal = Journal(name="j")
        journal.raise_(JournalOpened(journal_id=journal.id, name="j"))
        opened_time = journal._events[-1]._metadata.headers.time
        test_domain.repository_for(Journal).add(journal)
        test_domain.create_snapshot(Journal, journal.id)

        category = Journal.meta_.stream_category
        rebuilt = _aggregate_from_snapshot(
            test_domain.event_store,
            Journal,
            journal.id,
            f"{category}-{journal.id}",
            journal._version,
        )

        assert rebuilt is not None
        assert rebuilt.name == "j"
        assert rebuilt.opened_at == opened_time
        assert rebuilt.changed_at == opened_time


class TestMessageRebuild:
    def test_a_rebuilt_event_without_the_key_leaves_it_unset(self, clock):
        event = Placed(order_id="o1", _rebuild=True)

        assert event.placed_at is None

    def test_a_rebuilt_command_without_the_key_leaves_it_unset(self, clock):
        command = Place(order_id="o1", _rebuild=True)

        assert command.requested_at is None

    def test_a_built_event_and_command_take_the_clock_time(self, clock):
        assert Placed(order_id="o1").placed_at == T1
        assert Place(order_id="o1").requested_at == T1


class TestProcessManager:
    def test_start_fills_both_and_a_transition_refreshes_save(self, test_domain, clock):
        delivery_id = str(uuid4())
        DeliveryFlow._handle(DeliveryBooked(delivery_id=delivery_id))
        clock.advance(T2 - T1)

        DeliveryFlow._handle(DeliveryMoved(delivery_id=delivery_id))

        flow = DeliveryFlow._load_or_create(delivery_id, is_start=False)
        assert flow.started_at == T1
        assert flow.moved_at == T2

    def test_start_reads_the_clock_once(self, test_domain):
        test_domain.clock = SteppingClock(T1)
        delivery_id = str(uuid4())

        flow = DeliveryFlow._load_or_create(delivery_id, is_start=True)

        assert flow.started_at == T1
        assert flow.moved_at == T1
