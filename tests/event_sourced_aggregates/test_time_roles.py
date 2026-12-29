"""An event-sourced aggregate takes its ``timestamp(on=...)`` values from its events."""

import copy
import datetime
import logging
from datetime import UTC, timedelta
from uuid import uuid4

import pytest

from protean import Aggregate, Entity, Event, ValueObject, apply, atomic_change
from protean.core.entity import invariant
from protean.exceptions import IncorrectUsageError, ObjectNotFoundError, ValidationError
from protean.fields import field, timestamp
from tests.shared import FrozenClock

T1 = datetime.datetime(2026, 3, 1, 9, 30, tzinfo=UTC)
LATER = datetime.datetime(2031, 1, 1, tzinfo=UTC)
CHOSEN = datetime.datetime(2025, 6, 1, 12, 0, tzinfo=UTC)


class OrderPlaced(Event, part_of="Order"):
    order_id: str
    name: str
    placed_at: datetime.datetime | None = None


class OrderShipped(Event, part_of="Order"):
    order_id: str
    carrier: str


class ItemAdded(Event, part_of="Order"):
    order_id: str
    item_id: str
    name: str
    added_at: datetime.datetime | None = None


class ItemRenamed(Event, part_of="Order"):
    order_id: str
    item_id: str
    name: str
    renamed_at: datetime.datetime | None = None


class ItemRelabelled(Event, part_of="Order"):
    order_id: str
    item_id: str
    name: str
    renamed_at: datetime.datetime


class PartAttached(Event, part_of="Order"):
    order_id: str
    item_id: str
    label: str


class NoteWritten(Event, part_of="Order"):
    order_id: str
    text: str


class ItemPriced(Event, part_of="Order"):
    order_id: str
    added_at: datetime.datetime


class OrderRevised(Event, part_of="Order"):
    order_id: str
    revised_at: datetime.datetime


class ItemBackdated(Event, part_of="Order"):
    order_id: str
    item_id: str
    added_at: datetime.datetime


class PartRelabelled(Event, part_of="Order"):
    order_id: str
    item_id: str
    label: str


class PartDetached(Event, part_of="Order"):
    order_id: str
    item_id: str


class NoteTagged(Event, part_of="Order"):
    order_id: str
    tag: str


class ItemImported(Event, part_of="Order"):
    order_id: str
    name: str


class Tag(ValueObject):
    name: str | None = field(max_length=20, default=None)


class ItemDraft(ValueObject):
    name: str | None = field(max_length=50, default=None)
    added_at: datetime.datetime = timestamp(on="create")


class Part(Entity, part_of="OrderItem"):
    label: str | None = field(max_length=50, default=None)
    attached_at: datetime.datetime = timestamp(on="create")


class OrderItem(Entity, part_of="Order"):
    name: str | None = field(max_length=50, default=None)
    added_at: datetime.datetime = timestamp(on="create")
    updated_at: datetime.datetime = timestamp(on="save")
    parts: list[Part] = field(default_factory=list)


class Note(Entity, part_of="Order"):
    text: str | None = field(max_length=100, default=None)
    tag: Tag | None = None
    written_at: datetime.datetime = timestamp(on="create")
    revised_at: datetime.datetime = timestamp(on="save")


