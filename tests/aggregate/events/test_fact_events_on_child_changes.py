import threading

import pytest

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Entity,
    Event,
    handle,
    invariant,
)
from protean.core.unit_of_work import UnitOfWork
from protean.exceptions import ExpectedVersionError, ValidationError
from protean.fields import field
from protean.utils.globals import current_domain


class Order(Aggregate, fact_events=True):
    name: str | None = None
    items: list["Item"] = field(default_factory=list)

    @invariant.post
    def holds_at_most_three_items(self):
        if len(self.items) > 3:
            raise ValidationError({"items": ["An order holds at most three items"]})

    def add_and_announce(self, sku):
        self.items.append(Item(sku=sku))
        self.raise_(ItemAdded(order_id=self.id, sku=sku))


class Item(Entity, part_of=Order):
    sku: str | None = None
    parts: list["Part"] = field(default_factory=list)
    label: "Label | None" = None


class Part(Entity, part_of=Item):
    code: str | None = None


class Label(Entity, part_of=Item):
    text: str | None = None
    marks: list["Mark"] = field(default_factory=list)


class Mark(Entity, part_of=Label):
    symbol: str | None = None


class ItemAdded(Event, part_of=Order):
    order_id: str | None = None
    sku: str | None = None


class AddItem(Command, part_of=Order):
    order_id: str | None = None
    sku: str | None = None


class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(AddItem)
    def add_item(self, command):
        repo = current_domain.repository_for(Order)
        order = repo.get(command.order_id)
        order.add_and_announce(command.sku)
        repo.add(order)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    for element in (
        Order,
        Item,
        Part,
        Label,
        Mark,
        ItemAdded,
        AddItem,
        OrderCommandHandler,
    ):
        test_domain.register(element)
    test_domain.init(traverse=False)


@pytest.fixture
def repo(test_domain):
    return test_domain.repository_for(Order)


@pytest.fixture
def order(repo):
    order = Order(name="a", items=[Item(sku="1", parts=[Part(code="p1")])])
    repo.add(order)
    return order


def facts(test_domain, order):
    messages = test_domain.event_store.read(f"test::order-fact-{order.id}")
    return [message.to_domain_object() for message in messages]


def skus(fact):
    return sorted(item.sku for item in fact.items)


def test_adding_a_child_raises_a_fact_event(test_domain, repo, order):
    loaded = repo.get(order.id)
    loaded.items.append(Item(sku="2"))
    repo.add(loaded)

    events = facts(test_domain, order)
    assert len(events) == 2
    assert skus(events[1]) == ["1", "2"]


def test_removing_a_child_raises_a_fact_event(test_domain, repo, order):
    loaded = repo.get(order.id)
    loaded.items.remove(loaded.items[0])
    repo.add(loaded)

    events = facts(test_domain, order)
    assert len(events) == 2
    assert events[1].items == []


def test_adding_a_child_beside_an_own_event_raises_a_fact_event(
    test_domain, repo, order
):
    loaded = repo.get(order.id)
    loaded.add_and_announce("2")
    repo.add(loaded)

    events = facts(test_domain, order)
    assert len(events) == 2
    assert skus(events[1]) == ["1", "2"]
    assert len(test_domain.event_store.read(f"test::order-{order.id}")) == 1


def test_adding_and_removing_a_grandchild_raises_a_fact_event_each(
    test_domain, repo, order
):
    loaded = repo.get(order.id)
    loaded.items[0].parts.append(Part(code="p2"))
    repo.add(loaded)

    loaded = repo.get(order.id)
    loaded.items[0].parts.remove(
        next(p for p in loaded.items[0].parts if p.code == "p1")
    )
    repo.add(loaded)

    events = facts(test_domain, order)
    codes = [sorted(part.code for part in event.items[0].parts) for event in events]
    assert codes == [["p1"], ["p1", "p2"], ["p2"]]


def test_setting_and_clearing_a_nested_has_one_raises_a_fact_event_each(
    test_domain, repo, order
):
    loaded = repo.get(order.id)
    loaded.items[0].label = Label(text="fragile")
    repo.add(loaded)

    loaded = repo.get(order.id)
    loaded.items[0].label = None
    repo.add(loaded)

    events = facts(test_domain, order)
    assert len(events) == 3
    assert events[1].items[0].label.text == "fragile"
    assert events[2].items[0].label is None


