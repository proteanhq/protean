"""A shallow copy of a child entity has no aggregate, and a deep copy has a copied one."""

import copy

import pytest

from protean import Aggregate, Entity
from protean.core.entity import invariant
from protean.core.event import BaseEvent
from protean.exceptions import ConfigurationError, ValidationError
from protean.fields import HasMany, Integer, String


class OrderPacked(BaseEvent):
    name = String()


class Part(Entity):
    code = String(max_length=10)


class Item(Entity):
    sku = String(max_length=10)
    qty = Integer()
    parts = HasMany(Part)

    @invariant.post
    def no_negative_qty(self):
        if (self.qty or 0) < 0:
            raise ValidationError({"qty": ["must not be negative"]})


class Order(Aggregate):
    name = String(max_length=20)
    items = HasMany(Item)

    @invariant.post
    def at_most_ten_units(self):
        if sum(item.qty or 0 for item in self.items) > 10:
            raise ValidationError({"items": ["more than ten units"]})


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Order)
    test_domain.register(Item, part_of=Order)
    test_domain.register(Part, part_of=Item)
    test_domain.register(OrderPacked, part_of=Order)
    test_domain.init(traverse=False)


@pytest.fixture(
    params=[copy.copy, lambda source: source.model_copy()],
    ids=["copy.copy", "model_copy"],
)
def shallow_copy(request):
    return request.param


@pytest.fixture
def order():
    """Return an order that holds one item with one part, with everything marked saved."""
    order = Order(name="a", items=[Item(sku="s", qty=2, parts=[Part(code="p")])])
    item = order.items[0]
    for entity in (order, item, item.parts[0]):
        for changes in entity._temp_cache.values():
            changes.clear()
        entity.state_.mark_saved()
    return order


@pytest.fixture
def source(order):
    return order.items[0]


def _assert_refuses_a_negative_qty(item):
    before = item.qty
    with pytest.raises(ValidationError) as exc:
        item.qty = -1
    assert exc.value.messages == {"qty": ["must not be negative"]}
    assert item.qty == before


class TestShallowCopy:
    def test_the_copy_has_no_root_or_owner(self, source, shallow_copy):
        copy_ = shallow_copy(source)

        assert copy_._root is None
        assert copy_._owner is None

    def test_an_invalid_write_on_the_copy_raises(self, source, shallow_copy):
        copy_ = shallow_copy(source)

        _assert_refuses_a_negative_qty(copy_)

        assert source.qty == 2

    @pytest.mark.parametrize("mark", ["mark_new", "mark_saved"])
    def test_the_copy_has_its_own_state_with_an_equal_persisted_flag(
        self, source, shallow_copy, mark
    ):
        getattr(source.state_, mark)()

        copy_ = shallow_copy(source)

        assert copy_._state is not source._state
        assert copy_._state.is_persisted is (mark == "mark_saved")

    def test_a_valid_write_marks_only_the_copy_changed(
        self, order, source, shallow_copy
    ):
        copy_ = shallow_copy(source)

        copy_.qty = 5

        assert copy_._state.is_changed is True
        assert source.qty == 2
        assert source._state.is_changed is False
        assert order._state.is_changed is False

    def test_a_write_on_the_copy_does_not_run_the_invariants_of_the_order(
        self, source, shallow_copy
    ):
        copy_ = shallow_copy(source)

        copy_.qty = 11

        assert copy_.qty == 11

    def test_the_source_stays_in_its_order(self, order, source, shallow_copy):
        shallow_copy(source)

        assert source._root is order
        assert source._owner is order
        with pytest.raises(ValidationError) as exc:
            source.qty = 11
        assert exc.value.messages == {"items": ["more than ten units"]}

    def test_a_shared_child_keeps_its_root_and_owner(self, order, source, shallow_copy):
        copy_ = shallow_copy(source)

        part = source.parts[0]
        assert copy_.parts[0] is part
        assert part._root is order
        assert part._owner is source

    def test_adding_the_copy_to_an_order_sets_its_root_and_owner(
        self, order, source, shallow_copy
    ):
        copy_ = shallow_copy(source)

        order.add_items(copy_)

        assert copy_._root is order
        assert copy_._owner is order

    def test_a_changed_copy_added_to_the_order_replaces_the_source(
        self, order, source, shallow_copy
    ):
        copy_ = shallow_copy(source)
        copy_.qty = 5

        order.add_items(copy_)

        assert len(order.items) == 1
        assert order.items[0] is copy_
        _assert_refuses_a_negative_qty(copy_)
        with pytest.raises(ValidationError) as exc:
            copy_.qty = 11
        assert exc.value.messages == {"items": ["more than ten units"]}

    def test_an_event_raised_on_the_copy_is_refused(self, order, source, shallow_copy):
        copy_ = shallow_copy(source)

        with pytest.raises(ConfigurationError):
            copy_.raise_(OrderPacked(name="on copy"))

        assert order._events == []

    def test_a_copy_with_an_update_has_no_root_or_owner(self, source):
        copy_ = source.model_copy(update={"qty": 7})

        assert copy_._root is None
        assert copy_._owner is None
        assert (copy_.qty, source.qty) == (7, 2)
        _assert_refuses_a_negative_qty(copy_)


class TestDeepCopy:
    @pytest.mark.parametrize(
        ("deep_copy", "qty"),
        [
            (copy.deepcopy, 2),
            (lambda source: source.model_copy(deep=True), 2),
            (lambda source: source.model_copy(update={"qty": 7}, deep=True), 7),
        ],
        ids=["copy.deepcopy", "model_copy", "model_copy-update"],
    )
    def test_the_copy_belongs_to_a_copied_order(self, order, source, deep_copy, qty):
        copy_ = deep_copy(source)

        assert isinstance(copy_._root, Order)
        assert copy_._root is not order
        assert copy_._owner is copy_._root
        assert copy_._root.items[0] is copy_
        assert copy_.parts[0] is not source.parts[0]
        assert copy_.parts[0]._owner is copy_
        assert (copy_.qty, source.qty) == (qty, 2)
        _assert_refuses_a_negative_qty(copy_)

    def test_an_updated_field_counts_as_set(self):
        source = Order(name="a", items=[Item(sku="s")]).items[0]

        copy_ = source.model_copy(update={"qty": 7}, deep=True)

        assert "qty" in copy_.model_fields_set
        assert "qty" not in source.model_fields_set
