"""A state-stored aggregate refuses a child that another aggregate object holds (#3118)."""

import copy
import pickle

import pytest

from protean import Aggregate, Entity, atomic_change, invariant
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import field
from protean.utils.globals import current_domain


class Order(Aggregate):
    name: str | None = None
    items: list["Item"] = field(default_factory=list)
    gifts: list["Item"] = field(default_factory=list, via="gift_order_id")
    note: "Note | None" = None

    @invariant.post
    def at_most_ten_units(self):
        if sum(item.qty for item in self.items) > 10:
            raise ValidationError({"items": ["more than ten units"]})

    @invariant.post
    def no_blank_note(self):
        if self.note and self.note.text == "blank":
            raise ValidationError({"note": ["is blank"]})


class Item(Entity, part_of=Order):
    sku: str = "s"
    qty: int = 1
    parts: list["Part"] = field(default_factory=list)
    label: "Label | None" = None


class Part(Entity, part_of=Item):
    code: str = "p"
    marks: list["Mark"] = field(default_factory=list)


class Mark(Entity, part_of=Part):
    text: str = "m"


class Label(Entity, part_of=Item):
    text: str = "l"


class Note(Entity, part_of=Order):
    text: str = "n"


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    for element in (Order, Item, Part, Mark, Label, Note):
        test_domain.register(element)
    test_domain.init(traverse=False)


@pytest.fixture
def a():
    return Order(
        name="a",
        items=[Item(sku="s", qty=2, parts=[Part()]), Item(sku="t", qty=7)],
        note=Note(),
    )


@pytest.fixture
def b():
    return Order(name="b", items=[Item(sku="own")])


def _extend_in_place(order, item):
    order.items += [item]


HAS_MANY_CALLS = [
    pytest.param(lambda order, item: order.add_items(item), id="add"),
    pytest.param(lambda order, item: setattr(order, "items", [item]), id="assign"),
    pytest.param(lambda order, item: order.items.append(item), id="append"),
    pytest.param(lambda order, item: order.items.extend([item]), id="extend"),
    pytest.param(_extend_in_place, id="iadd"),
]
SHALLOW_COPIES = [
    pytest.param(copy.copy, id="copy.copy"),
    pytest.param(lambda element: element.model_copy(), id="model_copy"),
]


DEEP_COPIES = [
    pytest.param(copy.deepcopy, id="copy.deepcopy"),
    pytest.param(lambda element: element.model_copy(deep=True), id="model_copy"),
    pytest.param(lambda element: pickle.loads(pickle.dumps(element)), id="pickle"),
]


def _assert_no_pending_change(order, *field_names):
    for name in field_names:
        changes = order._temp_cache.get(name)
        assert changes is None or not (
            changes.added or changes.updated or changes.removed
        )


def _assert_checks_its_items(order):
    """Assert that a write to the first item still runs the invariants of ``order``."""
    with pytest.raises(ValidationError) as exc:
        order.items[0].qty = 50
    assert exc.value.messages == {"items": ["more than ten units"]}
    assert order.items[0].qty == 2