def test_a_save_with_several_changes_raises_one_fact_event(test_domain, repo, order):
    loaded = repo.get(order.id)
    loaded.name = "b"
    loaded.items[0].sku = "9"
    loaded.items.append(Item(sku="2"))
    loaded.add_and_announce("3")
    repo.add(loaded)

    events = facts(test_domain, order)
    assert len(events) == 2
    assert events[1].name == "b"
    assert skus(events[1]) == ["2", "3", "9"]


def test_adding_one_child_and_removing_another_raises_one_fact_event(
    test_domain, repo, order
):
    loaded = repo.get(order.id)
    loaded.items.remove(loaded.items[0])
    loaded.items.append(Item(sku="2"))
    repo.add(loaded)

    events = facts(test_domain, order)
    assert len(events) == 2
    assert skus(events[1]) == ["2"]


def test_adding_a_child_under_a_has_one_child_raises_a_fact_event(
    test_domain, repo, order
):
    loaded = repo.get(order.id)
    loaded.items[0].label = Label(text="fragile")
    repo.add(loaded)

    loaded = repo.get(order.id)
    loaded.items[0].label.marks.append(Mark(symbol="!"))
    repo.add(loaded)

    events = facts(test_domain, order)
    assert len(events) == 3
    assert [mark.symbol for mark in events[2].items[0].label.marks] == ["!"]


def test_saving_the_same_instance_again_raises_no_fact_event(test_domain, repo, order):
    loaded = repo.get(order.id)
    loaded.items.append(Item(sku="2", parts=[Part(code="p2")]))
    repo.add(loaded)
    repo.add(loaded)

    assert len(facts(test_domain, order)) == 2
    assert repo.get(order.id)._version == 1


def test_a_save_with_no_change_raises_no_fact_event(test_domain, repo, order):
    repo.add(repo.get(order.id))

    assert len(facts(test_domain, order)) == 1


def test_a_child_added_and_removed_before_the_save_raises_no_fact_event(
    test_domain, repo, order
):
    loaded = repo.get(order.id)
    item = Item(sku="2")
    loaded.items.append(item)
    loaded.items.remove(item)
    repo.add(loaded)

    assert len(facts(test_domain, order)) == 1


def test_fact_events_of_successive_adds_have_distinct_ids(test_domain, repo, order):
    for sku in ("2", "3"):
        loaded = repo.get(order.id)
        loaded.items.append(Item(sku=sku))
        repo.add(loaded)

    sequence_ids = [
        event._metadata.domain.sequence_id for event in facts(test_domain, order)
    ]
    assert sequence_ids == ["0.1", "1.1", "2.1"]


def test_two_adds_cannot_together_break_an_invariant(test_domain, repo, order):
    loaded = repo.get(order.id)
    loaded.items.append(Item(sku="2"))
    repo.add(loaded)
    first, second = repo.get(order.id), repo.get(order.id)

    first.items.append(Item(sku="3"))
    repo.add(first)
    second.items.append(Item(sku="4"))
    with pytest.raises(ExpectedVersionError):
        repo.add(second)

    stored = repo.get(order.id)
    assert sorted(item.sku for item in stored.items) == ["1", "2", "3"]
    assert skus(facts(test_domain, order)[-1]) == ["1", "2", "3"]


def test_a_handler_retries_an_add_that_lost_the_race(
    test_domain, repo, order, monkeypatch
):
    add_and_announce = Order.add_and_announce
    attempts = []

    def add_from_another_request():
        with test_domain.domain_context():
            other = repo.get(order.id)
            other.items.append(Item(sku="2"))
            repo.add(other)

    def racing(self, sku):
        attempts.append(sku)
        if len(attempts) == 1:
            thread = threading.Thread(target=add_from_another_request)
            thread.start()
            thread.join(timeout=30)
            assert not thread.is_alive()
        add_and_announce(self, sku)

    monkeypatch.setattr(Order, "add_and_announce", racing)

    test_domain.process(AddItem(order_id=order.id, sku="3"), asynchronous=False)

    assert attempts == ["3", "3"]
    assert sorted(item.sku for item in repo.get(order.id).items) == ["1", "2", "3"]
    assert skus(facts(test_domain, order)[-1]) == ["1", "2", "3"]


def test_a_rolled_back_add_raises_one_fact_event_when_saved_again(
    test_domain, repo, order
):
    loaded = repo.get(order.id)
    loaded.items.append(Item(sku="2"))
    with pytest.raises(RuntimeError), UnitOfWork():
        repo.add(loaded)
        raise RuntimeError("fail after the save")
    assert len(facts(test_domain, order)) == 1

    repo.add(loaded)

    events = facts(test_domain, order)
    assert len(events) == 2
    assert skus(events[1]) == ["1", "2"]
