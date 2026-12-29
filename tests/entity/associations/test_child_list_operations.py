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
from protean.fields import Auto, auto, field, timestamp
from protean.fields.tempdata import HasManyChanges, _merge_has_many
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


class Shifting:
    """An index that is one higher on each read."""

    def __init__(self, first=0):
        self.next = first

    def __index__(self):
        self.next += 1
        return self.next - 1


class Line(Entity, part_of="Cart"):
    sku: str | None = None


class Cart(Aggregate):
    lines: list["Line"] = field(default_factory=list)


class Ticket(Entity, part_of="Queue"):
    number = Auto(identifier=True, default=None)
    title: str


class Queue(Aggregate):
    tickets: list[Ticket] = field(default_factory=list)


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


class Unit(Entity, part_of="Machine"):
    bolts: list["Bolt"] = field(default_factory=list)


class Bolt(Entity, part_of="Unit"):
    size: int = 1


class KitItem(Entity, part_of="Kit"):
    sku: str


class Kit(Aggregate):
    name: str = "Kit"
    items: list[KitItem] = field(default_factory=list)

    @invariant.pre
    def adds_the_waiting_items(self):
        if waiting:
            # The nested call runs this check again.
            item = waiting.pop()
            self.items.append(item)
            if item.sku == "refused":
                raise ValidationError({"_entity": ["Refused item"]})

    @invariant.post
    def refuses_a_bad_item(self):
        if "bad" in skus(self):
            raise ValidationError({"_entity": ["Bad item"]})


# Each item that the pre-check of ``Kit`` adds to the list.
waiting: list[KitItem] = []

# Each desk that the pre-check of ``Firm`` removes from the list.
leaving: list[Entity] = []


# What an invariant of ``Depot`` does to the depot, as ``(stage, change)``.
depot_changes: list[tuple] = []


class Crane(Entity, part_of="Depot"):
    label: str
    hooks: list["Hook"] = field(default_factory=list)


class Hook(Entity, part_of="Crane"):
    size: int = 1


class Depot(Aggregate):
    note: str = "old"
    tags: list[str] = field(default_factory=list)
    cranes: list[Crane] = field(default_factory=list)

    @invariant.pre
    def changes_the_depot_before(self):
        self._make_the_change("pre")

    @invariant.post
    def changes_the_depot_after(self):
        self._make_the_change("post")

    def _make_the_change(self, stage):
        if depot_changes and depot_changes[0][0] == stage:
            # A write in an invariant runs the invariants again.
            depot_changes.pop()[1](self)

    @invariant.post
    def refuses_a_big_hook(self):
        if any(hook.size > 5 for crane in self.cranes for hook in crane.hooks):
            raise ValidationError({"_entity": ["Hook too big"]})


def _set_note_then_tag(depot):
    depot.note = "new"
    depot.tags.append("new")


def _hold_pairs(bottles):
    if len(bottles) % 2:
        raise ValueError("must hold pairs")


class Bottle(Entity, part_of="Crate"):
    sku: str