class Order(Aggregate, event_sourced=True):
    name: str | None = field(max_length=50, default=None)
    carrier: str | None = field(max_length=50, default=None)
    placed_at: datetime.datetime = timestamp(on="create")
    updated_at: datetime.datetime = timestamp(on="save")
    items: list[OrderItem] = field(default_factory=list)
    note: Note | None = None

    @invariant.post
    def carrier_is_known(self):
        if self.carrier == "nowhere":
            raise ValidationError({"carrier": ["is unknown"]})

    @classmethod
    def place(cls, name, placed_at=None):
        order = cls._create_new()
        order.raise_(OrderPlaced(order_id=order.id, name=name, placed_at=placed_at))
        return order

    @apply
    def placed(self, event: OrderPlaced):
        self.id = event.order_id
        self.name = event.name
        if event.placed_at is not None:
            self.placed_at = event.placed_at

    @apply
    def shipped(self, event: OrderShipped):
        self.carrier = event.carrier

    @apply
    def item_added(self, event: ItemAdded):
        item = OrderItem(id=event.item_id, name=event.name)
        if event.added_at is not None:
            item.added_at = event.added_at
        self.items.append(item)

    @apply
    def item_renamed(self, event: ItemRenamed):
        item = next((c for c in self.items if c.id == event.item_id), None)
        if item is None:
            raise ObjectNotFoundError("No linked entities matching criteria found")
        item.name = event.name
        if event.renamed_at is not None:
            item.updated_at = event.renamed_at

    @apply
    def item_relabelled(self, event: ItemRelabelled):
        item = next((c for c in self.items if c.id == event.item_id), None)
        if item is None:
            raise ObjectNotFoundError("No linked entities matching criteria found")
        item.updated_at = event.renamed_at
        item.name = event.name

    @apply
    def part_attached(self, event: PartAttached):
        item = next((c for c in self.items if c.id == event.item_id), None)
        if item is None:
            raise ObjectNotFoundError("No linked entities matching criteria found")
        item.parts.append(Part(label=event.label))

    @apply
    def note_written(self, event: NoteWritten):
        self.note = Note(text=event.text)

    @apply
    def item_priced(self, event: ItemPriced):
        self.items.append(OrderItem(name="priced", added_at=event.added_at))

    @apply
    def revised(self, event: OrderRevised):
        self.updated_at = event.revised_at

    @apply
    def item_backdated(self, event: ItemBackdated):
        next(
            item for item in self.items if item.id == event.item_id
        ).added_at = event.added_at

    @apply
    def part_relabelled(self, event: PartRelabelled):
        next(item for item in self.items if item.id == event.item_id).parts[
            0
        ].label = event.label

    @apply
    def part_detached(self, event: PartDetached):
        item = next((c for c in self.items if c.id == event.item_id), None)
        if item is None:
            raise ObjectNotFoundError("No linked entities matching criteria found")
        item.parts.remove(item.parts[0])

    @apply
    def note_tagged(self, event: NoteTagged):
        self.note.tag = Tag(name=event.tag)

    @apply
    def item_imported(self, event: ItemImported):
        self.items.append(OrderItem.from_value_object(ItemDraft(name=event.name)))


class ReceiptIssued(Event, part_of="Receipt"):
    receipt_id: str


class Receipt(Aggregate, event_sourced=True):
    issued_at: datetime.datetime = timestamp(on="create", frozen=True)
    entered_at: datetime.datetime = timestamp(on="create", init=False)

    @apply
    def issued(self, event: ReceiptIssued):
        self.id = event.receipt_id


class ParcelSent(Event, part_of="Parcel"):
    parcel_id: str


class Parcel(Aggregate, event_sourced=True):
    sent_at: datetime.datetime = timestamp(on="create")

    @invariant.pre
    def sent_in_the_past(self):
        if self.sent_at > LATER:
            raise ValidationError({"sent_at": ["is in the future"]})

    @apply
    def sent(self, event: ParcelSent):
        self.id = event.parcel_id


class Stamped(Aggregate, abstract=True):
    changed: datetime.datetime = timestamp(on="save")


class TaskOpened(Event, part_of="Task"):
    task_id: str


class Task(Stamped, event_sourced=True):
    changed: datetime.datetime | None = None

    @apply
    def opened(self, event: TaskOpened):
        self.id = event.task_id


class Ledger(Aggregate):
    opened_at: datetime.datetime = timestamp(on="create")


class TabOpened(Event, part_of="Tab"):
    tab_id: str
    name: str


class Tab(Aggregate, event_sourced=True, fact_events=True):
    name: str | None = field(max_length=50, default=None)
    opened_at: datetime.datetime = timestamp(on="create")
    updated_at: datetime.datetime = timestamp(on="save")

    @apply
    def opened(self, event: TabOpened):
        self.id = event.tab_id
        self.name = event.name


class ShelfBuilt(Event, part_of="Shelf"):
    shelf_id: str


class BookShelved(Event, part_of="Shelf"):
    shelf_id: str
    book_id: str
    name: str


class BookRenamed(Event, part_of="Shelf"):
    shelf_id: str
    book_id: str
    name: str


class BookRetitled(Event, part_of="Shelf"):
    shelf_id: str
    book_id: str
    name: str


class Book(Entity, part_of="Shelf"):
    name: str | None = field(max_length=50, default=None)
    updated_at: datetime.datetime = timestamp(on="save")


