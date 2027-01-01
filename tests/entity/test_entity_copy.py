"""A shallow copy of a child entity has no aggregate, and a deep copy of a held child has a copied one."""

import copy
import threading
from uuid import uuid4

import pytest

from protean import Aggregate, Entity, Event, ValueObject
from protean.core.aggregate import apply, atomic_change
from protean.core.entity import invariant
from protean.exceptions import (
    ConfigurationError,
    IncorrectUsageError,
    ValidationError,
)
from protean.fields import auto, field


class OrderPacked(Event, part_of="Order"):
    name: str | None = None


class Part(Entity, part_of="Item"):
    code: str | None = field(max_length=10, default=None)

    @invariant.post
    def no_blank_code(self):
        if self.code == "blank":
            raise ValidationError({"code": ["must not be blank"]})


class Sticker(Entity, part_of="Item"):
    text: str | None = field(max_length=10, default=None)


class Size(ValueObject):
    width: int | None = None


class Item(Entity, part_of="Order"):
    sku: str | None = field(max_length=10, default=None)
    qty: int | None = None
    sealed: bool = False
    tags: list[str] = field(default_factory=list)
    parts: list[Part] = field(default_factory=list)
    sticker: Sticker | None = None
    size: Size | None = None

    @invariant.pre
    def no_change_once_sealed(self):
        if self.sealed:
            raise ValidationError({"sealed": ["must not change once sealed"]})

    @invariant.post
    def no_banned_tag(self):
        if "banned" in (self.tags or []):
            raise ValidationError({"tags": ["must not be banned"]})

    @invariant.post
    def no_negative_qty(self):
        if (self.qty or 0) < 0:
            raise ValidationError({"qty": ["must not be negative"]})


class Order(Aggregate):
    name: str | None = field(max_length=20, default=None)
    items: list[Item] = field(default_factory=list)

    @invariant.post
    def at_most_ten_units(self):
        if sum(item.qty or 0 for item in self.items) > 10:
            raise ValidationError({"items": ["more than ten units"]})

    @invariant.post
    def no_recalled_part(self):
        if any(part.code == "recalled" for item in self.items for part in item.parts):
            raise ValidationError({"items": ["holds a recalled part"]})


class ParcelOpened(Event, part_of="Parcel"):
    parcel_id: str = field(identifier=True)


class BoxChanged(Event, part_of="Parcel"):
    parcel_id: str = field(identifier=True)


class Label(Entity, part_of="Box"):
    text: str | None = field(max_length=10, default=None)


class Seal(Entity, part_of="Box"):
    number: str | None = field(max_length=10, default=None)


class Stamp(Entity, part_of="Box"):
    code: str | None = field(max_length=10, default=None)


class Box(Entity, part_of="Parcel"):
    low: int | None = None
    high: int | None = None
    labels: list[Label] = field(default_factory=list)
    seal: Seal | None = None
    stamps: list[Stamp] = field(default_factory=list, frozen=True)

    @invariant.post
    def low_is_at_most_high(self):
        if self.low > self.high:
            raise ValidationError({"low": ["must be at most high"]})


class Parcel(Aggregate, event_sourced=True):
    parcel_id: str = auto(identifier=True)
    boxes: list[Box] = field(via="parcel_parcel_id", default_factory=list)

    @apply
    def opened(self, event: ParcelOpened):
        self.parcel_id = event.parcel_id
        self.boxes.append(Box(low=1, high=2, labels=[Label(text="a")]))

    @apply
    def box_changed(self, event: BoxChanged):
        BOX_CHANGE["run"](self)