class TestAChildOfAnotherAggregate:
    @pytest.mark.parametrize("link", HAS_MANY_CALLS)
    def test_a_has_many_call_is_refused(self, a, b, link):
        for order in (a, b):
            current_domain.repository_for(Order).add(order)
        item, own = a.items[0], list(b.items)

        with pytest.raises(IncorrectUsageError, match="This `Item` belongs to"):
            link(b, item)

        assert (item._root, item._owner, item.order) == (a, a, a)
        assert item.order_id == a.id
        assert b.items == own
        assert [child.sku for child in a.items] == ["s", "t"]
        _assert_no_pending_change(b, "items")
        assert (a.state_.is_changed, b.state_.is_changed) == (False, False)
        assert item.state_.is_changed is False
        _assert_checks_its_items(a)

    def test_a_has_one_assignment_is_refused(self, a, b):
        note = a.note

        with pytest.raises(IncorrectUsageError, match="This `Note` belongs to"):
            b.note = note

        assert note._root is a
        assert b.note is None
        with pytest.raises(ValidationError):
            note.text = "blank"
        assert note.text == "n"

    def test_a_refused_has_one_assignment_keeps_the_child_of_the_target(self, a, b):
        repository = current_domain.repository_for(Order)
        own = b.note = Note(text="own")
        repository.add(b)

        with pytest.raises(IncorrectUsageError, match="This `Note` belongs to"):
            b.note = a.note

        assert b.note is own
        assert (own._root, own.order_id) == (b, b.id)
        changes = b._temp_cache.get("note")
        assert changes is None or (changes.change, changes.old_value) == (None, None)
        assert b.state_.is_changed is False
        repository.add(b)
        assert repository.get(b.id).note.text == "own"

    @pytest.mark.parametrize("link", HAS_MANY_CALLS)
    def test_a_removed_child_is_refused(self, a, b, link):
        item = a.items[0]
        a.remove_items(item)

        with pytest.raises(IncorrectUsageError, match="removed child still belongs"):
            link(b, item)

        assert item._root is a
        assert [child.sku for child in b.items] == ["own"]

    def test_a_removed_has_one_child_is_refused(self, a, b):
        note = a.note
        a.note = None

        with pytest.raises(IncorrectUsageError, match="This `Note` belongs to"):
            b.note = note

        assert b.note is None

    def test_a_call_in_an_open_block_is_refused(self, a, b):
        item = a.items[0]

        with atomic_change(b):
            with pytest.raises(IncorrectUsageError):
                b.add_items(item)
            with pytest.raises(IncorrectUsageError):
                b.items.append(item)

        assert item._root is a
        assert [child.sku for child in b.items] == ["own"]

    @pytest.mark.parametrize(
        "give",
        [
            *HAS_MANY_CALLS,
            pytest.param(
                lambda order, item: order.add_items(copy.copy(item)), id="shallow copy"
            ),
        ],
    )
    def test_a_later_rollback_keeps_the_writes_to_a_refused_child(self, a, b, give):
        first, second = a.items

        with pytest.raises(ValidationError), atomic_change(b):
            with pytest.raises(IncorrectUsageError):
                give(b, first)
            first.qty = 1
            first.parts[0].code = "new"
            second.qty = 9
            b.add_items(Item(qty=11))

        assert (first.qty, second.qty) == (1, 9)
        assert first.parts[0].code == "new"
        assert [child.sku for child in b.items] == ["own"]

    def test_a_later_rollback_keeps_the_writes_to_a_refused_has_one_child(self, a, b):
        note = a.note

        with pytest.raises(ValidationError), atomic_change(b):
            with pytest.raises(IncorrectUsageError):
                b.note = note
            note.text = "edited"
            b.add_items(Item(qty=11))

        assert note.text == "edited"
        assert b.note is None

    @pytest.mark.parametrize(
        "give",
        [
            pytest.param(lambda b, a: b.add_items([a.items[0], None]), id="add none"),
            pytest.param(lambda b, a: b.add_items([a.items[0], {}]), id="add dict"),
            pytest.param(lambda b, a: b.add_items(a.note), id="add wrong class"),
            pytest.param(
                lambda b, a: setattr(b, "items", [a.items[0], None]), id="assign"
            ),
            pytest.param(lambda b, a: b.items.extend([a.items[0], None]), id="extend"),
            pytest.param(lambda b, a: setattr(b, "note", a.items[0]), id="has one"),
        ],
    )
    def test_a_later_rollback_keeps_the_writes_to_a_child_given_with_a_wrong_type(
        self, a, b, give
    ):
        with pytest.raises(ValidationError), atomic_change(b):
            with pytest.raises(ValidationError):
                give(b, a)
            a.items[0].sku = "new"
            a.note.text = "edited"
            b.add_items(Item(qty=11))

        assert a.items[0].sku == "new"
        assert a.note.text == "edited"
        assert [child.sku for child in b.items] == ["own"]
        assert b.note is None

    @pytest.mark.parametrize("deep_copy", DEEP_COPIES)
    @pytest.mark.parametrize("link", HAS_MANY_CALLS)
    def test_a_deep_copy_of_a_child_is_refused(self, a, b, deep_copy, link):
        copy_ = deep_copy(a.items[0])

        with pytest.raises(IncorrectUsageError, match="This `Item` belongs to"):
            link(b, copy_)

        # The copy belongs to a copy of the aggregate.
        assert copy_._root not in (None, b)
        assert copy_._root is not a
        assert [child.sku for child in b.items] == ["own"]

    @pytest.mark.parametrize("link", HAS_MANY_CALLS)
    def test_a_child_from_a_second_load_is_refused(self, a, link):
        repository = current_domain.repository_for(Order)
        repository.add(a)
        first, second = repository.get(a.id), repository.get(a.id)
        item = first.items[0]
        second.items.clear()

        with pytest.raises(IncorrectUsageError, match="This `Item` belongs to"):
            link(second, item)

        assert item._root is first
        assert second.items == []

    def test_a_new_child_with_the_values_of_a_removed_one_is_stored(self, a, b):
        repository = current_domain.repository_for(Order)
        repository.add(a)
        item = a.items[0]

        a.remove_items(item)
        b.add_items(
            Item(
                sku=item.sku,
                qty=item.qty,
                parts=[Part(code=part.code) for part in item.parts],
            )
        )
        repository.add(a)
        repository.add(b)

        assert [child.sku for child in repository.get(a.id).items] == ["t"]
        moved = next(c for c in repository.get(b.id).items if c.sku == "s")
        assert (moved.qty, [part.code for part in moved.parts]) == (2, ["p"])