class Shelf(Aggregate, event_sourced=True):
    updated_at: datetime.datetime = timestamp(on="save")
    books: list[Book] = field(default_factory=list)

    @invariant.post
    def flagged_books_match_the_shelf(self):
        for book in self.books:
            if book.name == "flagged" and book.updated_at != self.updated_at:
                raise ValidationError({"books": ["a flagged book is out of date"]})

    @invariant.post
    def no_banned_books(self):
        if any(book.name == "banned" for book in self.books):
            raise ValidationError({"books": ["holds a banned book"]})

    @apply
    def built(self, event: ShelfBuilt):
        self.id = event.shelf_id

    @apply
    def shelved(self, event: BookShelved):
        self.books.append(Book(id=event.book_id, name=event.name))

    @apply
    def renamed(self, event: BookRenamed):
        next(b for b in self.books if b.id == event.book_id).name = event.name

    @apply
    def retitled(self, event: BookRetitled):
        book = next((c for c in self.books if c.id == event.book_id), None)
        if book is None:
            raise ObjectNotFoundError("No linked entities matching criteria found")
        try:
            with atomic_change(self):
                book.name = "banned"
        except ValidationError:
            pass
        book.name = event.name


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    for element in (Order, Receipt, Parcel, Tab, Task, Ledger, Shelf):
        test_domain.register(element)
    test_domain.register(Tag)
    test_domain.register(ItemDraft)
    test_domain.register(OrderItem)
    test_domain.register(Part)
    test_domain.register(Note)
    test_domain.register(Book)
    test_domain.register(OrderPlaced)
    test_domain.register(OrderShipped)
    test_domain.register(ItemAdded)
    test_domain.register(ItemRenamed)
    test_domain.register(ItemRelabelled)
    test_domain.register(PartAttached)
    test_domain.register(NoteWritten)
    test_domain.register(ItemPriced)
    test_domain.register(OrderRevised)
    test_domain.register(ItemBackdated)
    test_domain.register(PartRelabelled)
    test_domain.register(PartDetached)
    test_domain.register(NoteTagged)
    test_domain.register(ItemImported)
    test_domain.register(TaskOpened)
    test_domain.register(ReceiptIssued)
    test_domain.register(ParcelSent)
    test_domain.register(TabOpened)
    for event in (ShelfBuilt, BookShelved, BookRenamed, BookRetitled):
        test_domain.register(event)
    test_domain.init(traverse=False)


@pytest.fixture
def clock(test_domain):
    test_domain.clock = FrozenClock(T1)
    return test_domain.clock


def _tick(clock):
    clock.advance(timedelta(minutes=5))


def _time(event):
    return event._metadata.headers.time


def _without_time(event):
    meta = event._metadata
    untimed = meta.model_copy(
        update={"headers": meta.headers.model_copy(update={"time": None})}
    )
    object.__setattr__(event, "_metadata", untimed)
    assert _time(event) is None
    return event


def _rebuilds(test_domain, order):
    """Return the order rebuilt from its own events and loaded by the repository.

    The repository load runs on a later clock, so a value that came from the
    clock instead of an event shows up as a difference.
    """
    events = list(order._events)
    test_domain.repository_for(Order).add(order)
    test_domain.clock = FrozenClock(LATER)
    return (
        Order.from_events(events),
        test_domain.repository_for(Order).get(order.id),
    )


def _add_item(order, name="pen", added_at=None):
    item_id = str(uuid4())
    order.raise_(
        ItemAdded(order_id=order.id, item_id=item_id, name=name, added_at=added_at)
    )
    return item_id


def _item(order, item_id):
    return next(item for item in order.items if item.id == item_id)


