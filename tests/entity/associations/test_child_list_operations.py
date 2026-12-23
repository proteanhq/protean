"""Child list calls record each change on the parent and undo a change that fails."""

import copy
import datetime
import pickle

import pytest

from protean import Aggregate, Entity, Event, atomic_change, invariant
from protean.core.aggregate import apply
from protean.exceptions import (
    IncorrectUsageError,
    NotSupportedError,
    ValidationError,
)
from protean.fields import HasMany, Identifier, String, field, timestamp
from protean.utils.globals import current_domain


class Part(Entity, part_of="OrderItem"):
    name: str


class OrderItem(Entity, part_of="Order"):
    sku: str
    parts: list[Part] = field(default_factory=list)


class Order(Aggregate):
    customer: str = "Ann"
    items: list[OrderItem] = field(default_factory=list)

    @invariant.pre
    def count_the_pre_checks(self):
        checks.append("pre")

    @invariant.post
    def holds_two_items_at_most(self):
        checks.append("post")
        if len(self.items) > 2:
            raise ValidationError({"_entity": ["An order holds two items at most"]})

    @invariant.post
    def keeps_the_pinned_item(self):
        if self.customer == "Pinned" and "keep" not in skus(self):
            raise ValidationError({"_entity": ["An order keeps its pinned item"]})


class Line(Entity, part_of="Cart"):
    sku: String()


class Cart(Aggregate):
    lines = HasMany("Line")


class RequiredItem(Entity, part_of="RequiredOrder"):
    sku: str


class RequiredOrder(Aggregate):
    items: list[RequiredItem]


class LimitedItem(Entity, part_of="LimitedOrder"):
    sku: str


class LimitedOrder(Aggregate):
    items: list[LimitedItem] = field(default_factory=list, max_length=2)


class InvoiceLine(Entity, part_of="Invoice"):
    sku: str


class Invoice(Aggregate):
    lines: list[InvoiceLine] = field(frozen=True)


# ``"pre"`` or ``"post"`` for each run of the two ``Order`` invariants that count.
checks: list[str] = []


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    for element in (
        Order,
        OrderItem,
        Part,
        Cart,
        Line,
        RequiredOrder,
        RequiredItem,
        LimitedOrder,
        LimitedItem,
        Invoice,
        InvoiceLine,
    ):
        test_domain.register(element)
    test_domain.init(traverse=False)
    checks.clear()


def skus(order):
    return [item.sku for item in order.items]


def changes(entity, name="items"):
    """Return the recorded changes as ``(added, updated, removed)`` lists of children."""
    record = entity._temp_cache.get(name)
    if record is None:
        return [], [], []
    return (
        list(record.added.values()),
        list(record.updated.values()),
        list(record.removed.values()),
    )


def store(aggregate):
    current_domain.repository_for(type(aggregate)).add(aggregate)
    return load(aggregate)


def load(aggregate):
    return current_domain.repository_for(type(aggregate)).get(aggregate.id)


def stored_skus(child_cls):
    records = current_domain.repository_for(child_cls)._dao.query.all().items
    return sorted(record.sku for record in records)


def stored_order(*names, customer="Ann"):
    return store(
        Order(customer=customer, items=[OrderItem(sku=name) for name in names])
    )


class TestReading:
    @pytest.mark.parametrize(
        ("aggregate_cls", "name"), [(Order, "items"), (Cart, "lines")]
    )
    def test_a_child_list_is_a_list_that_stays_the_same_object(
        self, aggregate_cls, name
    ):
        children = getattr(aggregate_cls(), name)

        assert isinstance(children, list)
        assert type(children) is not list

        aggregate = aggregate_cls()
        assert getattr(aggregate, name) is getattr(aggregate, name)

    def test_a_loaded_list_is_the_recording_list(self):
        order = stored_order("a")

        assert type(order.items) is not list
        assert type(order.items) is type(Order().items)
        assert order.items is order.items
        assert changes(order) == ([], [], [])

    def test_a_reference_sees_every_later_change(self):
        order = Order()
        items = order.items
        a, b, c = (OrderItem(sku=name) for name in "abc")

        items.append(a)
        assert a in items
        assert order.items is items

        order.add_items(b)
        assert items == [a, b]
        order.remove_items(a)
        assert items == [b]
        order.items = [c]
        assert items == [c]
        assert order.items is items

    def test_to_dict_holds_the_children(self):
        order = Order()
        order.items.append(OrderItem(sku="a"))

        assert [item["sku"] for item in order.to_dict()["items"]] == ["a"]

    def test_slices_and_concatenation_return_plain_lists(self):
        order = Order(items=[OrderItem(sku="a")])
        others = [OrderItem(sku="b")]

        assert type(order.items) is not list
        assert type(order.items[:]) is list
        assert type(order.items + others) is list
        assert skus(order) == ["a"]


