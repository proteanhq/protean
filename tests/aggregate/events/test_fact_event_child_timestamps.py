"""The fact event of a state-stored aggregate holds the child timestamps that the save stores (#3070)."""

import datetime
from datetime import UTC, timedelta

import pytest

from protean import Aggregate, Entity, Event
from protean.fields import field, timestamp
from tests.shared import FrozenClock

T0 = datetime.datetime(2026, 1, 1, 8, 0, tzinfo=UTC)
T1 = T0 + timedelta(hours=1)


class Order(Aggregate, fact_events=True):
    name: str | None = None
    items: list["Item"] = field(default_factory=list)
    note: "Note | None" = None

    def add_and_announce(self, item):
        self.items.append(item)
        self.raise_(ItemAdded(sku=item.sku))


class Item(Entity, part_of=Order):
    sku: str | None = None
    parts: list["Part"] = field(default_factory=list)
    created_at: datetime.datetime = timestamp(on="create")
    updated_at: datetime.datetime = timestamp(on="save")
    saved_at: datetime.datetime = timestamp(on="save")


class Part(Entity, part_of=Item):
    code: str | None = None
    created_at: datetime.datetime = timestamp(on="create")
    updated_at: datetime.datetime = timestamp(on="save")
    saved_at: datetime.datetime = timestamp(on="save")


class Note(Entity, part_of=Order):
    text: str | None = None
    created_at: datetime.datetime = timestamp(on="create")
    updated_at: datetime.datetime = timestamp(on="save")
    saved_at: datetime.datetime = timestamp(on="save")


class ItemAdded(Event, part_of=Order):
    sku: str | None = None


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    for element in (Order, Item, Part, Note, ItemAdded):
        test_domain.register(element)
    test_domain.init(traverse=False)


@pytest.fixture
def clock(test_domain, monkeypatch):
    clock = FrozenClock(T0)
    monkeypatch.setattr(test_domain, "clock", clock)
    return clock


@pytest.fixture
def repo(test_domain):
    return test_domain.repository_for(Order)


@pytest.fixture
def order(repo, clock):
    """Save an order with an item, a part and a note at ``T0``, and load it at ``T1``."""
    order = Order(
        name="a",
        items=[Item(sku="1", parts=[Part(code="p1")])],
        note=Note(text="n1"),
    )
    repo.add(order)
    clock.advance(timedelta(hours=1))
    return repo.get(order.id)


def facts(test_domain, order):
    messages = test_domain.event_store.read(f"test::order-fact-{order.id}")
    return [message.to_domain_object() for message in messages]


def times(child):
    return child.created_at, child.updated_at, child.saved_at


def item_of(order, sku):
    [item] = [item for item in order.items if item.sku == sku]
    return item


def part_of(order, code):
    [part] = [part for item in order.items for part in item.parts if part.code == code]
    return part


def test_a_new_aggregate_gives_the_stored_times_of_every_child(
    test_domain, repo, order
):
    [fact] = facts(test_domain, order)
    stored = repo.get(order.id)

    assert times(fact.items[0]) == times(stored.items[0]) == (T0, T0, T0)
    assert times(part_of(fact, "p1")) == times(part_of(stored, "p1")) == (T0, T0, T0)
    assert times(fact.note) == times(stored.note) == (T0, T0, T0)


def test_an_added_child_and_grandchild_have_their_stored_times(
    test_domain, repo, order
):
    order.items.append(Item(sku="2", parts=[Part(code="p2")]))
    repo.add(order)

    fact, stored = facts(test_domain, order)[-1], repo.get(order.id)
    assert times(item_of(fact, "2")) == times(item_of(stored, "2")) == (T1, T1, T1)
    assert times(part_of(fact, "p2")) == times(part_of(stored, "p2")) == (T1, T1, T1)


def test_an_edited_child_has_its_stored_times(test_domain, repo, order):
    order.items[0].sku = "9"
    repo.add(order)

    fact, stored = facts(test_domain, order)[-1], repo.get(order.id)
    assert times(item_of(fact, "9")) == times(item_of(stored, "9")) == (T0, T1, T1)
    # The save writes no row for the part, so its times stay.
    assert times(part_of(fact, "p1")) == times(part_of(stored, "p1")) == (T0, T0, T0)


def test_an_edited_grandchild_has_its_stored_times(test_domain, repo, order):
    order.items[0].parts[0].code = "p9"
    repo.add(order)

    fact, stored = facts(test_domain, order)[-1], repo.get(order.id)
    assert times(part_of(fact, "p9")) == times(part_of(stored, "p9")) == (T0, T1, T1)


def test_a_replaced_has_one_child_has_its_stored_times(test_domain, repo, order):
    order.note = Note(text="n2")
    repo.add(order)

    fact, stored = facts(test_domain, order)[-1], repo.get(order.id)
    assert fact.note.text == "n2"
    assert times(fact.note) == times(stored.note) == (T1, T1, T1)


def test_an_edited_has_one_child_has_its_stored_times(test_domain, repo, order):
    order.note.text = "n9"
    repo.add(order)

    fact, stored = facts(test_domain, order)[-1], repo.get(order.id)
    assert fact.note.text == "n9"
    assert times(fact.note) == times(stored.note) == (T0, T1, T1)


def test_an_own_event_in_the_same_save_keeps_both_event_ids_distinct(
    test_domain, repo, order
):
    order.add_and_announce(Item(sku="2"))
    repo.add(order)

    fact = facts(test_domain, order)[-1]
    [own] = test_domain.event_store.read(f"test::order-{order.id}")
    assert fact._metadata.domain.sequence_id == "1.2"
    assert fact._metadata.headers.id != own.metadata.headers.id
    assert times(item_of(fact, "2")) == (T1, T1, T1)