# What the ``BoxChanged`` handler does. Each test sets it.
BOX_CHANGE: dict = {}


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Order)
    test_domain.register(Item)
    test_domain.register(Part)
    test_domain.register(Sticker)
    test_domain.register(Size)
    test_domain.register(OrderPacked)
    test_domain.register(Parcel)
    test_domain.register(Box)
    test_domain.register(Label)
    test_domain.register(Seal)
    test_domain.register(Stamp)
    test_domain.register(ParcelOpened)
    test_domain.register(BoxChanged)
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

    def test_a_copy_of_an_item_that_never_joined_an_order_skips_its_invariants(
        self, shallow_copy
    ):
        copy_ = shallow_copy(Item(sku="s", qty=1))

        copy_.qty = -1

        assert copy_.qty == -1

    def test_a_refused_change_in_place_on_the_copy_leaves_its_list_unchanged(
        self, source, shallow_copy
    ):
        source.tags = ["rush"]
        copy_ = shallow_copy(source)

        with pytest.raises(ValidationError) as exc:
            copy_.tags.append("banned")

        assert exc.value.messages == {"tags": ["must not be banned"]}
        assert copy_.tags == ["rush"]

    def test_a_change_in_place_on_a_copy_of_an_item_that_never_joined_an_order_passes(
        self, shallow_copy
    ):
        copy_ = shallow_copy(Item(sku="s", tags=["rush"]))

        copy_.tags.append("banned")

        assert copy_.tags == ["rush", "banned"]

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

        order.items.remove(source)
        order.items.append(copy_)

        assert copy_._root is order
        assert copy_._owner is order

    def test_a_changed_copy_takes_the_place_of_the_source(
        self, order, source, shallow_copy
    ):
        copy_ = shallow_copy(source)
        copy_.qty = 5

        order.items.remove(source)
        order.items.append(copy_)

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

    def test_a_copy_of_an_unsaved_item_is_detached(self, shallow_copy):
        source = Order(name="a", items=[Item(sku="s", qty=2)]).items[0]

        copy_ = shallow_copy(source)

        assert source._state.is_new
        assert (copy_._root, copy_._owner) == (None, None)
        _assert_refuses_a_negative_qty(copy_)

    def test_a_copy_of_a_nested_child_is_detached(self, source, shallow_copy):
        copy_ = shallow_copy(source.parts[0])

        assert (copy_._root, copy_._owner) == (None, None)
        with pytest.raises(ValidationError) as exc:
            copy_.code = "blank"
        assert exc.value.messages == {"code": ["must not be blank"]}
        assert copy_.code == "p"

    def test_a_block_on_the_order_does_not_defer_the_checks_of_the_copy(
        self, order, source, shallow_copy
    ):
        copy_ = shallow_copy(source)

        with atomic_change(order):
            _assert_refuses_a_negative_qty(copy_)

    def test_a_shared_child_given_to_the_copy_stays_under_the_checks_of_the_order(
        self, order, source, shallow_copy
    ):
        part = source.parts[0]
        copy_ = shallow_copy(source)

        with pytest.raises(IncorrectUsageError, match="This `Part` belongs to"):
            copy_.parts = [part]
        assert copy_.parts == [part]
        copy_.parts.remove(part)
        with pytest.raises(IncorrectUsageError, match="This `Part` belongs to"):
            copy_.parts.append(part)

        assert part._root is order
        assert part._owner is source
        assert copy_.parts == []
        with pytest.raises(ValidationError):
            part.code = "recalled"
        assert part.code == "p"

    @pytest.mark.parametrize(
        "change",
        [
            lambda item: item.parts.append(Part(code="q")),
            lambda item: item.parts.remove(item.parts[0]),
        ],
        ids=["add", "remove"],
    )
    def test_a_pre_invariant_of_the_copy_refuses_an_add_or_remove_call(
        self, order, source, shallow_copy, change
    ):
        source.sealed = True
        part = source.parts[0]
        copy_ = shallow_copy(source)

        with pytest.raises(ValidationError) as exc:
            change(copy_)

        assert exc.value.messages == {"sealed": ["must not change once sealed"]}
        assert copy_.parts == [part]
        assert part._root is order
        assert part._owner is source

    def test_a_copy_of_an_item_that_never_joined_an_order_skips_its_pre_invariants(
        self, shallow_copy
    ):
        copy_ = shallow_copy(Item(sku="s", sealed=True, parts=[Part(code="p")]))

        copy_.parts.append(Part(code="q"))
        copy_.parts.remove(copy_.parts[0])

        assert [part.code for part in copy_.parts] == ["q"]

    def test_the_copy_does_not_take_the_open_checks_state_of_its_source(
        self, source, shallow_copy
    ):
        source._disable_invariant_checks = True
        source._replaying = True

        copy_ = shallow_copy(source)

        _assert_refuses_a_negative_qty(copy_)
        assert copy_._replaying is False
        assert copy_._atomic_snapshots is not source._atomic_snapshots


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

    def test_an_updated_list_is_checked_on_a_change_in_place(self, source):
        copy_ = source.model_copy(update={"tags": ["new"]}, deep=True)

        with pytest.raises(ValidationError) as exc:
            copy_.tags.append("banned")

        assert exc.value.messages == {"tags": ["must not be banned"]}
        assert copy_.tags == ["new"]

    def test_an_updated_value_is_not_copied(self, source):
        # A lock refuses a deep copy.
        source.__dict__["qty"] = threading.Lock()

        copy_ = source.model_copy(update={"qty": 7}, deep=True)

        assert copy_.qty == 7


