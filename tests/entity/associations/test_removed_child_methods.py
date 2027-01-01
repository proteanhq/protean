"""A child list changes through list calls, and its owner gains no generated method."""

import copy
import re
import subprocess
import sys

import pydantic
import pytest

from protean import Aggregate, Entity, Event, apply, atomic_change, invariant
from protean.exceptions import ValidationError
from protean.fields import auto, field
from protean.fields.association import _HasMany


class Part(Entity, part_of="OrderItem"):
    code: str


class OrderItem(Entity, part_of="Order"):
    sku: str
    parts: list[Part] = field(default_factory=list)


class Order(Aggregate):
    number: str
    items: list[OrderItem] = field(default_factory=list)

    @invariant.post
    def holds_at_most_two_items(self):
        if len(self.items) > 2:
            raise ValidationError({"items": ["An order holds at most two items"]})


class Catalog(Aggregate):
    items: list["CatalogItem"] = field(default_factory=list)

    def add_items(self, *skus: str) -> int:
        for sku in skus:
            self.items.append(CatalogItem(sku=sku))
        return len(self.items)


class CatalogItem(Entity, part_of=Catalog):
    sku: str


class Shelf(Aggregate):
    books: list["Book"] = field(default_factory=list)

    @invariant.post
    def holds_a_book(self):
        if not self.books:
            raise ValidationError({"books": ["A shelf holds a book"]})


class Book(Entity, part_of=Shelf):
    title: str


class EntryRecorded(Event, part_of="Ledger"):
    ledger_id: str
    label: str


class Ledger(Aggregate, event_sourced=True):
    ledger_id: str = auto(identifier=True)
    entries: list["Entry"] = field(default_factory=list)
    lines: list["Entry"] = field(default_factory=list, via="listed_in")

    def add_entries(self, *labels: str) -> int:
        return len(labels)

    @apply
    def on_recorded(self, event: EntryRecorded):
        self.ledger_id = event.ledger_id
        self.entries.append(Entry(label=event.label))


class Entry(Entity, part_of=Ledger):
    label: str


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    for element in (
        Order,
        OrderItem,
        Part,
        Catalog,
        CatalogItem,
        Shelf,
        Book,
        Ledger,
        Entry,
        EntryRecorded,
    ):
        test_domain.register(element)
    test_domain.init(traverse=False)


def _order(*skus):
    return Order(number="A-1", items=[OrderItem(sku=sku) for sku in skus])


def _skus(order):
    return [item.sku for item in order.items]


def _replayed_ledger():
    return Ledger.from_events([EntryRecorded(ledger_id="l-1", label="rent")])


COPIES = {
    "shallow": lambda source: source.model_copy(),
    "copy": copy.copy,
    "deep": copy.deepcopy,
    "updated": lambda source: source.model_copy(update={"number": "B-2"}),
    "updated-deep": lambda source: source.model_copy(
        update={"number": "B-2"}, deep=True
    ),
}


REMOVED = ["add_{}", "remove_{}", "get_one_from_{}", "filter_{}"]


class TestTheGeneratedMethodsAreGone:
    @pytest.mark.parametrize("name", REMOVED)
    def test_a_generated_name_raises_on_an_aggregate(self, name):
        order = _order("pen")

        with pytest.raises(
            AttributeError, match=f"no attribute '{name.format('items')}'"
        ):
            getattr(order, name.format("items"))

    @pytest.mark.parametrize("name", REMOVED)
    def test_a_generated_name_raises_on_a_loaded_entity(self, name, test_domain):
        order = Order(
            number="A-1", items=[OrderItem(sku="pen", parts=[Part(code="cap")])]
        )
        repo = test_domain.repository_for(Order)
        repo.add(order)
        item = repo.get(order.id).items[0]
        assert [part.code for part in item.parts] == ["cap"]

        with pytest.raises(
            AttributeError, match=f"no attribute '{name.format('parts')}'"
        ):
            getattr(item, name.format("parts"))

    @pytest.mark.parametrize("name", REMOVED)
    def test_a_generated_name_raises_on_a_replayed_aggregate(self, name):
        ledger = _replayed_ledger()
        assert [entry.label for entry in ledger.entries] == ["rent"]

        with pytest.raises(
            AttributeError, match=f"no attribute '{name.format('lines')}'"
        ):
            getattr(ledger, name.format("lines"))

    @pytest.mark.parametrize("make_copy", COPIES.values(), ids=COPIES)
    @pytest.mark.parametrize("name", REMOVED)
    def test_a_generated_name_raises_on_a_copied_aggregate(self, name, make_copy):
        copied = make_copy(_order("pen"))
        assert _skus(copied) == ["pen"]

        with pytest.raises(
            AttributeError, match=f"no attribute '{name.format('items')}'"
        ):
            getattr(copied, name.format("items"))

    @pytest.mark.parametrize("name", REMOVED)
    def test_a_generated_name_raises_on_a_copied_entity(self, name):
        copied = copy.copy(OrderItem(sku="pen", parts=[Part(code="cap")]))
        assert [part.code for part in copied.parts] == ["cap"]

        with pytest.raises(
            AttributeError, match=f"no attribute '{name.format('parts')}'"
        ):
            getattr(copied, name.format("parts"))

    @pytest.mark.parametrize("name", REMOVED)
    def test_assigning_a_generated_name_fails_as_an_undeclared_name_does(self, name):
        order = _order("pen")
        with pytest.raises(pydantic.ValidationError) as undeclared:
            order.undeclared_name = 1

        with pytest.raises(Exception) as generated:
            setattr(order, name.format("items"), 1)

        assert generated.type is undeclared.type
        assert name.format("items") not in vars(order)

    @pytest.mark.parametrize("name", ["add", "remove", "get", "filter"])
    def test_the_field_has_no_method_of_that_name(self, name):
        assert not hasattr(_HasMany, name)
        assert not hasattr(Order.__dict__["items"], name)

    @pytest.mark.parametrize(
        ("statement", "name"),
        [
            (
                "from protean import value_object_from_entity",
                "value_object_from_entity",
            ),
            (
                "from protean.fields import ValueObjectFromEntity",
                "ValueObjectFromEntity",
            ),
        ],
    )
    def test_importing_the_removed_value_object_forms_fails(self, statement, name):
        result = subprocess.run(
            [sys.executable, "-c", statement],
            capture_output=True,
            text=True,
            check=False,
        )

        assert result.returncode == 1
        assert re.search(f"ImportError: cannot import name '{name}'", result.stderr)


