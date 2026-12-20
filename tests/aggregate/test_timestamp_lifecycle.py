"""Protean fills ``timestamp(on=...)`` fields at construction and refreshes ``on="save"`` at each save."""

import datetime
from datetime import UTC, timedelta
from uuid import uuid4

import pytest

from protean import Aggregate, Entity, Event, ProcessManager, Projection, apply
from protean.core.entity import invariant
from protean.exceptions import ValidationError
from protean.fields import HasMany, Identifier, String, timestamp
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
    name: String(max_length=50)
    placed_at: datetime.datetime = timestamp(on="create")
    updated_at: datetime.datetime = timestamp(on="save")


class Ticket(Aggregate):
    name: String(max_length=50)
    opened_at: datetime.datetime = timestamp(on="create", init=False)
    touched_at: datetime.datetime = timestamp(on="save", init=False)


class Shipment(Aggregate):
    name: String(max_length=50)
    placed_at: datetime.datetime = timestamp(on="create")

    @invariant.post
    def placed_in_the_past_year(self):
        if self.placed_at.year != T1.year:
            raise ValidationError({"placed_at": ["is outside the current year"]})


class Line(Entity, part_of="Basket"):
    sku: String(max_length=20)
    changed_at: datetime.datetime = timestamp(on="save")


class Basket(Aggregate):
    name: String(max_length=50)
    lines = HasMany(Line)


class OrderBoard(Projection):
    order_id: Identifier(identifier=True)
    name: String(max_length=50)
    built_at: datetime.datetime = timestamp(on="create")
    refreshed_at: datetime.datetime = timestamp(on="save")


class Step(Entity, part_of="Journal"):
    note: String(max_length=20)
    changed_at: datetime.datetime = timestamp(on="save")


class JournalOpened(Event, part_of="Journal"):
    journal_id: Identifier()
    name: String(max_length=50)


class Journal(Aggregate, event_sourced=True):
    name: String(max_length=50)
    opened_at: datetime.datetime = timestamp(on="create")
    changed_at: datetime.datetime = timestamp(on="save")
    steps = HasMany(Step)

    @apply
    def opened(self, event: JournalOpened) -> None:
        self.name = event.name


class Delivery(Aggregate):
    delivery_id: Identifier()


class DeliveryBooked(Event, part_of=Delivery):
    delivery_id: Identifier()


class DeliveryMoved(Event, part_of=Delivery):
    delivery_id: Identifier()


class DeliveryFlow(ProcessManager, stream_categories=["test::delivery"]):
    delivery_id: Identifier()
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
        Basket,
        Line,
        OrderBoard,
        Journal,
        Step,
        JournalOpened,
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
        def stamp_e(aggregate):
            if isinstance(aggregate, Order):
                aggregate.updated_at = E

        test_domain.register_aggregate_enricher(stamp_e)
        order = Order(name="a")
        clock.advance(T2 - T1)

        test_domain.repository_for(Order).add(order)

        assert test_domain.repository_for(Order).get(order.id).updated_at == E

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

        assert journal.opened_at is None
        assert journal.changed_at is None
        assert journal.steps[0].changed_at is None

    def test_create_new_leaves_the_fields_unset(self, clock):
        journal = Journal._create_new()

        assert journal.opened_at is None
        assert journal.changed_at is None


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