class TestAggregateTimes:
    def test_the_first_event_sets_both_times(self, test_domain, clock):
        order = Order.place("o")
        placed = _time(order._events[-1])

        assert placed == T1
        assert order.placed_at == placed
        assert order.updated_at == placed
        for rebuilt in _rebuilds(test_domain, order):
            assert rebuilt.placed_at == placed
            assert rebuilt.updated_at == placed

    def test_a_second_event_moves_only_the_save_time(self, test_domain, clock):
        order = Order.place("o")
        placed = _time(order._events[-1])
        _tick(clock)

        order.raise_(OrderShipped(order_id=order.id, carrier="post"))
        shipped = _time(order._events[-1])

        assert shipped != placed
        assert order.placed_at == placed
        assert order.updated_at == shipped
        for rebuilt in _rebuilds(test_domain, order):
            assert rebuilt.placed_at == placed
            assert rebuilt.updated_at == shipped

    def test_a_handler_assignment_wins_over_the_event_time(self, test_domain, clock):
        order = Order.place("o", placed_at=CHOSEN)

        assert order.placed_at == CHOSEN
        for rebuilt in _rebuilds(test_domain, order):
            assert rebuilt.placed_at == CHOSEN

    def test_a_handler_assignment_of_the_save_time_wins(self, test_domain, clock):
        order = Order.place("o")
        _tick(clock)

        order.raise_(OrderRevised(order_id=order.id, revised_at=CHOSEN))

        assert order.updated_at == CHOSEN
        for rebuilt in _rebuilds(test_domain, order):
            assert rebuilt.updated_at == CHOSEN

    def test_an_event_without_a_time_keeps_the_times(self, clock):
        order = Order.place("o")
        placed = _time(order._events[-1])
        _tick(clock)
        order.raise_(OrderShipped(order_id=order.id, carrier="post"))
        shipped = _without_time(order._events[-1])

        rebuilt = Order.from_events([order._events[0], shipped])

        assert rebuilt.carrier == "post"
        assert rebuilt.placed_at == placed
        assert rebuilt.updated_at == placed

    def test_the_first_event_completes_on_a_new_aggregate(self, clock):
        order = Order._create_new()

        order.raise_(OrderPlaced(order_id=order.id, name="o"))

        assert order.placed_at == T1
        assert order.updated_at == T1

    def test_a_failed_post_invariant_restores_the_save_time(self, clock):
        order = Order.place("o")
        placed = _time(order._events[-1])
        _tick(clock)

        with pytest.raises(ValidationError):
            order.raise_(OrderShipped(order_id=order.id, carrier="nowhere"))

        assert order.updated_at == placed
        assert order.carrier is None

    def test_a_pre_invariant_that_reads_a_time_on_the_first_event_raises(self, clock):
        parcel = Parcel._create_new()

        with pytest.raises(IncorrectUsageError, match="sent_at"):
            parcel.raise_(ParcelSent(parcel_id=parcel.id))

    def test_a_fact_event_keeps_the_time_of_the_last_applied_event(
        self, test_domain, clock
    ):
        tab = Tab._create_new()
        tab.raise_(TabOpened(tab_id=tab.id, name="t"))
        opened = _time(tab._events[-1])
        test_domain.clock = FrozenClock(LATER)

        test_domain.repository_for(Tab).add(tab)

        category = Tab.meta_.stream_category
        facts = test_domain.event_store.read(f"{category}-fact-{tab.id}")
        assert len(facts) == 1
        fact = facts[0].to_domain_object()
        assert fact.updated_at == opened
        assert fact.opened_at == opened
        assert tab.updated_at == opened