class TestRecordedCalls:
    def test_an_appended_child_is_saved_with_its_link(self):
        order = Order()
        item = OrderItem(sku="A-1")

        order.items.append(item)

        assert changes(order) == ([item], [], [])
        loaded = store(order)
        assert skus(loaded) == ["A-1"]
        assert loaded.items[0].order_id == order.id

    def test_a_save_stores_what_the_list_holds(self):
        order = stored_order("a", "b")
        a, b = sorted(order.items, key=lambda item: item.sku)
        order.items.remove(a)
        assert changes(order) == ([], [], [a])

        order.items.extend([OrderItem(sku="c")])
        assert order.items.pop() is not b
        order.items += [OrderItem(sku="d")]

        assert skus(order) == ["b", "d"]
        assert sorted(skus(store(order))) == ["b", "d"]
        assert stored_skus(OrderItem) == ["b", "d"]

    def test_clear_deletes_the_stored_children(self):
        order = stored_order("a", "b")

        order.items.clear()

        assert [item.sku for item in changes(order)[2]] == ["a", "b"]
        assert skus(store(order)) == []
        assert stored_skus(OrderItem) == []

    def test_del_of_an_index_deletes_the_stored_child(self):
        order = stored_order("a", "b")
        first, second = order.items

        del order.items[0]

        assert changes(order) == ([], [], [first])
        assert skus(store(order)) == [second.sku]
        assert stored_skus(OrderItem) == [second.sku]

    def test_del_of_a_slice_records_each_child(self):
        order = stored_order("a", "b")
        first, second = order.items

        del order.items[0:2]

        assert changes(order) == ([], [], [first, second])
        assert order.items == []

    def test_pop_returns_the_child_at_the_index(self):
        order = stored_order("a", "b")
        first, second = order.items

        assert order.items.pop(0) is first

        assert changes(order) == ([], [], [first])
        assert order.items == [second]

    def test_removing_an_unsaved_child_leaves_no_delete(self):
        order = Order()
        item = OrderItem(sku="a")
        order.items.append(item)
        assert changes(order) == ([item], [], [])

        order.items.remove(item)

        assert changes(order) == ([], [], [])
        assert skus(store(order)) == []

    def test_a_stored_child_can_be_removed_and_added_again(self):
        order = stored_order("a")
        item = order.items.pop()
        assert changes(order) == ([], [], [item])

        order.items.append(item)

        assert skus(store(order)) == ["a"]
        assert stored_skus(OrderItem) == ["a"]

    def test_remove_matches_a_separately_loaded_copy(self):
        order = stored_order("a", "b")
        held = order.items[0]
        loaded_copy = next(item for item in load(order).items if item == held)
        assert loaded_copy is not held

        order.items.remove(loaded_copy)

        assert held not in order.items
        assert changes(order)[2][0] is held

    def test_calls_that_change_nothing_record_nothing(self):
        order = Order()
        checks.clear()

        order.items.extend([])
        order.items += []
        order.items.clear()
        del order.items[3:5]

        assert changes(order) == ([], [], [])
        assert checks == []

    def test_generated_methods_and_list_calls_share_one_record(self):
        order = Order()
        a, b = OrderItem(sku="a"), OrderItem(sku="b")

        order.add_items(a)
        order.items.append(b)

        assert changes(order) == ([a, b], [], [])

    def test_the_generated_remove_accepts_the_live_list(self):
        order = Order(items=[OrderItem(sku="a"), OrderItem(sku="b")])

        order.remove_items(order.items)

        assert order.items == []
        assert changes(order) == ([], [], [])

    def test_a_nested_list_records_on_its_own_parent(self):
        order = stored_order("a")
        order.items[0].parts.append(Part(name="bolt"))

        loaded = store(order)

        assert [part.name for part in loaded.items[0].parts] == ["bolt"]

    def test_removing_a_stored_child_deletes_its_own_children(self):
        order = store(Order(items=[OrderItem(sku="a", parts=[Part(name="bolt")])]))
        parts = current_domain.repository_for(Part)._dao
        assert parts.query.all().total == 1

        order.items.pop()
        store(order)

        assert stored_skus(OrderItem) == []
        assert parts.query.all().total == 0

    def test_a_list_call_on_a_saved_order_is_recorded_after_the_save(self):
        order = Order()
        order.items.append(OrderItem(sku="a"))
        store(order)

        order.items.append(OrderItem(sku="b"))
        store(order)
        order.items.pop(0)

        assert skus(store(order)) == ["b"]