@pytest.mark.parametrize("deep", [False, True], ids=["shallow", "deep"])
class TestUpdateOfAnAssociation:
    @pytest.fixture
    def source(self, order):
        item = order.items[0]
        item.sticker = Sticker(text="old")
        for changes in item._temp_cache.values():
            changes.clear()
        for entity in (order, item, item.sticker):
            entity.state_.mark_saved()
        return item

    @pytest.mark.parametrize(
        ("name", "value", "advice"),
        [
            (
                "parts",
                lambda: [Part(code="new")],
                "assign `parts` or call `parts.append(...)` on the copy",
            ),
            (
                "sticker",
                lambda: Sticker(text="new"),
                "assign `sticker` on the copy",
            ),
        ],
        ids=["has-many", "has-one"],
    )
    def test_the_call_raises_and_leaves_the_source_unchanged(
        self, order, source, deep, name, value, advice
    ):
        part, sticker = source.parts[0], source.sticker

        with pytest.raises(IncorrectUsageError) as exc:
            source.model_copy(update={name: value()}, deep=deep)

        message = str(exc.value)
        kind = "child list" if "append" in advice else "child entity"
        assert f"`Item.{name}` is a {kind}, so" in message
        assert f"Remove `{name}` from `update`" in message
        assert advice in message
        assert ("append" in message) is (name == "parts")
        assert source.parts == [part]
        assert source.parts[0] is part
        assert source.sticker is sticker
        for child in (part, sticker):
            assert child._root is order
            assert child._owner is source
            assert child.state_.is_changed is False
        assert source._root is order
        assert source._owner is order
        assert source.state_.is_changed is False
        assert source._temp_cache["parts"].added == {}
        assert source._temp_cache["parts"].removed == {}
        assert source._temp_cache["sticker"].change is None

    @pytest.mark.parametrize(
        "update", [None, {}, {"qty": 7}], ids=["none", "empty", "simple-field"]
    )
    def test_an_update_without_an_association_keeps_the_children(
        self, source, deep, update
    ):
        copy_ = source.model_copy(update=update, deep=deep)

        assert copy_.qty == (7 if update else 2)
        assert [part.code for part in copy_.parts] == ["p"]
        assert copy_.sticker.text == "old"
        assert (copy_.parts[0] is source.parts[0]) is (not deep)

    @pytest.mark.parametrize(
        ("name", "value"),
        [("order_id", "other"), ("size", Size(width=3))],
        ids=["link-field", "value-object"],
    )
    def test_an_update_of_another_kind_of_field_sets_the_value(
        self, source, deep, name, value
    ):
        copy_ = source.model_copy(update={name: value}, deep=deep)

        assert getattr(copy_, name) == value
        assert getattr(source, name) != value
        assert [part.code for part in copy_.parts] == ["p"]

    def test_an_update_of_a_reference_returns_a_copy(self, order, source, deep):
        copy_ = source.model_copy(update={"order": order}, deep=deep)

        assert copy_ is not source
        assert copy_.sku == "s"
        assert [part.code for part in copy_.parts] == ["p"]

    @pytest.mark.parametrize(
        "make_item",
        [
            lambda source: Item(sku="s", parts=[Part(code="p")]),
            lambda source: source.model_copy(),
        ],
        ids=["new", "shallow-copy"],
    )
    @pytest.mark.parametrize(
        "update", [{"parts": []}, {"sticker": None}], ids=["has-many", "has-one"]
    )
    def test_the_call_raises_on_an_entity_with_no_aggregate(
        self, source, deep, make_item, update
    ):
        item = make_item(source)
        assert item._root is None

        with pytest.raises(IncorrectUsageError, match="cannot change it"):
            item.model_copy(update=update, deep=deep)

        assert [part.code for part in item.parts] == ["p"]

    def test_the_advice_changes_the_children_of_the_copy(self, source, deep):
        copy_ = source.model_copy(update={"qty": 7}, deep=deep)

        copy_.parts.append(Part(code="new"))
        copy_.sticker = Sticker(text="new")

        assert [part.code for part in copy_.parts] == ["p", "new"]
        assert copy_.sticker.text == "new"
        assert [part.code for part in source.parts] == ["p"]
        assert source.sticker.text == "old"