class TestChildTimes:
    def test_an_added_item_takes_the_event_time(self, test_domain, clock):
        order = Order.place("o")
        _tick(clock)

        item_id = _add_item(order)
        added = _time(order._events[-1])

        assert _item(order, item_id).added_at == added
        assert _item(order, item_id).updated_at == added
        for rebuilt in _rebuilds(test_domain, order):
            assert _item(rebuilt, item_id).added_at == added
            assert _item(rebuilt, item_id).updated_at == added

    def test_an_earlier_item_keeps_its_time(self, test_domain, clock):
        order = Order.place("o")
        _tick(clock)
        first_id = _add_item(order, "pen")
        first = _time(order._events[-1])
        _tick(clock)

        second_id = _add_item(order, "ink")
        second = _time(order._events[-1])

        assert _item(order, first_id).added_at == first
        assert _item(order, second_id).added_at == second
        for rebuilt in _rebuilds(test_domain, order):
            assert _item(rebuilt, first_id).added_at == first
            assert _item(rebuilt, second_id).added_at == second

    def test_a_has_one_child_takes_the_event_time(self, test_domain, clock):
        order = Order.place("o")
        _tick(clock)

        order.raise_(NoteWritten(order_id=order.id, text="fragile"))
        written = _time(order._events[-1])

        assert order.note.written_at == written
        assert order.note.revised_at == written
        for rebuilt in _rebuilds(test_domain, order):
            assert rebuilt.note.written_at == written
            assert rebuilt.note.revised_at == written

    def test_a_value_object_assignment_moves_the_save_time(self, test_domain, clock):
        order = Order.place("o")
        _tick(clock)
        order.raise_(NoteWritten(order_id=order.id, text="fragile"))
        written = _time(order._events[-1])
        _tick(clock)

        order.raise_(NoteTagged(order_id=order.id, tag="red"))
        tagged = _time(order._events[-1])

        assert order.note.tag == Tag(name="red")
        assert order.note.written_at == written
        assert order.note.revised_at == tagged
        for rebuilt in _rebuilds(test_domain, order):
            assert rebuilt.note.written_at == written
            assert rebuilt.note.revised_at == tagged

    def test_an_item_from_a_value_object_takes_the_event_time(self, test_domain, clock):
        order = Order.place("o")
        _tick(clock)

        order.raise_(ItemImported(order_id=order.id, name="pen"))
        imported = _time(order._events[-1])

        assert len(order.items) == 1
        assert order.items[0].added_at == imported
        for rebuilt in _rebuilds(test_domain, order):
            assert len(rebuilt.items) == 1
            assert rebuilt.items[0].added_at == imported
            assert rebuilt.items[0].updated_at == imported

    def test_an_item_from_a_value_object_outside_a_handler_holds_no_time(self, clock):
        draft = ItemDraft(name="pen")
        assert draft.added_at == T1

        item = OrderItem.from_value_object(draft)

        assert item.name == "pen"
        with pytest.raises(IncorrectUsageError, match="added_at"):
            item.added_at

    def test_an_unset_has_one_child_reads_none(self, clock):
        order = Order.place("o")

        assert order.note is None

    def test_a_grandchild_takes_the_event_time(self, test_domain, clock):
        order = Order.place("o")
        _tick(clock)
        item_id = _add_item(order)
        added = _time(order._events[-1])
        _tick(clock)

        order.raise_(PartAttached(order_id=order.id, item_id=item_id, label="cap"))
        attached = _time(order._events[-1])

        item = _item(order, item_id)
        assert len(item.parts) == 1
        assert item.parts[0].attached_at == attached
        assert item.added_at == added
        assert item.updated_at == added
        for rebuilt in _rebuilds(test_domain, order):
            assert _item(rebuilt, item_id).parts[0].attached_at == attached
            assert _item(rebuilt, item_id).updated_at == added

    def test_a_grandchild_change_keeps_the_item_times(self, test_domain, clock):
        order = Order.place("o")
        _tick(clock)
        item_id = _add_item(order)
        added = _time(order._events[-1])
        _tick(clock)
        order.raise_(PartAttached(order_id=order.id, item_id=item_id, label="cap"))
        _tick(clock)

        order.raise_(PartRelabelled(order_id=order.id, item_id=item_id, label="lid"))
        _tick(clock)
        order.raise_(PartDetached(order_id=order.id, item_id=item_id))

        item = _item(order, item_id)
        assert item.parts == []
        assert item.updated_at == added
        for rebuilt in _rebuilds(test_domain, order):
            assert _item(rebuilt, item_id).parts == []
            assert _item(rebuilt, item_id).updated_at == added

    def test_a_create_time_assignment_keeps_the_item_save_time(
        self, test_domain, clock
    ):
        order = Order.place("o")
        _tick(clock)
        item_id = _add_item(order)
        added = _time(order._events[-1])
        _tick(clock)

        order.raise_(ItemBackdated(order_id=order.id, item_id=item_id, added_at=CHOSEN))

        assert _item(order, item_id).added_at == CHOSEN
        assert _item(order, item_id).updated_at == added
        for rebuilt in _rebuilds(test_domain, order):
            assert _item(rebuilt, item_id).added_at == CHOSEN
            assert _item(rebuilt, item_id).updated_at == added

    def test_an_assignment_before_the_add_wins(self, test_domain, clock):
        order = Order.place("o")
        _tick(clock)

        item_id = _add_item(order, added_at=CHOSEN)

        assert _item(order, item_id).added_at == CHOSEN
        for rebuilt in _rebuilds(test_domain, order):
            assert _item(rebuilt, item_id).added_at == CHOSEN

    def test_a_touched_item_moves_its_save_time(self, test_domain, clock):
        order = Order.place("o")
        _tick(clock)
        first_id = _add_item(order, "pen")
        _tick(clock)
        second_id = _add_item(order, "ink")
        second = _time(order._events[-1])
        _tick(clock)

        order.raise_(ItemRenamed(order_id=order.id, item_id=first_id, name="quill"))
        renamed = _time(order._events[-1])

        assert _item(order, first_id).updated_at == renamed
        assert _item(order, second_id).updated_at == second
        for rebuilt in _rebuilds(test_domain, order):
            assert _item(rebuilt, first_id).updated_at == renamed
            assert _item(rebuilt, second_id).updated_at == second

    def test_an_event_without_a_time_keeps_the_item_save_time(self, clock):
        order = Order.place("o")
        _tick(clock)
        item_id = _add_item(order, "pen")
        added = _time(order._events[-1])
        _tick(clock)
        order.raise_(ItemRenamed(order_id=order.id, item_id=item_id, name="quill"))
        renamed = _without_time(order._events[-1])

        rebuilt = Order.from_events([*order._events[:-1], renamed])

        assert _item(rebuilt, item_id).name == "quill"
        assert _item(rebuilt, item_id).updated_at == added

    def test_an_explicit_save_time_after_the_field_wins(self, test_domain, clock):
        order = Order.place("o")
        _tick(clock)
        item_id = _add_item(order)
        _tick(clock)

        order.raise_(
            ItemRenamed(
                order_id=order.id, item_id=item_id, name="quill", renamed_at=CHOSEN
            )
        )

        assert _item(order, item_id).updated_at == CHOSEN
        for rebuilt in _rebuilds(test_domain, order):
            assert _item(rebuilt, item_id).updated_at == CHOSEN

    def test_an_explicit_save_time_before_the_field_wins(self, test_domain, clock):
        order = Order.place("o")
        _tick(clock)
        item_id = _add_item(order)
        _tick(clock)

        order.raise_(
            ItemRelabelled(
                order_id=order.id, item_id=item_id, name="quill", renamed_at=CHOSEN
            )
        )

        assert _item(order, item_id).name == "quill"
        assert _item(order, item_id).updated_at == CHOSEN
        for rebuilt in _rebuilds(test_domain, order):
            assert _item(rebuilt, item_id).updated_at == CHOSEN