class TestChecks:
    def test_each_call_runs_the_checks_once(self):
        order = Order()
        a, b, c = (OrderItem(sku=name) for name in "abc")

        for call in (
            lambda: order.items.append(a),
            lambda: order.items.extend([b]),
            lambda: order.items.remove(a),
            lambda: order.items.pop(),
            lambda: setattr(order, "items", [b, c]),
            lambda: order.items.clear(),
        ):
            checks.clear()
            call()
            assert checks == ["pre", "post"]

        checks.clear()
        order.items += [a]
        assert checks == ["pre", "post"]

    def test_a_refused_append_restores_list_record_and_link(self):
        order = Order()
        a, b, c = (OrderItem(sku=name) for name in "abc")
        order.items.extend([a, b])
        before = order.items

        with pytest.raises(ValidationError) as exc:
            order.items.append(c)

        assert exc.value.messages == {"_entity": ["An order holds two items at most"]}
        assert order.items is before
        assert before == [a, b]
        assert changes(order) == ([a, b], [], [])
        assert c.order_id is None
        assert c._root is not order

    def test_a_refused_extend_runs_the_check_once(self):
        order = Order()
        checks.clear()

        with pytest.raises(ValidationError):
            order.items.extend([OrderItem(sku=name) for name in "abc"])

        assert checks == ["pre", "post"]
        assert order.items == []
        assert changes(order) == ([], [], [])

    @pytest.mark.parametrize(
        "take_out",
        [
            lambda order: order.items.remove(order.items[0]),
            lambda order: order.items.pop(0),
            lambda order: order.items.clear(),
            lambda order: order.items.__delitem__(0),
            lambda order: order.items.__delitem__(slice(0, 1)),
            lambda order: setattr(order, "items", [OrderItem(sku="new")]),
        ],
        ids=["remove", "pop", "clear", "del_index", "del_slice", "assignment"],
    )
    @pytest.mark.parametrize("in_block", [False, True], ids=["alone", "in_block"])
    def test_a_refused_removal_restores_the_child_and_its_children(
        self, take_out, in_block
    ):
        order = Order(
            customer="Pinned",
            items=[OrderItem(sku="keep", parts=[Part(name="bolt")])],
        )
        order = store(order)
        item = order.items[0]
        assert [part.name for part in item.parts] == ["bolt"]
        removed = [item]

        with pytest.raises(ValidationError) as exc:
            if in_block:
                with atomic_change(order):
                    take_out(order)
                    removed = changes(order)[2]
                    item.parts.clear()
            else:
                take_out(order)

        assert removed == [item]
        assert exc.value.messages == {"_entity": ["An order keeps its pinned item"]}
        assert len(order.items) == 1
        assert order.items[0] is item
        assert [part.name for part in item.parts] == ["bolt"]
        assert changes(order) == ([], [], [])
        assert changes(item, "parts") == ([], [], [])

    def test_a_valid_append_after_a_refused_one_is_recorded(self):
        order = Order(items=[OrderItem(sku="a"), OrderItem(sku="b")])
        before = order.items
        with pytest.raises(ValidationError):
            order.items.append(OrderItem(sku="c"))
        order.items.pop()

        valid = OrderItem(sku="d")
        order.items.append(valid)

        assert type(before) is not list
        assert type(order.items) is type(before)
        assert valid in changes(order)[0]

    def test_a_block_defers_the_checks_to_its_exit(self):
        order = Order()
        items = [OrderItem(sku=name) for name in "abc"]

        with atomic_change(order):
            checks.clear()
            for item in items:
                order.items.append(item)
            order.items.remove(items[0])
            assert checks == []

        assert checks == ["post"]
        assert order.items == items[1:]
        assert changes(order) == (items[1:], [], [])

    def test_a_block_that_fails_at_exit_restores_everything(self):
        a = OrderItem(sku="a")
        order = Order(items=[a])
        items = order.items
        added = [OrderItem(sku=name) for name in "bcd"]

        with pytest.raises(ValidationError):
            with atomic_change(order):
                order.items.extend(added)
                order.items.remove(a)
                in_block = changes(order)

        assert in_block == (added, [], [])
        assert order.items is items
        assert items == [a]
        assert changes(order) == ([a], [], [])
        assert [item.order_id for item in added] == [None, None, None]

    def test_a_list_first_read_in_an_undone_block_still_records(self):
        order = stored_order("a")
        with pytest.raises(ValidationError):
            with atomic_change(order):
                items = order.items
                items.extend([OrderItem(sku="b"), OrderItem(sku="c")])

        items.append(OrderItem(sku="d"))

        assert order.items is items
        assert skus(order) == ["a", "d"]
        assert sorted(skus(store(order))) == ["a", "d"]