@pytest.mark.parametrize("shallow_copy", SHALLOW_COPIES)
class TestAShallowCopy:
    # ``append``, ``extend`` and ``+=`` refuse any child that the list holds.
    @pytest.mark.parametrize("link", HAS_MANY_CALLS[:2])
    def test_a_copy_of_the_aggregate_refuses_a_shared_child(
        self, a, shallow_copy, link
    ):
        item = a.items[0]
        copy_ = shallow_copy(a)

        with pytest.raises(IncorrectUsageError, match="This `Item` belongs to"):
            link(copy_, item)

        assert (item._root, item._owner) == (a, a)
        assert copy_.items == a.items
        _assert_checks_its_items(a)

    @pytest.mark.parametrize("link", HAS_MANY_CALLS)
    def test_a_copy_of_the_aggregate_cannot_add_back_a_shared_child_it_removed(
        self, a, shallow_copy, link
    ):
        item = a.items[0]
        copy_ = shallow_copy(a)
        copy_.items.remove(item)

        with pytest.raises(IncorrectUsageError, match="This `Item` belongs to"):
            link(copy_, item)

        assert item._root is a
        assert [child.sku for child in copy_.items] == ["t"]
        _assert_checks_its_items(a)

    def test_a_copy_of_the_aggregate_refuses_a_shared_has_one_child(
        self, a, shallow_copy
    ):
        copy_ = shallow_copy(a)

        with pytest.raises(IncorrectUsageError, match="This `Note` belongs to"):
            copy_.note = a.note

        assert a.note._root is a

    def test_a_copy_of_a_child_with_a_shared_child_is_refused(self, a, b, shallow_copy):
        part = a.items[0].parts[0]
        copy_ = shallow_copy(a.items[0])

        with pytest.raises(IncorrectUsageError, match="This `Part` belongs to"):
            b.add_items(copy_)

        assert part._root is a
        assert (copy_._root, copy_._owner) == (None, None)
        assert [child.sku for child in b.items] == ["own"]

    def test_a_copy_of_a_child_with_a_shared_has_one_child_is_refused(
        self, b, shallow_copy
    ):
        source = Order(items=[Item(label=Label())])
        label = source.items[0].label

        with pytest.raises(IncorrectUsageError, match="This `Label` belongs to"):
            b.add_items(shallow_copy(source.items[0]))

        assert label._root is source

    def test_a_copy_of_a_child_without_children_joins_another_order(
        self, a, b, shallow_copy
    ):
        copy_ = shallow_copy(a.items[1])

        b.add_items(copy_)

        assert copy_._root is b
        assert a.items[1]._root is a


class TestAHeldChildBelowAnUnattachedOne:
    @pytest.mark.parametrize("link", HAS_MANY_CALLS)
    def test_two_levels_down_is_refused(self, a, b, link):
        mark = Mark()
        unattached = Item(parts=[Part(marks=[mark])])
        a.items[1].add_parts(Part(marks=[mark]))

        with pytest.raises(IncorrectUsageError, match="This `Mark` belongs to"):
            link(b, unattached)

        assert mark._root is a
        assert (unattached._root, unattached.parts[0]._root) == (None, None)
        assert [child.sku for child in b.items] == ["own"]

    @pytest.mark.parametrize(
        "link",
        [
            pytest.param(lambda part: Item(parts=[part]), id="constructor"),
            pytest.param(lambda part: Item().add_parts(part), id="add"),
        ],
    )
    def test_a_parent_with_no_aggregate_refuses_it(self, link):
        mark = Mark()
        source = Order(items=[Item(parts=[Part(marks=[mark])])])
        part = copy.copy(source.items[0].parts[0])

        with pytest.raises(IncorrectUsageError, match="This `Mark` belongs to"):
            link(part)

        assert mark._root is source
        assert (part._root, part._owner) == (None, None)