class TestConstructor:
    def test_an_order_built_without_times_raises_on_read(self, clock):
        order = Order(id=str(uuid4()))

        with pytest.raises(IncorrectUsageError, match="placed_at"):
            order.placed_at

    @pytest.mark.parametrize("value", [CHOSEN, None])
    def test_a_passed_time_raises(self, clock, value):
        with pytest.raises(TypeError, match="placed_at") as exc:
            Order(id=str(uuid4()), placed_at=value)
        assert "@apply" in str(exc.value)

    def test_a_passed_init_false_time_names_apply(self, clock):
        with pytest.raises(TypeError, match="entered_at") as exc:
            Receipt(id=str(uuid4()), entered_at=CHOSEN)
        assert "@apply" in str(exc.value)

    @pytest.mark.parametrize("value", [CHOSEN, None])
    def test_a_passed_child_time_raises(self, clock, value):
        with pytest.raises(TypeError, match="added_at") as exc:
            OrderItem(name="pen", added_at=value)
        assert "@apply" in str(exc.value)

    def test_a_passed_child_time_inside_a_handler_raises(self, clock):
        order = Order.place("o")

        with pytest.raises(TypeError, match="added_at") as exc:
            order.raise_(ItemPriced(order_id=order.id, added_at=CHOSEN))
        assert "@apply" in str(exc.value)


class TestAssignmentOutsideAHandler:
    def test_the_aggregate_time_refuses_and_keeps_its_value(self, test_domain, clock):
        order = Order.place("o")
        (rebuilt, _) = _rebuilds(test_domain, order)
        before = rebuilt.updated_at

        with pytest.raises(IncorrectUsageError, match="@apply"):
            rebuilt.updated_at = CHOSEN

        assert rebuilt.updated_at == before

    def test_the_child_time_refuses_and_keeps_its_value(self, test_domain, clock):
        order = Order.place("o")
        item_id = _add_item(order)
        (rebuilt, _) = _rebuilds(test_domain, order)
        item = _item(rebuilt, item_id)
        before = item.added_at

        with pytest.raises(IncorrectUsageError, match="@apply"):
            item.added_at = CHOSEN

        assert item.added_at == before

    def test_a_frozen_time_refuses_with_the_apply_message(self, clock):
        receipt = Receipt._create_new()
        receipt.raise_(ReceiptIssued(receipt_id=receipt.id))
        rebuilt = Receipt.from_events(list(receipt._events))

        with pytest.raises(IncorrectUsageError, match="@apply"):
            rebuilt.issued_at = CHOSEN

        assert rebuilt.issued_at == T1