class Crate(Aggregate):
    bottles: list[Bottle] = field(default_factory=list, validators=[_hold_pairs])


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    for element in (
        Order,
        OrderItem,
        Part,
        Cart,
        Line,
        Queue,
        Ticket,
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

        order.items.append(b)
        assert items == [a, b]
        order.items.remove(a)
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
    def test_the_generated_helpers_change_the_list_in_place(self):
        order = stored_order("a", "b")
        items = order.items
        c = OrderItem(sku="c")

        order.items.remove(items[0])
        order.items.append(c)

        assert order.items is items
        assert items[-1] is c
        assert len(items) == 2

    def test_a_loop_over_a_copy_of_the_list_removes_every_child(self):
        order = stored_order("a", "b")

        for item in list(order.items):
            order.items.remove(item)

        assert store(order).items == []

    def test_an_appended_child_is_saved_with_its_link(self):
        order = Order()
        item = OrderItem(sku="A-1")

        order.items.append(item)

        assert changes(order) == ([item], [], [])
        assert item._root is order
        assert item._owner is order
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

        assert changes(order) == ([], [item], [])
        assert skus(store(order)) == ["a"]
        assert stored_skus(OrderItem) == ["a"]

    @pytest.mark.parametrize(
        "take_out",
        [
            lambda items, item: items.pop(),
            lambda items, item: items.remove(item),
            lambda items, item: items.clear(),
        ],
        ids=["pop", "remove", "clear"],
    )
    @pytest.mark.parametrize("reloaded", [False, True], ids=["same", "reloaded"])
    def test_a_stored_child_added_again_keeps_its_own_children(
        self, take_out, reloaded
    ):
        order = store(
            Order(items=[OrderItem(sku="a", parts=[Part(name="1"), Part(name="2")])])
        )
        item = order.items[0]
        take_out(order.items, item)
        assert changes(order) == ([], [], [item])
        if reloaded:
            item = load(order).items[0]
        item.sku = "b"
        item.parts.append(Part(name="3"))

        order.items.append(item)

        loaded = store(order)
        assert skus(loaded) == ["b"]
        assert sorted(part.name for part in loaded.items[0].parts) == ["1", "2", "3"]

    def test_a_new_child_with_a_removed_identity_replaces_the_stored_one(self):
        order = store(Order(items=[OrderItem(sku="a", parts=[Part(name="1")])]))
        removed = order.items.pop()
        new = OrderItem(id=removed.id, sku="new")

        order.items.append(new)

        assert changes(order) == ([new], [], [removed])
        loaded = store(order)
        assert skus(loaded) == ["new"]
        assert loaded.items[0].parts == []

    def test_removing_a_changed_child_drops_its_pending_update(self):
        order = stored_order("a")
        item = order.items[0]
        item.sku = "b"
        order.add_items(item)
        assert changes(order) == ([], [item], [])

        order.items.remove(item)

        assert changes(order) == ([], [], [item])
        assert skus(store(order)) == []
        assert stored_skus(OrderItem) == []

    def test_pop_reads_its_index_once(self):
        order = stored_order("a", "b")
        first, second = order.items

        assert order.items.pop(Shifting()) is first
        assert order.items == [second]

    @pytest.mark.parametrize(
        ("index", "left"),
        [
            pytest.param(lambda: Shifting(), ["b", "c", "d"], id="index"),
            pytest.param(lambda: slice(Shifting(), 1), ["b", "c", "d"], id="start"),
            pytest.param(lambda: slice(Shifting(1)), ["b", "c", "d"], id="stop"),
            pytest.param(lambda: slice(0, 4, Shifting(2)), ["b", "d"], id="step"),
        ],
    )
    def test_del_reads_its_index_once(self, index, left):
        order = Cart(lines=[Line(sku=sku) for sku in "abcd"])

        del order.lines[index()]

        assert [line.sku for line in order.lines] == left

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

        order.items.append(a)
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


class TestChildrenWithNoIdentity:
    """Each child whose identity is ``None`` is tracked as its own object."""

    def two_tickets(self):
        return Ticket(title="a"), Ticket(title="b")

    @pytest.mark.parametrize(
        "add",
        [
            lambda queue, items: queue.tickets.extend(items),
            lambda queue, items: [queue.tickets.append(item) for item in items],
            lambda queue, items: setattr(queue, "tickets", items),
            lambda queue, items: queue.add_tickets(items),
            lambda queue, items: [queue.add_tickets(item) for item in items],
        ],
        ids=["extend", "append", "assign", "add", "add-each"],
    )
    @pytest.mark.parametrize(
        "remove",
        [
            lambda queue, item: queue.tickets.remove(item),
            lambda queue, item: queue.remove_tickets(item),
        ],
        ids=["list", "helper"],
    )
    @pytest.mark.parametrize("numbered", [False, True])
    def test_removing_one_keeps_the_other_pending(self, add, remove, numbered):
        queue = Queue()
        a, b = self.two_tickets()

        add(queue, [a, b])
        assert queue.tickets == [a, b]
        assert changes(queue, "tickets") == ([a, b], [], [])

        if numbered:
            a.number, b.number = 1, 2
        remove(queue, a)

        assert [ticket.title for ticket in queue.tickets] == ["b"]
        added, updated, removed = changes(queue, "tickets")
        assert [ticket.title for ticket in added] == ["b"]
        assert (updated, removed) == ([], [])

    def test_children_numbered_after_the_add_are_stored(self):
        queue = Queue()
        a, b = self.two_tickets()
        c = Ticket(title="c")
        queue.tickets.extend([a, b, c])
        for number, ticket in enumerate(queue.tickets):
            ticket.number = number
        queue.tickets.remove(a)

        loaded = store(queue)

        assert sorted(ticket.title for ticket in loaded.tickets) == ["b", "c"]

    def test_removing_from_a_deep_copy_forgets_the_copied_child(self):
        queue = Queue()
        queue.tickets.extend(self.two_tickets())
        clone = copy.deepcopy(queue)

        clone.tickets.pop(0)

        added, _, removed = changes(clone, "tickets")
        assert [ticket.title for ticket in added] == ["b"]
        assert removed == []
        assert len(changes(queue, "tickets")[0]) == 2

    def test_merging_two_records_keeps_every_added_child(self):
        a, b = self.two_tickets()
        older, newer = Queue(), Queue()
        older.tickets.append(a)
        newer.tickets.append(b)

        merged = _merge_has_many(
            older._temp_cache["tickets"], newer._temp_cache["tickets"]
        )

        assert isinstance(merged, HasManyChanges)
        assert [ticket.title for ticket in merged.added.values()] == ["a", "b"]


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
        removed = None

        with pytest.raises(ValidationError) as exc:
            if in_block:
                with atomic_change(order):
                    take_out(order)
                    removed = changes(order)[2]
                    item.parts.clear()
            else:
                take_out(order)

        assert removed == ([item] if in_block else None)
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

    def test_a_list_built_in_an_undone_block_is_held_again(self):
        order = Order()
        # A deep copy builds its child list at the first read.
        item = copy.deepcopy(OrderItem(sku="a", parts=[Part(name="1")]))
        with pytest.raises(ValidationError):
            with atomic_change(order):
                order.items.append(item)
                parts = item.parts
                parts.append(Part(name="2"))
                order.items.extend([OrderItem(sku="b"), OrderItem(sku="c")])

        parts.append(Part(name="3"))

        assert item.parts is parts
        assert [part.name for part in parts] == ["1", "3"]
        order.items.append(item)
        loaded = store(order)
        assert sorted(part.name for part in loaded.items[0].parts) == ["1", "3"]

    def test_a_nested_list_call_runs_the_invariants_of_the_root(self, test_domain):
        class Machine(Aggregate):
            units: list[Unit] = field(default_factory=list)

            @invariant.post
            def holds_one_bolt_at_most(self):
                if sum(len(unit.bolts) for unit in self.units) > 1:
                    raise ValidationError({"_entity": ["One bolt at most"]})

        test_domain.register(Machine)

        test_domain.register(Unit)
        test_domain.register(Bolt)
        test_domain.init(traverse=False)
        bolt = Bolt()
        machine = Machine(units=[Unit(bolts=[bolt]), Unit()])

        with pytest.raises(ValidationError) as exc:
            machine.units[1].bolts.append(Bolt())

        assert exc.value.messages == {"_entity": ["One bolt at most"]}
        assert machine.units[0].bolts == [bolt]
        assert machine.units[1].bolts == []


class TestPreCheckThatChangesTheList:
    @pytest.fixture(autouse=True)
    def register_kit(self, test_domain):
        test_domain.register(Kit)
        test_domain.register(KitItem)
        test_domain.init(traverse=False)
        waiting.clear()

    @pytest.mark.parametrize(
        ("change", "expected"),
        [
            (lambda kit, new: kit.items.append(new), ["a", "early", "new"]),
            (lambda kit, new: kit.items.extend([new]), ["a", "early", "new"]),
            (lambda kit, new: kit.items.remove(kit.items[0]), ["early"]),
            (lambda kit, new: kit.items.pop(), ["a"]),
            (lambda kit, new: kit.items.clear(), []),
            (lambda kit, new: setattr(kit, "items", [new]), ["new"]),
        ],
        ids=["append", "extend", "remove", "pop", "clear", "assignment"],
    )
    def test_the_list_and_its_record_agree(self, change, expected):
        kit = Kit(items=[KitItem(sku="a")])
        waiting.append(KitItem(sku="early"))

        change(kit, KitItem(sku="new"))

        assert waiting == []
        assert skus(kit) == expected
        assert changes(kit) == (list(kit.items), [], [])
        assert sorted(skus(store(kit))) == sorted(expected)

    def test_pop_returns_the_child_it_removed(self):
        kit = Kit(items=[KitItem(sku="a")])
        early = KitItem(sku="early")
        waiting.append(early)

        assert kit.items.pop() is early

    def test_a_refused_call_undoes_the_change_of_the_pre_check(self):
        a = KitItem(sku="a")
        kit = Kit(items=[a])
        waiting.append(KitItem(sku="early"))

        with pytest.raises(ValidationError):
            kit.items.append(KitItem(sku="bad"))

        assert waiting == []
        assert kit.items == [a]
        assert changes(kit) == ([a], [], [])

    def test_a_failed_pre_check_undoes_its_own_change(self):
        a, refused = KitItem(sku="a"), KitItem(sku="refused")
        kit = Kit(items=[a])
        waiting.append(refused)

        with pytest.raises(ValidationError, match="Refused item"):
            kit.items.append(KitItem(sku="new"))

        assert kit.items == [a]
        assert changes(kit) == ([a], [], [])
        assert refused.kit_id is None
        assert refused._owner is None


class TestInvariantThatChangesAnotherEntity:
    @pytest.fixture(autouse=True)
    def register_depot(self, test_domain):
        for element in (Depot, Crane, Hook):
            test_domain.register(element)
        test_domain.init(traverse=False)
        depot_changes.clear()

    @pytest.mark.parametrize("stage", ["pre", "post"])
    @pytest.mark.parametrize(
        "change",
        [
            lambda depot: setattr(depot, "note", "new"),
            lambda depot: depot.tags.append("new"),
            _set_note_then_tag,
            lambda depot: setattr(depot.cranes[0], "label", "new"),
            lambda depot: depot.cranes.append(Crane(label="new")),
        ],
        ids=["root_field", "root_list", "root_both", "sibling_field", "root_child"],
    )
    def test_a_refused_nested_call_undoes_the_change(self, stage, change):
        depot = store(
            Depot(
                tags=["old"],
                cranes=[Crane(label="a"), Crane(label="b", hooks=[Hook()])],
            )
        )
        before = depot.to_dict()
        crane = depot.cranes[1]
        hooks = list(crane.hooks)
        depot.state_.mark_saved()
        depot_changes.append((stage, change))

        with pytest.raises(ValidationError, match="Hook too big"):
            crane.hooks.append(Hook(size=9))

        assert depot_changes == []
        assert depot.to_dict() == before
        assert crane.hooks == hooks
        assert changes(crane, "hooks") == ([], [], [])
        assert changes(depot, "cranes") == ([], [], [])
        assert depot.state_.is_changed is False
        assert depot._atomic_snapshots == []

    @pytest.mark.parametrize("stage", ["pre", "post"])
    def test_an_accepted_nested_call_keeps_the_change(self, stage):
        depot = Depot(tags=["old"], cranes=[Crane(label="a")])
        depot_changes.append((stage, _set_note_then_tag))

        depot.cranes[0].hooks.append(Hook())

        assert depot.note == "new"
        assert depot.tags == ["old", "new"]
        assert len(depot.cranes[0].hooks) == 1


class TestChildClassesWithTheirOwnMethods:
    @pytest.fixture
    def shelf_cls(self, test_domain):
        class Box(Entity, part_of="Shelf"):
            sku: str

            def __len__(self):
                return 0

            def __eq__(self, other):
                if other.sku == "broken":
                    raise ValueError("cannot compare")
                return self.sku == other.sku

            __hash__ = Entity.__hash__

        test_domain.register(Box)

        class Shelf(Aggregate):
            boxes: list[Box] = field(default_factory=list)

        test_domain.register(Shelf)

        test_domain.init(traverse=False)
        return Shelf

    @pytest.mark.parametrize(
        "fill",
        [
            lambda cls, boxes: cls(boxes=boxes),
            lambda cls, boxes: _filled(cls(), lambda s: s.add_boxes(boxes)),
            lambda cls, boxes: _filled(cls(), lambda s: s.boxes.extend(boxes)),
            lambda cls, boxes: _filled(cls(), lambda s: setattr(s, "boxes", boxes)),
        ],
        ids=["constructor", "add", "extend", "assignment"],
    )
    def test_every_child_with_a_length_of_zero_is_saved(self, shelf_cls, fill):
        box_cls = shelf_cls.__dict__["boxes"].to_cls

        shelf = fill(shelf_cls, [box_cls(sku="a"), box_cls(sku="b")])

        assert len(changes(shelf, "boxes")[0]) == 2
        assert sorted(box.sku for box in store(shelf).boxes) == ["a", "b"]

    def test_a_held_child_with_a_length_of_zero_is_refused(self, shelf_cls):
        box = shelf_cls.__dict__["boxes"].to_cls(sku="a")
        shelf = shelf_cls(boxes=[box])

        with pytest.raises(IncorrectUsageError, match="Change that child in place"):
            shelf.boxes.append(type(box)(id=box.id, sku="twin"))

        assert len(shelf.boxes) == 1

    @pytest.mark.parametrize("sku", ["same", "broken"])
    def test_remove_matches_the_identity_and_not_the_equality(self, shelf_cls, sku):
        box_cls = shelf_cls.__dict__["boxes"].to_cls
        first, second = box_cls(sku="same"), box_cls(sku=sku)
        shelf = shelf_cls(boxes=[first, second])

        shelf.boxes.remove(second)

        assert len(shelf.boxes) == 1
        assert shelf.boxes[0] is first


def _filled(shelf, fill):
    fill(shelf)
    return shelf


class TestTwoFieldsOfOneChildClass:
    @pytest.fixture
    def firm_cls(self, test_domain):
        class Drawer(Entity, part_of="Desk"):
            name: str

        test_domain.register(Drawer)

        class Desk(Entity, part_of="Firm"):
            name: str
            drawers: list[Drawer] = field(default_factory=list)

        test_domain.register(Desk)

        class Firm(Aggregate):
            used: list[Desk] = field(default_factory=list, via="used_by")
            spare: list[Desk] = field(default_factory=list, via="spare_of")

            strict: bool = False

            @invariant.pre
            def removes_the_leaving_desks(self):
                if leaving:
                    self.used.remove(leaving.pop())

            @invariant.post
            def keeps_two_desks_when_strict(self):
                if self.strict and len(self.used) < 2:
                    raise ValidationError({"_entity": ["Two desks at least"]})

            @invariant.post
            def refuses_a_bad_desk(self):
                if any(desk.name == "bad" for desk in self.used):
                    raise ValidationError({"_entity": ["Bad desk"]})

        test_domain.register(Firm)

        test_domain.init(traverse=False)
        leaving.clear()
        return Firm

    def desk(self, firm_cls, name):
        desk_cls = firm_cls.__dict__["used"].to_cls
        drawer_cls = desk_cls.__dict__["drawers"].to_cls
        return desk_cls(name=name, drawers=[drawer_cls(name="top")])

    def test_a_moved_child_loads_only_in_its_new_field(self, firm_cls):
        firm = store(firm_cls(used=[self.desk(firm_cls, "D")]))

        desk = firm.used.pop()
        assert desk.used_by is None
        firm.spare.append(desk)

        loaded = store(firm)
        assert loaded.used == []
        assert [found.name for found in loaded.spare] == ["D"]
        assert [drawer.name for drawer in loaded.spare[0].drawers] == ["top"]

    def test_a_child_moved_out_and_back_stays_stored(self, firm_cls):
        firm = store(firm_cls(used=[self.desk(firm_cls, "D")]))

        firm.spare.append(firm.used.pop())
        firm.used.append(firm.spare.pop())

        loaded = store(firm)
        assert [found.name for found in loaded.used] == ["D"]
        assert loaded.spare == []
        assert [drawer.name for drawer in loaded.used[0].drawers] == ["top"]

    def test_a_child_moved_out_and_back_by_the_field_methods_stays_stored(
        self, firm_cls
    ):
        firm = store(firm_cls(used=[self.desk(firm_cls, "D")]))
        [desk] = firm.used

        firm.used.remove(desk)
        firm.spare.append(desk)
        firm.spare.remove(desk)
        firm.used.append(desk)

        loaded = store(firm)
        assert [found.name for found in loaded.used] == ["D"]
        assert loaded.spare == []
        assert [drawer.name for drawer in loaded.used[0].drawers] == ["top"]

    def test_a_refused_assignment_restores_the_link_of_a_dropped_child(self, firm_cls):
        desk = self.desk(firm_cls, "D")
        firm = firm_cls(used=[desk])

        with pytest.raises(ValidationError):
            firm.used = [self.desk(firm_cls, "bad")]

        assert firm.used == [desk]
        assert desk.used_by == firm.id

    @pytest.mark.parametrize("index", [0, -1])
    def test_a_refused_call_restores_each_child_that_the_pre_check_reached(
        self, firm_cls, index
    ):
        desks = [self.desk(firm_cls, name) for name in ("a", "b", "extra")]
        firm = firm_cls(used=desks)
        firm.strict = True
        leaving.append(desks[2])

        with pytest.raises(ValidationError, match="Two desks at least"):
            firm.used.pop(index)

        assert leaving == []
        assert firm.used == desks
        assert [desk.used_by for desk in desks] == [firm.id] * 3
        assert changes(firm, "used") == (desks, [], [])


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

    @pytest.mark.parametrize(
        "other",
        [
            lambda item: item.id,
            lambda item: None,
            lambda item: Part(id=item.id, name="1"),
        ],
        ids=["identity", "none", "other class"],
    )
    def test_removing_anything_but_a_target_entity_raises_value_error(
        self, order, other
    ):
        with pytest.raises(ValueError, match="is not in `Order.items`"):
            order.items.remove(other(order.items[0]))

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

        assert order.state_.is_changed is False

        order.items = [b, c]

        assert order.state_.is_changed is True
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
            lambda lines: lines.__delitem__(0),
        ],
        ids=["append", "remove", "clear", "del"],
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

    @pytest.mark.parametrize(
        "change",
        [
            lambda crate: crate.bottles.append(Bottle(sku="c")),
            lambda crate: crate.bottles.pop(),
            lambda crate: setattr(crate, "bottles", [Bottle(sku="c")]),
        ],
        ids=["append", "pop", "assignment"],
    )
    def test_a_field_validator_refuses_a_list_call(self, test_domain, change):
        test_domain.register(Crate)
        test_domain.register(Bottle)
        test_domain.init(traverse=False)
        crate = Crate(bottles=[Bottle(sku="a"), Bottle(sku="b")])

        with pytest.raises(ValidationError) as exc:
            change(crate)

        assert exc.value.messages == {"bottles": ["must hold pairs"]}
        assert [bottle.sku for bottle in crate.bottles] == ["a", "b"]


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

    @pytest.mark.parametrize("source_was_read", [True, False])
    def test_a_shallow_copy_has_its_own_list_of_the_same_children(
        self, source_was_read
    ):
        order = store(Order(items=[OrderItem(sku="a")]))
        if source_was_read:
            assert skus(order) == ["a"]

        copied = copy.copy(order)
        copied_items, items = copied.items, order.items

        assert copied_items is not items
        assert type(copied_items) is type(items)
        assert copied.items is copied_items
        assert order.items is items
        if source_was_read:
            assert copied_items[0] is items[0]

    def test_a_list_call_on_a_shallow_copy_changes_only_the_copy(self):
        order = store(Order(items=[OrderItem(sku="a")]))
        a = order.items[0]
        copied = copy.copy(order)
        copied_items, items = copied.items, order.items
        b = OrderItem(sku="b")

        copied.items.append(b)
        copied.items.remove(a)

        assert copied.items is copied_items
        assert copied_items == [b]
        assert b._root is copied
        assert changes(copied) == ([b], [], [a])
        assert order.items is items
        assert items == [a]
        assert changes(order) == ([], [], [])

    def test_a_list_call_on_the_source_leaves_the_shallow_copy(self):
        order = store(Order(items=[OrderItem(sku="a")]))
        a = order.items[0]
        copied = copy.copy(order)

        order.items.clear()

        assert order.items == []
        assert copied.items == [a]
        assert changes(copied) == ([], [], [])

    def test_adding_to_a_shallow_copy_in_place_leaves_the_shared_child(self):
        order = store(Order(items=[OrderItem(sku="a")]))
        a = order.items[0]
        copied = copy.copy(order)

        copied.items += [OrderItem(sku="b")]

        assert skus(copied) == ["a", "b"]
        assert a._root is order
        assert a._owner is order

    def test_a_refused_assignment_on_a_shallow_copy_keeps_the_root_of_the_child(self):
        order = store(Order(items=[OrderItem(sku="a", parts=[Part(name="1")])]))
        a = order.items[0]
        part = a.parts[0]
        copied = copy.copy(order)

        with pytest.raises(ValidationError):
            copied.items = [a, OrderItem(sku="b"), OrderItem(sku="c")]

        assert a._root is order
        assert a._owner is order
        assert part._root is order
        assert copied.items == [a]
        assert changes(copied) == ([], [], [])

        copied.items = [a, OrderItem(sku="b")]

        assert a._root is copied
        assert a._owner is copied
        assert part._root is copied
        assert skus(order) == ["a"]

    def test_a_list_call_on_a_shallow_copy_of_a_child_changes_only_the_copy(self):
        order = store(Order(items=[OrderItem(sku="a", parts=[Part(name="1")])]))
        item = order.items[0]
        parts = item.parts
        one = parts[0]

        copied = copy.copy(item)
        copied_parts = copied.parts
        two = Part(name="2")
        copied.parts.append(two)

        assert copied.parts is copied_parts
        assert copied_parts == [one, two]
        assert item.parts is parts
        assert parts == [one]
        assert changes(copied, "parts") == ([two], [], [])
        assert changes(item, "parts") == ([], [], [])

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
    id: str | None = None
    entry_id: str | None = None


class EntryDropped(Event, part_of="Ledger"):
    id: str | None = None
    entry_id: str | None = None


class Entry(Entity, part_of="Ledger"):
    id: str = auto(identifier=True)
    added_at: datetime.datetime = timestamp(on="create")


class Ledger(Aggregate, event_sourced=True):
    id: str = auto(identifier=True)
    entries: list[Entry] = field(default_factory=list)

    @apply
    def entry_added(self, event: EntryAdded):
        self.id = event.id
        self.entries.append(Entry(id=event.entry_id))

    @apply
    def entry_dropped(self, event: EntryDropped):
        self.entries.remove(Entry(id=event.entry_id))


class LineAdded(Event, part_of="Receipt"):
    id: str | None = None
    sku: str | None = None


class ReceiptLine(Entity, part_of="Receipt"):
    sku: str | None = None


class Receipt(Aggregate, event_sourced=True):
    id: str = auto(identifier=True)
    lines: list[ReceiptLine] = field(default_factory=list, frozen=True)

    @apply
    def line_added(self, event: LineAdded):
        self.id = event.id
        self.lines.append(ReceiptLine(sku=event.sku))