class TestRefusedOperations:
    @pytest.fixture
    def order(self):
        return stored_order("a")

    def assert_unchanged(self, order):
        assert skus(order) == ["a"]
        assert changes(order) == ([], [], [])

    @pytest.mark.parametrize(
        "place",
        [
            lambda items, item: items.insert(0, item),
            lambda items, item: items.__setitem__(0, item),
            lambda items, item: items.__setitem__(slice(0, 1), [item]),
        ],
        ids=["insert", "index", "slice"],
    )
    def test_placing_a_child_names_append(self, order, place):
        with pytest.raises(NotSupportedError, match="`append`"):
            place(order.items, OrderItem(sku="b"))

        self.assert_unchanged(order)

    @pytest.mark.parametrize(
        "reorder",
        [lambda items: items.sort(key=lambda i: i.sku), lambda items: items.reverse()],
        ids=["sort", "reverse"],
    )
    def test_reordering_names_sorted(self, order, reorder):
        with pytest.raises(NotSupportedError) as exc:
            reorder(order.items)

        assert "sorted(order.items, key=...)" in str(exc.value)
        self.assert_unchanged(order)

    def test_repeating_the_list_raises(self, order):
        with pytest.raises(NotSupportedError, match="cannot repeat"):
            order.items *= 2

        self.assert_unchanged(order)

    def test_removing_a_missing_child_raises_value_error(self, order):
        with pytest.raises(ValueError, match="is not in `Order.items`"):
            order.items.remove(OrderItem(sku="a"))

        self.assert_unchanged(order)

    def test_a_missing_index_raises_index_error(self, order):
        with pytest.raises(IndexError):
            order.items.pop(5)
        with pytest.raises(IndexError):
            del order.items[5]
        with pytest.raises(IndexError):
            Order().items.pop()

        self.assert_unchanged(order)

    @pytest.mark.parametrize(
        "change",
        [
            lambda order, item: order.items.append(item),
            lambda order, item: order.items.extend([item]),
            lambda order, item: order.items.__iadd__([item]),
            lambda order, item: setattr(order, "items", [item]),
        ],
        ids=["append", "extend", "iadd", "assignment"],
    )
    def test_another_object_with_a_held_identity_raises(self, order, change):
        twin = OrderItem(id=order.items[0].id, sku="twin")

        with pytest.raises(IncorrectUsageError, match="Change that child in place"):
            change(order, twin)

        self.assert_unchanged(order)

    @pytest.mark.parametrize(
        "change",
        [
            lambda order, item: order.items.append(item),
            lambda order, item: order.items.extend([item]),
            lambda order, item: order.items.__iadd__([item]),
        ],
        ids=["append", "extend", "iadd"],
    )
    def test_adding_a_held_child_raises(self, order, change):
        with pytest.raises(IncorrectUsageError, match="is already in `Order.items`"):
            change(order, order.items[0])

        self.assert_unchanged(order)

    @pytest.mark.parametrize(
        "change",
        [
            lambda order, items: order.items.extend(items),
            lambda order, items: order.items.__iadd__(items),
            lambda order, items: setattr(order, "items", items),
        ],
        ids=["extend", "iadd", "assignment"],
    )
    def test_a_batch_with_one_identity_twice_names_it(self, change):
        order = Order()
        child = OrderItem(sku="c")

        with pytest.raises(IncorrectUsageError, match=child.id):
            change(order, [child, child])

        assert order.items == []
        assert changes(order) == ([], [], [])

    def test_an_item_of_another_type_raises(self, order):
        with pytest.raises(ValidationError, match="is not of type 'OrderItem'"):
            order.items.append(Line(sku="b"))

        self.assert_unchanged(order)