class TestAConstructor:
    def test_a_child_refused_in_a_later_field_leaves_the_earlier_ones(self, a):
        repository = current_domain.repository_for(Order)
        repository.add(a)
        stored = current_domain.repository_for(Item).get(a.items[0].id)

        with pytest.raises(IncorrectUsageError, match="This `Note` belongs to"):
            Order(items=[stored], note=a.note)

        assert (stored._root, stored._owner) == (None, None)
        assert stored.order_id == a.id
        assert stored.state_.is_changed is False
        stored.sku = "edited"
        current_domain.repository_for(Item).add(stored)
        assert sorted(item.sku for item in repository.get(a.id).items) == [
            "edited",
            "t",
        ]

    def test_a_child_of_another_aggregate_is_refused(self, a):
        with pytest.raises(IncorrectUsageError, match="This `Item` belongs to"):
            Order(items=[a.items[0]])
        with pytest.raises(IncorrectUsageError, match="This `Note` belongs to"):
            Order(note=a.note)

        assert (a.items[0]._root, a.note._root) == (a, a)
        assert (a.items[0].order, a.note.order) == (a, a)

    def test_an_entity_with_no_aggregate_refuses_a_held_child(self, a):
        part = a.items[0].parts[0]

        with pytest.raises(IncorrectUsageError, match="This `Part` belongs to"):
            Item(parts=[part])
        with pytest.raises(IncorrectUsageError, match="This `Part` belongs to"):
            Item().add_parts(part)

        assert (part._root, part._owner) == (a, a.items[0])


@pytest.mark.parametrize(
    "link",
    [
        pytest.param(lambda order, items: Order(items=items), id="constructor"),
        pytest.param(lambda order, items: order.add_items(items), id="add"),
        pytest.param(lambda order, items: order.items.extend(items), id="extend"),
        pytest.param(lambda order, items: setattr(order, "items", items), id="assign"),
    ],
)
def test_a_refused_call_links_none_of_its_children(a, b, link):
    new = Item(sku="new")

    with pytest.raises(IncorrectUsageError):
        link(b, [new, a.items[0]])

    assert (new._root, new._owner) == (None, None)
    assert new.order is None
    assert [child.sku for child in b.items] == ["own"]
    b.add_items(new)
    assert new._root is b


class TestTheseCallsPass:
    @pytest.mark.parametrize("link", HAS_MANY_CALLS)
    def test_a_child_with_no_root(self, b, link):
        item = Item(sku="new", parts=[Part()])

        link(b, item)

        assert (item._root, item.parts[0]._root) == (b, b)

    def test_a_child_moved_between_two_fields(self, a):
        item = a.items[0]

        a.remove_items(item)
        a.add_gifts(item)

        assert (a.gifts, item._root) == ([item], a)

    def test_a_grandchild_moved_to_another_child(self, a):
        first, second = a.items
        part = first.parts[0]

        first.remove_parts(part)
        second.add_parts(part)

        assert (part._root, part._owner) == (a, second)

    def test_a_grandchild_given_to_a_new_child_that_joined_first(self, a):
        part = a.items[0].parts[0]
        new = Item(sku="new")

        a.items[0].remove_parts(part)
        a.add_items(new)
        new.add_parts(part)

        assert (part._root, part._owner) == (a, new)

    def test_a_removed_child_added_back(self, a):
        item = a.items[0]

        a.remove_items(item)
        a.add_items(item)

        assert item in a.items
        assert (item._root, item._owner) == (a, a)

    def test_an_item_that_another_order_refused(self, a, b):
        item = Item(qty=9)
        with pytest.raises(ValidationError):
            a.add_items(item)

        b.add_items(item)

        assert item._root is b

    @pytest.mark.parametrize("shallow_copy", SHALLOW_COPIES)
    def test_a_shallow_copy_given_the_list_it_holds(self, a, shallow_copy):
        copy_ = shallow_copy(a)

        copy_.items = copy_.items

        assert copy_.items == a.items
        assert {item._root for item in a.items} == {a}

    def test_a_deep_copy_given_its_own_children(self, a):
        copy_ = copy.deepcopy(a)

        copy_.items = list(copy_.items)
        copy_.note = copy_.note

        assert {item._root for item in copy_.items} == {copy_}
        assert (copy_.note._root, a.note._root) == (copy_, a)

    def test_a_stored_child_read_through_its_own_repository(self, a, b):
        current_domain.repository_for(Order).add(a)
        item = current_domain.repository_for(Item).get(a.items[0].id)

        b.add_items(item)

        assert (item._root, item.parts[0]._root) == (b, b)
