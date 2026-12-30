"""A constructor that fails gives each child it was passed the state the child had before the call."""

import contextlib
import datetime
from datetime import UTC

import pytest
from pydantic import field_validator

from protean import (
    Aggregate,
    Entity,
    Event,
    ValueObject,
    apply,
    atomic_change,
    invariant,
)
from protean._deprecation import RemovedInProtean021Warning
from protean.exceptions import ValidationError
from protean.fields import HasMany, HasOne, Integer, field, timestamp
from protean.fields import ValueObject as ValueObjectField
from tests.shared import FrozenClock

T1 = datetime.datetime(2026, 3, 1, 9, 30, tzinfo=UTC)


class Badge(ValueObject):
    text: str = "new"


with pytest.warns(RemovedInProtean021Warning):

    class Order(Aggregate):
        cap: int = 10
        code: str = "ok"
        on_init: str | None = None
        badge: Badge
        items: list["OrderItem"] = field(default_factory=list, max_length=2)
        spares: list["OrderItem"] = field(default_factory=list, via="spare_order_id")
        label: "Label | None" = None

        @field_validator("code", mode="after")
        @classmethod
        def code_must_not_be_bad(cls, value):
            if value == "bad":
                raise ValueError("bad code")
            return value

        def model_post_init(self, context):
            super().model_post_init(context)
            if self.on_init == "refuse":
                raise ValidationError({"on_init": ["refused"]})
            if self.on_init == "crash":
                raise KeyError("crash")
            if self.on_init == "change":
                self.items[0].quantity = 7
                self.items[0].tags.append("changed")
                raise ValidationError({"on_init": ["refused"]})
            if self.on_init == "nested":
                with contextlib.suppress(ValidationError):
                    OrderItem(fail=True, parts=self.items[0].parts)

        @invariant.post
        def cap_must_be_positive(self):
            if self.cap <= 0:
                raise ValidationError({"cap": ["Must be positive"]})


class OrderItem(Entity, part_of=Order):
    fail: bool = False
    quantity: int = 1
    tags: list[str] = field(default_factory=list)
    parts: list["Part"] = field(default_factory=list)

    def model_post_init(self, context):
        super().model_post_init(context)
        if self.fail:
            raise ValidationError({"fail": ["refused"]})


class Part(Entity, part_of=OrderItem):
    name: str | None = None


class Label(Entity, part_of=Order):
    text: str | None = None


class Basket(Aggregate):
    cap = Integer(default=10)
    badge = ValueObjectField(Badge, required=True)
    fruits = HasMany("Fruit")
    card = HasOne("Card")

    @invariant.post
    def cap_must_be_positive(self):
        if self.cap <= 0:
            raise ValidationError({"cap": ["Must be positive"]})


class Fruit(Entity, part_of=Basket):
    weight = Integer(default=1)


class Card(Entity, part_of=Basket):
    size = Integer(default=1)


class LineAdded(Event, part_of="Cart"):
    cart_id: str = field(identifier=True)


class Cart(Aggregate, event_sourced=True):
    boxes: list["Box"] = field(default_factory=list)

    @apply
    def line_added(self, event: LineAdded):
        self.id = event.cart_id
        line = Line()
        with contextlib.suppress(ValidationError):
            Box(fail=True, lines=[line])
        self.boxes.append(Box(lines=[line]))


class Box(Entity, part_of=Cart):
    fail: bool = False
    lines: list["Line"] = field(default_factory=list)

    def model_post_init(self, context):
        super().model_post_init(context)
        if self.fail:
            raise ValidationError({"fail": ["refused"]})


class Line(Entity, part_of=Box):
    created_at: datetime.datetime = timestamp(on="create")
    updated_at: datetime.datetime = timestamp(on="save")


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    for element in (
        Badge,
        Order,
        OrderItem,
        Part,
        Label,
        Basket,
        Fruit,
        Card,
        Cart,
        Box,
        Line,
        LineAdded,
    ):
        test_domain.register(element)
    test_domain.init(traverse=False)


def _order(**values):
    return Order(badge=Badge(), **values)


def _refuse(error=ValidationError, **values):
    with pytest.raises(error):
        Order(**values)


def _too_many(values):
    children = [*values.get("items", []), OrderItem(), OrderItem(), OrderItem()]
    _refuse(**{**values, "badge": Badge(), "items": children})


FAILURE_POINTS = [
    pytest.param(
        lambda values: _refuse(badge=Badge(), cap=0, **values), id="post invariant"
    ),
    pytest.param(_too_many, id="child rule"),
    pytest.param(
        lambda values: _refuse(badge=Badge(), on_init="refuse", **values),
        id="model_post_init",
    ),
    pytest.param(
        lambda values: _refuse(KeyError, badge=Badge(), on_init="crash", **values),
        id="model_post_init with another error",
    ),
    # The last two fail before the constructor links a child.
    pytest.param(lambda values: _refuse(**values), id="missing annotated value object"),
    pytest.param(
        lambda values: _refuse(badge=Badge(), code="bad", **values),
        id="after validator",
    ),
]


@pytest.mark.parametrize("fail", FAILURE_POINTS)
class TestEachFailurePoint:
    def test_a_held_item_stays_with_its_order(self, fail):
        part = Part()
        item = OrderItem(parts=[part])
        first = _order(items=[item])

        fail({"items": [item]})

        assert item._root is first
        assert item._owner is first
        assert item.order_id == first.id
        assert item.order is first
        assert first.items == [item]
        assert part._root is first
        assert part._owner is item
        assert part.order_item is item

    def test_a_held_label_stays_with_its_order(self, fail):
        label = Label()
        first = _order(label=label)

        fail({"label": label})

        assert label._root is first
        assert label._owner is first
        assert label.order_id == first.id
        assert label.order is first
        assert first.label is label

    def test_a_new_item_stays_unattached_and_can_join_later(self, fail):
        item = OrderItem()

        fail({"items": [item]})

        assert item._root is None
        assert item._owner is None
        assert item.order_id is None

        order = _order(items=[item])
        assert order.items == [item]
        assert item.order is order
        assert item._root is order