class TestUnsetTimes:
    def test_a_new_aggregate_raises_on_read(self, clock):
        order = Order._create_new()

        with pytest.raises(IncorrectUsageError, match="placed_at"):
            order.placed_at
        with pytest.raises(IncorrectUsageError, match="updated_at"):
            order.updated_at

    def test_getattr_with_a_default_and_hasattr_raise(self, clock):
        order = Order._create_new()

        with pytest.raises(IncorrectUsageError):
            getattr(order, "placed_at", None)
        with pytest.raises(IncorrectUsageError):
            hasattr(order, "placed_at")

    def test_a_plain_field_over_an_inherited_time_reads_none(self, clock):
        task = Task._create_new()

        assert task.changed is None

    def test_an_unset_time_outside_event_sourcing_reads_none(self, clock):
        ledger = Ledger()
        ledger.__dict__["opened_at"] = None

        assert ledger.opened_at is None

    def test_a_deleted_time_raises_attribute_error(self, clock):
        ledger = Ledger()

        del ledger.opened_at

        with pytest.raises(AttributeError, match="opened_at"):
            ledger.opened_at
        assert getattr(ledger, "opened_at", "absent") == "absent"
        with pytest.raises(AttributeError, match="opened_at"):
            del ledger.opened_at

    def test_a_direct_write_goes_through_the_field(self, clock):
        ledger = Ledger()

        chosen = datetime.datetime(2030, 5, 5, tzinfo=UTC)

        object.__setattr__(ledger, "opened_at", chosen)

        assert ledger.__dict__["opened_at"] == chosen
        assert ledger.opened_at == chosen

    def test_internal_copies_read_the_unset_value(self, clock):
        order = Order._create_new()

        assert order.to_dict()["placed_at"] is None
        assert copy.deepcopy(order).id == order.id
        assert "Order" in repr(order)
        assert order == Order(id=order.id)


class TestSnapshots:
    @pytest.fixture
    def snapshotted(self, test_domain, clock):
        """Store an order past the snapshot threshold and return its id and full rebuild."""
        test_domain.config["snapshot_threshold"] = 2
        repo = test_domain.repository_for(Order)
        order = Order.place("o")
        repo.add(order)
        for name in ("pen", "ink", "nib"):
            _tick(clock)
            order = repo.get(order.id)
            _add_item(order, name)
            repo.add(order)

        _tick(clock)
        order = repo.get(order.id)
        order.raise_(OrderShipped(order_id=order.id, carrier="post"))
        repo.add(order)

        store = test_domain.event_store._adapter
        snapshot = store.get_last_stream_message(self._stream(order.id))
        assert snapshot is not None
        return order.id, self._full_rebuild(test_domain, order.id)

    @staticmethod
    def _stream(identifier):
        return f"{Order.meta_.stream_category}:snapshot-{identifier}"

    @staticmethod
    def _full_rebuild(test_domain, identifier):
        stream = f"{Order.meta_.stream_category}-{identifier}"
        events = [m.to_domain_object() for m in test_domain.event_store.read(stream)]
        return Order.from_events(events)

    @staticmethod
    def _assert_same_times(loaded, full):
        assert loaded.placed_at == full.placed_at
        assert loaded.updated_at == full.updated_at
        assert len(full.items) == 3
        for item in full.items:
            assert _item(loaded, item.id).added_at == item.added_at
            assert _item(loaded, item.id).updated_at == item.updated_at

    def _write_snapshot(self, test_domain, identifier, change):
        store = test_domain.event_store._adapter
        data = store.get_last_stream_message(self._stream(identifier))["data"]
        store.write_message(self._stream(identifier), "SNAPSHOT", change(data))

    @staticmethod
    def _discards(caplog, identifier):
        return [
            r
            for r in caplog.records
            if r.getMessage() == "snapshot_discarded"
            and getattr(r, "aggregate_id", None) == identifier
        ]

    def test_a_snapshot_load_matches_the_full_rebuild(self, test_domain, snapshotted):
        identifier, full = snapshotted
        test_domain.clock = FrozenClock(LATER)

        loaded = test_domain.repository_for(Order).get(identifier)

        self._assert_same_times(loaded, full)

    def test_an_invalid_snapshot_is_discarded(self, test_domain, snapshotted, caplog):
        identifier, full = snapshotted
        self._write_snapshot(
            test_domain, identifier, lambda data: {**data, "obsolete": "x"}
        )

        with caplog.at_level(logging.WARNING, logger="protean.snapshot"):
            loaded = test_domain.repository_for(Order).get(identifier)

        assert len(self._discards(caplog, identifier)) == 1
        self._assert_same_times(loaded, full)

    def test_a_snapshot_without_the_aggregate_time_is_discarded(
        self, test_domain, snapshotted, caplog
    ):
        identifier, full = snapshotted

        def drop_placed_at(data):
            return {k: v for k, v in data.items() if k != "placed_at"}

        self._write_snapshot(test_domain, identifier, drop_placed_at)

        with caplog.at_level(logging.WARNING, logger="protean.snapshot"):
            loaded = test_domain.repository_for(Order).get(identifier)

        assert len(self._discards(caplog, identifier)) == 1
        self._assert_same_times(loaded, full)

    def test_a_snapshot_without_a_child_time_is_discarded(
        self, test_domain, snapshotted, caplog
    ):
        identifier, full = snapshotted

        def drop_added_at(data):
            items = [dict(item) for item in data["items"]]
            assert len(items) == 3
            del items[0]["added_at"]
            return {**data, "items": items}

        self._write_snapshot(test_domain, identifier, drop_added_at)

        with caplog.at_level(logging.WARNING, logger="protean.snapshot"):
            loaded = test_domain.repository_for(Order).get(identifier)

        assert len(self._discards(caplog, identifier)) == 1
        self._assert_same_times(loaded, full)