class TestAssignment:
    def test_an_assignment_records_only_the_difference(self):
        order = stored_order("a", "b")
        a, b = order.items
        c = OrderItem(sku="c")

        order.items = [b, c]

        assert changes(order) == ([c], [], [a])
        assert sorted(skus(store(order))) == sorted([b.sku, "c"])
        assert stored_skus(OrderItem) == sorted([b.sku, "c"])

    def test_a_refused_assignment_restores_list_and_record(self):
        a = OrderItem(sku="keep")
        order = Order(customer="Pinned", items=[a])

        with pytest.raises(ValidationError):
            order.items = [OrderItem(sku="c")]

        assert order.items == [a]
        assert changes(order) == ([a], [], [])

    def test_adding_with_iadd_records_one_add(self):
        order = stored_order("a")
        b = OrderItem(sku="b")

        order.items += [b]

        assert changes(order) == ([b], [], [])

    def test_assigning_the_held_list_changes_nothing(self):
        order = stored_order("a")
        items = order.items
        order.state_.mark_saved()
        checks.clear()

        order.items = order.items

        assert order.items is items
        assert changes(order) == ([], [], [])
        assert checks == []
        assert order.state_.is_changed is False

    def test_assigning_none_still_raises(self):
        with pytest.raises(ValidationError, match="is not of type 'OrderItem'"):
            Order().items = None

    @pytest.mark.parametrize("loaded", [False, True], ids=["new", "loaded"])
    def test_a_cart_stores_only_the_assigned_child(self, loaded):
        """An assignment to a ``HasMany`` field replaces its children (#2379)."""
        cart = Cart(lines=[Line(sku="a")])
        if loaded:
            cart = store(cart)
        b = Line(sku="b")

        cart.lines = [b]

        assert cart.lines == [b]
        assert [line.sku for line in store(cart).lines] == ["b"]
        assert stored_skus(Line) == ["b"]

    def test_a_new_cart_emptied_by_assignment_saves(self):
        """An emptied new cart saves with no error (#2379)."""
        cart = Cart(lines=[Line(sku="a")])

        cart.lines = []

        assert store(cart).lines == []
        assert stored_skus(Line) == []


class TestFieldRules:
    @pytest.mark.parametrize(
        "take_out",
        [
            lambda items: items.remove(items[0]),
            lambda items: items.pop(),
            lambda items: items.clear(),
            lambda items: items.__delitem__(0),
        ],
        ids=["remove", "pop", "clear", "del"],
    )
    def test_a_required_list_keeps_its_last_child(self, take_out):
        item = RequiredItem(sku="a")
        order = RequiredOrder(items=[item])

        with pytest.raises(ValidationError) as exc:
            take_out(order.items)

        assert exc.value.messages == {"items": ["is required"]}
        assert order.items == [item]

    def test_a_required_list_can_swap_its_last_child_in_a_block(self):
        item, other = RequiredItem(sku="a"), RequiredItem(sku="b")
        order = RequiredOrder(items=[item])

        with atomic_change(order):
            order.items.remove(item)
            order.items.append(other)

        assert order.items == [other]
        assert changes(order) == ([other], [], [])

    @pytest.mark.parametrize(
        "add",
        [
            lambda items: items.append(LimitedItem(sku="c")),
            lambda items: items.extend([LimitedItem(sku="c")]),
        ],
        ids=["append", "extend"],
    )
    def test_a_full_list_refuses_a_child(self, add):
        order = LimitedOrder(items=[LimitedItem(sku="a"), LimitedItem(sku="b")])

        with pytest.raises(ValidationError) as exc:
            add(order.items)

        assert list(exc.value.messages) == ["items"]
        assert skus(order) == ["a", "b"]

    @pytest.mark.parametrize(
        "change",
        [
            lambda lines: lines.append(InvoiceLine(sku="b")),
            lambda lines: lines.remove(lines[0]),
            lambda lines: lines.clear(),
        ],
        ids=["append", "remove", "clear"],
    )
    @pytest.mark.parametrize("in_block", [False, True], ids=["alone", "in_block"])
    def test_a_frozen_list_refuses_each_call(self, change, in_block):
        line = InvoiceLine(sku="a")
        invoice = Invoice(lines=[line])

        if in_block:
            with atomic_change(invoice):
                with pytest.raises(ValidationError) as exc:
                    change(invoice.lines)
        else:
            with pytest.raises(ValidationError) as exc:
                change(invoice.lines)

        assert exc.value.messages == {"lines": ["is frozen and cannot be changed"]}
        assert invoice.lines == [line]