@pytest.mark.parametrize(
    "values, messages",
    [
        pytest.param(
            {"badge": Badge(), "cap": 0},
            {"cap": ["Must be positive"]},
            id="post invariant",
        ),
        # The constructor reports it after it has linked the children.
        pytest.param({}, {"badge": ["is required"]}, id="missing value object"),
    ],
)
def test_children_of_has_many_and_has_one_descriptors_stay_with_their_aggregate(
    values, messages
):
    fruit, card = Fruit(), Card()
    first = Basket(badge=Badge(), fruits=[fruit], card=card)

    with pytest.raises(ValidationError) as exc:
        Basket(fruits=[fruit], card=card, **values)
    assert exc.value.messages == messages

    assert first.fruits == [fruit]
    assert first.card is card
    for child in (fruit, card):
        assert child._root is first
        assert child._owner is first
        assert child.basket_id == first.id
        assert child.basket is first


def test_a_part_stays_with_its_item_when_another_item_fails():
    part = Part()
    held_item = OrderItem(parts=[part])
    first = _order(items=[held_item])

    with pytest.raises(ValidationError):
        OrderItem(fail=True, parts=[part])

    assert part._root is first
    assert part._owner is held_item
    assert part.order_item_id == held_item.id
    assert held_item.parts == [part]


def test_a_part_stays_with_the_new_item_that_a_failed_order_was_given():
    part = Part()
    _order(items=[OrderItem(parts=[part])])
    new_item = OrderItem(parts=[part])

    _refuse(badge=Badge(), cap=0, items=[new_item])

    assert part._owner is new_item
    assert part.order_item_id == new_item.id
    assert new_item._owner is None


def test_an_item_given_in_two_fields_stays_with_its_order():
    item = OrderItem()
    first = _order(items=[item])

    _refuse(badge=Badge(), cap=0, items=[item], spares=[item])

    assert item._owner is first
    assert item.order_id == first.id
    assert item.spare_order_id is None
    assert item.order is first


def test_a_changed_item_takes_back_its_field_values():
    item = OrderItem(quantity=2, tags=["old"])
    first = _order(items=[item])
    tags = item.tags

    _refuse(badge=Badge(), on_init="change", items=[item])

    assert item.quantity == 2
    assert item.tags == ["old"]
    assert item.tags is tags
    assert item._root is first


def test_a_failure_caught_inside_a_constructor_undoes_only_the_inner_call():
    part = Part()
    item = OrderItem(parts=[part])

    order = _order(on_init="nested", items=[item])

    assert part._owner is item
    assert part._root is order
    assert part.order_item_id == item.id
    assert item.order is order


def test_an_outer_failure_after_an_inner_one_restores_the_item():
    part = Part()
    item = OrderItem(parts=[part])
    first = _order(items=[item])

    with contextlib.suppress(ValidationError):
        OrderItem(fail=True, parts=[part])
    _refuse(badge=Badge(), cap=0, items=[item])

    assert item._root is first
    assert item.order is first
    assert part._root is first
    assert part._owner is item


def test_an_atomic_change_goes_on_after_a_failed_constructor():
    item = OrderItem()
    first = _order(items=[item])

    with atomic_change(first):
        _refuse(badge=Badge(), cap=0, items=[item])
        item.quantity = 5

    assert item.quantity == 5
    assert item._root is first

    with pytest.raises(ValidationError), atomic_change(first):
        _refuse(badge=Badge(), cap=0, items=[item])
        item.quantity = 6
        first.cap = 0

    assert item.quantity == 5
    assert first.cap == 10
    assert item.order is first


class TestLoadedChildren:
    @pytest.fixture
    def loaded(self, test_domain):
        order = _order(items=[OrderItem(parts=[Part(name="bolt")])])
        test_domain.repository_for(Order).add(order)
        return test_domain.repository_for(Order).get(order.id)

    def test_a_loaded_item_stays_unchanged(self, loaded):
        item = loaded.items[0]
        assert not item.state_.is_changed

        _refuse(badge=Badge(), cap=0, items=[item])

        assert not item.state_.is_changed
        assert item._root is loaded
        assert item.order_id == loaded.id

    def test_a_part_read_after_the_failure_joins_the_order_that_holds_it(self, loaded):
        item = loaded.items[0]

        _refuse(badge=Badge(), cap=0, items=[item])

        assert [part.name for part in item.parts] == ["bolt"]
        assert item.parts[0]._root is loaded
        assert item.parts[0]._owner is item


def test_a_handler_that_catches_the_failure_stamps_the_child_it_adds(test_domain):
    test_domain.clock = FrozenClock(T1)
    cart = Cart._create_new()

    cart.raise_(LineAdded(cart_id=cart.id))

    raised_at = cart._events[-1]._metadata.headers.time
    line = cart.boxes[0].lines[0]
    assert line.created_at == raised_at
    assert line.updated_at == raised_at


def test_a_successful_constructor_moves_a_held_item():
    part = Part()
    item = OrderItem(parts=[part])
    _order(items=[item])

    second = _order(items=[item])

    assert item._root is second
    assert item._owner is second
    assert item.order_id == second.id
    assert item.order is second
    assert part._root is second