class TestEventSourcedChild:
    @pytest.fixture
    def parcel(self):
        return self._open_parcel()

    @staticmethod
    def _open_parcel():
        parcel = Parcel._create_new(parcel_id=str(uuid4()))
        parcel.raise_(ParcelOpened(parcel_id=parcel.parcel_id))
        return parcel

    @staticmethod
    def _change_box(parcel, change):
        BOX_CHANGE["run"] = change
        parcel.raise_(BoxChanged(parcel_id=parcel.parcel_id))

    def test_a_write_on_the_copy_outside_apply_raises(self, parcel, shallow_copy):
        copy_ = shallow_copy(parcel.boxes[0])

        assert (copy_._root, copy_._owner) == (None, None)
        with pytest.raises(IncorrectUsageError, match="only an `@apply` method"):
            copy_.low = 0
        assert copy_.low == 1

    def test_an_apply_method_runs_the_invariants_of_the_copy(
        self, parcel, shallow_copy
    ):
        def raise_low_first(parcel):
            copy_ = shallow_copy(parcel.boxes[0])
            copy_.low = 10
            copy_.high = 20

        with pytest.raises(ValidationError) as exc:
            self._change_box(parcel, raise_low_first)

        assert exc.value.messages["low"] == ["must be at most high"]

    def test_replay_runs_the_invariants_of_the_copy(self, parcel, shallow_copy):
        def raise_low_first(parcel):
            copy_ = shallow_copy(parcel.boxes[0])
            copy_.low = 10
            copy_.high = 20

        self._change_box(parcel, lambda parcel: None)
        BOX_CHANGE["run"] = raise_low_first

        with pytest.raises(ValidationError) as exc:
            Parcel.from_events(parcel._events)

        assert exc.value.messages["low"] == ["must be at most high"]

    def test_an_apply_method_passes_values_that_hold_together_in_one_update(
        self, parcel
    ):
        def replace_box(parcel):
            box = parcel.boxes[0]
            copy_ = box.model_copy(update={"low": 10, "high": 20})
            parcel.boxes.remove(box)
            parcel.boxes.append(copy_)

        self._change_box(parcel, replace_box)

        for state in (parcel, Parcel.from_events(parcel._events)):
            assert [(box.low, box.high) for box in state.boxes] == [(10, 20)]

    @pytest.mark.parametrize("deep", [False, True], ids=["shallow", "deep"])
    @pytest.mark.parametrize(
        ("name", "value"),
        [("labels", lambda: [Label(text="b")]), ("seal", lambda: Seal(number="1"))],
        ids=["has-many", "has-one"],
    )
    def test_an_update_of_an_association_raises_in_and_outside_apply(
        self, parcel, name, value, deep
    ):
        def copy_box(parcel):
            parcel.boxes[0].model_copy(update={name: value()}, deep=deep)

        with pytest.raises(IncorrectUsageError, match="only an `@apply` method"):
            copy_box(parcel)

        with pytest.raises(IncorrectUsageError, match=f"assign `{name}`"):
            self._change_box(parcel, copy_box)

        assert [label.text for label in parcel.boxes[0].labels] == ["a"]
        assert parcel.boxes[0].seal is None

    @pytest.mark.parametrize("deep", [False, True], ids=["shallow", "deep"])
    def test_an_update_of_an_association_of_the_aggregate_raises(self, parcel, deep):
        def copy_parcel(parcel):
            parcel.model_copy(update={"boxes": []}, deep=deep)

        with pytest.raises(IncorrectUsageError, match="only an `@apply` method"):
            copy_parcel(parcel)

        with pytest.raises(IncorrectUsageError, match="assign `boxes`"):
            self._change_box(parcel, copy_parcel)

        assert [(box.low, box.high) for box in parcel.boxes] == [(1, 2)]

    def test_an_apply_method_keeps_the_children_of_a_shallow_copy_with_add(
        self, parcel
    ):
        def assign_labels(parcel):
            copy_ = parcel.boxes[0].model_copy()
            copy_.labels = [*copy_.labels, Label(text="b")]

        def add_label(parcel):
            box = parcel.boxes[0]
            copy_ = box.model_copy()
            copy_.labels.append(Label(text="b"))
            parcel.boxes.remove(box)
            parcel.boxes.append(copy_)

        with pytest.raises(IncorrectUsageError, match="This `Label` belongs to"):
            self._change_box(parcel, assign_labels)

        self._change_box(parcel, add_label)

        assert [label.text for label in parcel.boxes[0].labels] == ["a", "b"]

    def test_an_apply_method_changes_the_children_of_a_shallow_copy(self, parcel):
        def replace_box(parcel):
            box = parcel.boxes[0]
            copy_ = box.model_copy(update={"low": 0})
            copy_.labels = [Label(text="b")]
            copy_.labels.append(Label(text="c"))
            copy_.seal = Seal(number="1")
            parcel.boxes.remove(box)
            parcel.boxes.append(copy_)

        self._change_box(parcel, replace_box)

        (box,) = parcel.boxes
        assert box.low == 0
        assert [label.text for label in box.labels] == ["b", "c"]
        assert box.seal.number == "1"

    def test_an_apply_method_changes_a_frozen_association_of_a_shallow_copy(
        self, parcel
    ):
        def replace_box(parcel):
            box = parcel.boxes[0]
            copy_ = box.model_copy()
            copy_.stamps = [Stamp(code="a")]
            copy_.stamps.append(Stamp(code="b"))
            parcel.boxes.remove(box)
            parcel.boxes.append(copy_)

        self._change_box(parcel, replace_box)

        assert [stamp.code for stamp in parcel.boxes[0].stamps] == ["a", "b"]

    def test_a_copy_refuses_a_change_of_a_frozen_association_outside_apply(
        self, parcel
    ):
        copy_ = parcel.boxes[0].model_copy()

        with pytest.raises(IncorrectUsageError, match="only an `@apply` method"):
            copy_.stamps = [Stamp(code="a")]
        with pytest.raises(IncorrectUsageError, match="only an `@apply` method"):
            copy_.stamps.append(Stamp(code="a"))

    @pytest.mark.parametrize(
        "make_change",
        [
            lambda parcel: (
                parcel.boxes[0].model_copy(deep=True).labels.append(Label(text="b"))
            ),
            lambda parcel: parcel.model_copy().boxes.append(Box(low=1, high=2)),
            lambda parcel: parcel.model_copy(deep=True).boxes.append(
                Box(low=1, high=2)
            ),
        ],
        ids=["deep-child", "shallow-aggregate", "deep-aggregate"],
    )
    def test_an_apply_method_cannot_change_the_children_of_another_copy(
        self, parcel, make_change
    ):
        with pytest.raises(IncorrectUsageError, match="only an `@apply` method"):
            self._change_box(parcel, make_change)

    def test_replay_refuses_an_update_of_an_association(self, parcel):
        self._change_box(parcel, lambda parcel: None)
        BOX_CHANGE["run"] = lambda parcel: parcel.boxes[0].model_copy(
            update={"labels": []}
        )

        with pytest.raises(IncorrectUsageError, match="assign `labels`"):
            Parcel.from_events(parcel._events)

    def test_an_apply_method_cannot_take_the_children_of_a_copy(
        self, parcel, shallow_copy
    ):
        other = self._open_parcel()
        label = other.boxes[0].labels[0]
        copy_ = shallow_copy(other.boxes[0])

        with pytest.raises(
            IncorrectUsageError, match="This `Label` belongs to an `Parcel`"
        ):
            self._change_box(parcel, lambda parcel: parcel.boxes.append(copy_))

        assert label._root is other
        assert label._owner is other.boxes[0]
        assert copy_._root is None

    def test_an_apply_method_cannot_take_the_has_one_child_of_a_copy(
        self, parcel, shallow_copy
    ):
        other = self._open_parcel()
        self._change_box(
            other, lambda parcel: setattr(parcel.boxes[0], "seal", Seal(number="1"))
        )
        seal = other.boxes[0].seal
        copy_ = shallow_copy(other.boxes[0])
        # The labels would be refused first.
        copy_.state_.fields_cache["labels"] = []

        with pytest.raises(
            IncorrectUsageError, match="This `Seal` belongs to an `Parcel`"
        ):
            self._change_box(parcel, lambda parcel: parcel.boxes.append(copy_))

        assert seal._root is other

    def test_an_apply_method_adds_a_copy_with_an_empty_has_one(
        self, parcel, shallow_copy
    ):
        def replace_box(parcel):
            box = parcel.boxes[0]
            assert box.seal is None
            copy_ = shallow_copy(box)
            parcel.boxes.remove(box)
            parcel.boxes.append(copy_)

        self._change_box(parcel, replace_box)

        assert parcel.boxes[0].seal is None
        assert parcel.boxes[0]._root is parcel

    def test_an_apply_method_adds_a_copy_from_its_own_aggregate(
        self, parcel, shallow_copy
    ):
        def replace_box(parcel):
            box = parcel.boxes[0]
            copy_ = shallow_copy(box)
            parcel.boxes.remove(box)
            parcel.boxes.append(copy_)

        self._change_box(parcel, replace_box)

        box = parcel.boxes[0]
        assert box._root is parcel
        assert box.labels[0]._root is parcel
        assert box.labels[0]._owner is box

    def test_an_apply_method_cannot_add_a_shared_child_to_the_copy(
        self, parcel, shallow_copy
    ):
        def share_label(parcel):
            box = parcel.boxes[0]
            copy_ = shallow_copy(box)
            copy_.labels.remove(box.labels[0])
            copy_.labels.append(box.labels[0])

        with pytest.raises(IncorrectUsageError, match="This `Label` belongs to"):
            self._change_box(parcel, share_label)


class TestAddDuringConstruction:
    def test_an_invariant_that_adds_a_child_in_the_constructor_skips_pre_invariants(
        self, test_domain
    ):
        class Crate(Aggregate):
            sealed: bool = False
            parts: list["Bolt"] = field(default_factory=list)

            @invariant.pre
            def no_change_once_sealed(self):
                if self.sealed:
                    raise ValidationError({"sealed": ["must not change once sealed"]})

            @invariant.post
            def has_a_part(self):
                if not self.parts:
                    self.parts.append(Bolt(code="spare"))

        class Bolt(Entity, part_of=Crate):
            code: str | None = field(max_length=10, default=None)

        test_domain.register(Crate)
        test_domain.register(Bolt)
        test_domain.init(traverse=False)

        crate = Crate(sealed=True)

        assert [part.code for part in crate.parts] == ["spare"]
        with pytest.raises(ValidationError) as exc:
            crate.parts.append(Bolt(code="extra"))
        assert exc.value.messages == {"sealed": ["must not change once sealed"]}