class TestAnAuthorDefinedMethodRuns:
    def test_it_keeps_its_arguments_and_return_value(self):
        """An author's ``add_items`` runs in place of a generated one (#2374)."""
        catalog = Catalog(items=[CatalogItem(sku="pen")])

        assert catalog.add_items("ink", "nib") == 3
        assert _skus(catalog) == ["pen", "ink", "nib"]
        assert "add_items" not in vars(catalog)

    def test_it_runs_on_a_loaded_aggregate(self, test_domain):
        catalog = Catalog()
        catalog.add_items("pen")
        repo = test_domain.repository_for(Catalog)
        repo.add(catalog)
        loaded = repo.get(catalog.id)

        assert loaded.add_items("ink") == 2
        assert "add_items" not in vars(loaded)

    def test_it_runs_on_a_replayed_aggregate(self):
        ledger = _replayed_ledger()

        assert ledger.add_entries("food", "fuel") == 2
        assert "add_entries" not in vars(ledger)

    @pytest.mark.parametrize(
        "make_copy",
        [
            copy.copy,
            lambda source: source.model_copy(update={"id": "c-2"}, deep=True),
        ],
        ids=["copy", "updated-deep"],
    )
    def test_it_runs_on_a_copied_aggregate(self, make_copy):
        copied = make_copy(Catalog(items=[CatalogItem(sku="pen")]))

        assert copied.add_items("ink") == 2
        assert _skus(copied) == ["pen", "ink"]
        assert "add_items" not in vars(copied)


class TestAListCallRunsTheInvariants:
    @pytest.mark.parametrize(
        "change",
        [
            lambda items, extra: items.append(extra),
            lambda items, extra: items.extend([extra]),
        ],
        ids=["append", "extend"],
    )
    def test_a_refused_item_leaves_the_list_as_it_was(self, change):
        order = _order("pen", "ink")

        with pytest.raises(ValidationError) as exc:
            change(order.items, OrderItem(sku="nib"))

        assert exc.value.messages == {"items": ["An order holds at most two items"]}
        assert _skus(order) == ["pen", "ink"]

    def test_a_refused_removal_leaves_the_list_as_it_was(self):
        shelf = Shelf(books=[Book(title="Emma")])

        with pytest.raises(ValidationError) as exc:
            shelf.books.remove(shelf.books[0])

        assert exc.value.messages == {"books": ["A shelf holds a book"]}
        assert [book.title for book in shelf.books] == ["Emma"]

    def test_the_check_waits_for_the_end_of_the_block(self):
        order = _order("pen", "ink")

        with atomic_change(order):
            order.items.append(OrderItem(sku="nib"))
            assert len(order.items) == 3
            order.items.remove(order.items[0])

        assert _skus(order) == ["ink", "nib"]

    def test_a_block_that_ends_with_three_items_fails(self):
        order = _order("pen", "ink")

        with pytest.raises(ValidationError):
            with atomic_change(order):
                order.items.append(OrderItem(sku="nib"))

        assert _skus(order) == ["pen", "ink"]