class TestCopies:
    def test_a_deep_copy_records_nothing_on_the_original(self):
        order = Order(items=[OrderItem(sku="a")])
        a = order.items[0]

        clone = copy.deepcopy(order)

        assert changes(order) == ([a], [], [])
        assert changes(clone) == ([a], [], [])
        assert clone.items[0] is not a

        c = OrderItem(sku="c")
        clone.items.append(c)

        assert clone.items == [a, c]
        assert clone.items[1] is c
        assert order.items == [a]
        assert changes(order) == ([a], [], [])
        assert changes(clone)[0] == [a, c]
        assert c.order is clone

    def test_a_copy_of_the_list_is_a_plain_list(self):
        order = Order(items=[OrderItem(sku="a")])

        for copied in (
            copy.copy(order.items),
            copy.deepcopy(order.items),
            order.items.copy(),
        ):
            assert type(copied) is list
            assert copied == order.items

    def test_a_shallow_copy_shares_the_list(self):
        order = Order(items=[OrderItem(sku="a")])
        items = order.items

        copied = copy.copy(order)

        assert copied.items is items
        assert order.items is items

    def test_a_pickled_list_loads_as_a_plain_list(self):
        items = Order().items

        assert type(pickle.loads(pickle.dumps(items))) is list
        assert items.__reduce_ex__(4) == (list, ([],))


class TestEventSourced:
    @pytest.fixture(autouse=True)
    def register_ledger(self, test_domain):
        for element in (Ledger, Entry, EntryAdded, EntryDropped, Receipt, ReceiptLine):
            test_domain.register(element)
        test_domain.register(LineAdded)
        test_domain.init(traverse=False)

    def test_an_append_in_an_apply_method_takes_the_event_time(self):
        ledger = Ledger(id="L-1")
        ledger.raise_(EntryAdded(id="L-1", entry_id="E-1"))
        ledger.raise_(EntryAdded(id="L-1", entry_id="E-2"))
        ledger.raise_(EntryDropped(id="L-1", entry_id="E-2"))
        added_at = ledger._events[0]._metadata.headers.time

        rebuilt = Ledger.from_events(ledger._events)

        for built in (ledger, rebuilt):
            assert [entry.id for entry in built.entries] == ["E-1"]
            assert built.entries[0].added_at == added_at

    def test_a_list_call_outside_an_apply_method_raises(self):
        ledger = Ledger(id="L-1")

        for call in (
            lambda: ledger.entries.append(Entry(id="E-1")),
            lambda: ledger.entries.clear(),
            lambda: ledger.entries.pop(),
        ):
            with pytest.raises(IncorrectUsageError, match="only an `@apply` method"):
                call()

        assert ledger.entries == []

    def test_a_frozen_list_takes_an_append_in_an_apply_method(self):
        receipt = Receipt(id="R-1")
        receipt.raise_(LineAdded(id="R-1", sku="a"))

        rebuilt = Receipt.from_events(receipt._events)

        assert [line.sku for line in receipt.lines] == ["a"]
        assert [line.sku for line in rebuilt.lines] == ["a"]


class EntryAdded(Event, part_of="Ledger"):
    id: Identifier()
    entry_id: Identifier()


class EntryDropped(Event, part_of="Ledger"):
    id: Identifier()
    entry_id: Identifier()


class Entry(Entity, part_of="Ledger"):
    id: Identifier(identifier=True)
    added_at: datetime.datetime = timestamp(on="create")


class Ledger(Aggregate, event_sourced=True):
    id: Identifier(identifier=True)
    entries: list[Entry] = field(default_factory=list)

    @apply
    def entry_added(self, event: EntryAdded):
        self.id = event.id
        self.entries.append(Entry(id=event.entry_id))

    @apply
    def entry_dropped(self, event: EntryDropped):
        self.entries.remove(Entry(id=event.entry_id))


class LineAdded(Event, part_of="Receipt"):
    id: Identifier()
    sku: String()


class ReceiptLine(Entity, part_of="Receipt"):
    sku: String()


class Receipt(Aggregate, event_sourced=True):
    id: Identifier(identifier=True)
    lines: list[ReceiptLine] = field(default_factory=list, frozen=True)

    @apply
    def line_added(self, event: LineAdded):
        self.id = event.id
        self.lines.append(ReceiptLine(sku=event.sku))