class TestShelfTimes:
    @staticmethod
    def _shelf_with_a_book(clock):
        shelf = Shelf._create_new()
        shelf.raise_(ShelfBuilt(shelf_id=shelf.id))
        _tick(clock)
        book_id = str(uuid4())
        shelf.raise_(BookShelved(shelf_id=shelf.id, book_id=book_id, name="atlas"))
        return shelf, book_id

    def test_a_failed_inner_block_leaves_the_next_edit_on_the_event_time(
        self, test_domain, clock
    ):
        shelf, book_id = self._shelf_with_a_book(clock)
        _tick(clock)

        shelf.raise_(BookRetitled(shelf_id=shelf.id, book_id=book_id, name="globe"))
        retitled = _time(shelf._events[-1])

        book = next(b for b in shelf.books if b.id == book_id)
        assert book.name == "globe"
        assert book.updated_at == retitled
        rebuilt = Shelf.from_events(list(shelf._events))
        assert next(b for b in rebuilt.books if b.id == book_id).updated_at == retitled

    @pytest.fixture
    def snapshotted(self, test_domain, clock):
        """Store a shelf with a snapshot, then rename its book after the snapshot."""
        test_domain.config["snapshot_threshold"] = 2
        repo = test_domain.repository_for(Shelf)
        shelf, book_id = self._shelf_with_a_book(clock)
        repo.add(shelf)
        for name in ("almanac", "atlas"):
            _tick(clock)
            shelf = repo.get(shelf.id)
            shelf.raise_(BookRenamed(shelf_id=shelf.id, book_id=book_id, name=name))
            repo.add(shelf)
        shelf = repo.get(shelf.id)
        store = test_domain.event_store._adapter
        assert store.get_last_stream_message(self._stream(shelf.id)) is not None

        _tick(clock)
        shelf.raise_(BookRenamed(shelf_id=shelf.id, book_id=book_id, name="flagged"))
        renamed = _time(shelf._events[-1])
        repo.add(shelf)
        return shelf.id, book_id, renamed

    @staticmethod
    def _stream(identifier):
        return f"{Shelf.meta_.stream_category}:snapshot-{identifier}"

    def test_events_after_a_snapshot_replay_without_invariant_checks(
        self, test_domain, snapshotted
    ):
        identifier, book_id, renamed = snapshotted
        store = test_domain.event_store
        stream = f"{Shelf.meta_.stream_category}-{identifier}"
        latest = len(store.read(stream)) - 1

        for loaded in (
            test_domain.repository_for(Shelf).get(identifier),
            store.load_aggregate(Shelf, identifier, at_version=latest),
        ):
            assert loaded.updated_at == renamed
            assert (
                next(b for b in loaded.books if b.id == book_id).updated_at == renamed
            )
            assert loaded._disable_invariant_checks is False

    def test_a_snapshot_without_a_time_an_invariant_reads_is_discarded(
        self, test_domain, snapshotted, caplog
    ):
        identifier, book_id, renamed = snapshotted
        store = test_domain.event_store._adapter
        data = store.get_last_stream_message(self._stream(identifier))["data"]
        books = [{**book, "name": "flagged"} for book in data["books"]]
        stale = {k: v for k, v in {**data, "books": books}.items() if k != "updated_at"}
        store.write_message(self._stream(identifier), "SNAPSHOT", stale)

        with caplog.at_level(logging.WARNING, logger="protean.snapshot"):
            loaded = test_domain.repository_for(Shelf).get(identifier)

        assert any(r.getMessage() == "snapshot_discarded" for r in caplog.records)
        assert loaded.updated_at == renamed
        assert next(b for b in loaded.books if b.id == book_id).updated_at == renamed
