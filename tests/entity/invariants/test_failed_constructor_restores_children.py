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
    UnitOfWork,
    ValueObject,
    apply,
    atomic_change,
    current_domain,
    invariant,
)
from protean._deprecation import RemovedInProtean021Warning
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import HasMany, HasOne, Identifier, Integer, field, timestamp
from protean.fields import ValueObject as ValueObjectField
from tests.shared import FrozenClock

T0 = datetime.datetime(2020, 1, 1, tzinfo=UTC)
T1 = datetime.datetime(2026, 3, 1, 9, 30, tzinfo=UTC)


class Badge(ValueObject):
    text: str = "new"


# The order that ``Order.__init__`` saves, set by the test that needs it.
saved_on_init = []
# The changes that ``Order.__init__`` makes before it saves, or ``Tray.__init__`` makes.
changes_before_save = []
# The line that ``Order.model_post_init`` adds.
added_on_init = []
# The line whose time ``Box.model_post_init`` assigns.
retimes_on_init = []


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

        def __init__(self, **values):
            if values.get("on_init") == "save":
                for change in changes_before_save:
                    change()
                current_domain.repository_for(Order).add(saved_on_init[0])
            super().__init__(**values)

        def model_post_init(self, context):
            if self.on_init == "append early":
                self.items.append(added_on_init[0])
            super().model_post_init(context)
            if self.on_init == "refuse":
                raise ValidationError({"on_init": ["refused"]})
            if self.on_init == "crash":
                raise KeyError("crash")
            if self.on_init == "interrupt":
                raise KeyboardInterrupt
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
    seal: "Seal | None" = None

    def model_post_init(self, context):
        super().model_post_init(context)
        if self.fail:
            raise ValidationError({"fail": ["refused"]})

    @invariant.post
    def quantity_must_be_positive(self):
        if self.quantity <= 0:
            raise ValidationError({"quantity": ["Must be positive"]})


class Part(Entity, part_of=OrderItem):
    name: str | None = None


class Seal(Entity, part_of=OrderItem):
    text: str | None = None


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


class Tray(Aggregate):
    cups = HasMany("Cup")
    lid = HasOne("Lid")

    def __init__(self, **values):
        for change in changes_before_save:
            change()
        super().__init__(**values)


class Cup(Entity, part_of=Tray):
    code = Identifier(identifier=True, default=None)
    size = Integer()


class Lid(Entity, part_of=Tray):
    code = Identifier(identifier=True, default=None)
    size = Integer()


class Shipment(Aggregate):
    cap: int = 10
    pallets: list["Pallet"] = field(default_factory=list)

    def __init__(self, *, refuse=False, weigh=False, extra=None, source=None, **values):
        if weigh:
            values["pallets"][0].weight = 99
            values["pallets"][0].boxes[0].size = 99
        if source is not None:
            source.cap = 5
            source.pallets.remove(values["pallets"][0])
            source.pallets.append(Pallet(weight=7))
        if extra is not None:
            if weigh:
                extra.weight = 99
            values["pallets"] = [*values["pallets"], extra]
        super().__init__(**values)
        if refuse:
            raise ValidationError({"refuse": ["refused"]})

    @invariant.post
    def cap_must_be_positive(self):
        if self.cap <= 0:
            raise ValidationError({"cap": ["Must be positive"]})


class Pallet(Entity, part_of=Shipment):
    weight: int = 1
    boxes: list["PalletBox"] = field(default_factory=list)

    def __init__(self, *, refuse=False, **values):
        super().__init__(**values)
        if refuse:
            raise ValidationError({"refuse": ["refused"]})


class PalletBox(Entity, part_of=Pallet):
    size: int = 1


class LineAdded(Event, part_of="Cart"):
    cart_id: str = field(identifier=True)


class LineRetimed(Event, part_of="Cart"):
    cart_id: str = field(identifier=True)


class LineRepacked(Event, part_of="Cart"):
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

    @apply
    def line_retimed(self, event: LineRetimed):
        held = self.boxes[0].lines[0]
        with contextlib.suppress(ValidationError):
            Box(fail=True, retimes=held, lines=[Line()])
        held.note = "retimed"

    @apply
    def line_repacked(self, event: LineRepacked):
        self.id = event.cart_id
        line = Line()
        with contextlib.suppress(ValidationError):
            Box(fail=True, repacks=line)
        line.note = "repacked"
        self.boxes.append(Box(lines=[line]))


class Box(Entity, part_of=Cart):
    fail: bool = False
    lines: list["Line"] = field(default_factory=list)

    def __init__(self, *, retimes=None, repacks=None, **values):
        if repacks is not None:
            repacks.updated_at = T0
            values["lines"] = [repacks]
        if retimes is not None:
            retimes_on_init.append(retimes)
        super().__init__(**values)

    def model_post_init(self, context):
        super().model_post_init(context)
        while retimes_on_init:
            retimes_on_init.pop().updated_at = T0
        if self.fail:
            raise ValidationError({"fail": ["refused"]})


class Line(Entity, part_of=Box):
    note: str = "new"
    created_at: datetime.datetime = timestamp(on="create")
    updated_at: datetime.datetime = timestamp(on="save")


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    for element in (
        Badge,
        Order,
        OrderItem,
        Part,
        Seal,
        Label,
        Basket,
        Fruit,
        Card,
        Tray,
        Cup,
        Lid,
        Cart,
        Box,
        Line,
        LineAdded,
        LineRetimed,
        LineRepacked,
        Shipment,
        Pallet,
        PalletBox,
    ):
        test_domain.register(element)
    test_domain.init(traverse=False)
    yield
    saved_on_init.clear()
    changes_before_save.clear()
    added_on_init.clear()
    retimes_on_init.clear()


def _order(**values):
    return Order(badge=Badge(), **values)


def _refuse(key, **values):
    """Build an order that fails, and check that ``key`` is the only field it reports."""
    with pytest.raises(ValidationError) as exc:
        Order(**values)
    assert set(exc.value.messages) == {key}


def _refuse_held(**values):
    """Build an order from a child that another aggregate holds."""
    with pytest.raises(IncorrectUsageError, match="belongs to an aggregate object"):
        Order(badge=Badge(), **values)


def _raise_through(error, **values):
    with pytest.raises(error):
        Order(badge=Badge(), **values)


def _too_many(values):
    children = [*values.get("items", []), OrderItem(), OrderItem(), OrderItem()]
    _refuse("items", **{**values, "badge": Badge(), "items": children})


# Each of these builds fails before the constructor links a child.
EARLY_FAILURE_POINTS = [
    pytest.param(
        lambda values: _refuse("badge", **values), id="missing annotated value object"
    ),
    pytest.param(
        lambda values: _refuse("code", badge=Badge(), code="bad", **values),
        id="after validator",
    ),
]

FAILURE_POINTS = [
    pytest.param(
        lambda values: _refuse("cap", badge=Badge(), cap=0, **values),
        id="post invariant",
    ),
    pytest.param(_too_many, id="child rule"),
    pytest.param(
        lambda values: _refuse("on_init", badge=Badge(), on_init="refuse", **values),
        id="model_post_init",
    ),
    pytest.param(
        lambda values: _raise_through(KeyError, on_init="crash", **values),
        id="model_post_init with another error",
    ),
    pytest.param(
        lambda values: _raise_through(KeyboardInterrupt, on_init="interrupt", **values),
        id="model_post_init with a BaseException",
    ),
    *EARLY_FAILURE_POINTS,
]


@pytest.mark.parametrize(
    "fail",
    [
        pytest.param(lambda values: _refuse_held(**values), id="held child"),
        *EARLY_FAILURE_POINTS,
    ],
)
class TestHeldChildren:
    def test_held_items_stay_with_their_order(self, fail):
        items = [OrderItem(parts=[Part()]), OrderItem(parts=[Part()])]
        parts = [item.parts[0] for item in items]
        first = _order(items=items)

        fail({"items": items})

        assert first.items == items
        for item, part in zip(items, parts, strict=True):
            assert item._root is first
            assert item._owner is first
            assert item.order_id == first.id
            assert item.order is first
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


@pytest.mark.parametrize("fail", FAILURE_POINTS)
class TestEachFailurePoint:
    def test_a_new_item_stays_unattached_and_can_join_later(self, fail):
        part = Part()
        item = OrderItem(parts=[part])

        fail({"items": [item]})

        assert item._root is None
        assert item._owner is None
        assert item.order_id is None
        assert part._root is None
        assert part._owner is item

        order = _order(items=[item])
        assert order.items == [item]
        assert item.order is order
        assert item._root is order
        assert part._root is order

    def test_a_new_label_stays_unattached(self, fail):
        label = Label()

        fail({"label": label})

        assert label._root is None
        assert label._owner is None
        assert label.order_id is None


def test_children_of_has_many_and_has_one_descriptors_stay_with_their_aggregate():
    fruit, card = Fruit(), Card()
    first = Basket(badge=Badge(), fruits=[fruit], card=card)

    with pytest.raises(IncorrectUsageError, match="belongs to an aggregate object"):
        Basket(badge=Badge(), fruits=[fruit], card=card)

    assert first.fruits == [fruit]
    assert first.card is card
    for child in (fruit, card):
        assert child._root is first
        assert child._owner is first
        assert child.basket_id == first.id
        assert child.basket is first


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
def test_new_children_of_has_many_and_has_one_descriptors_can_join_later(
    values, messages
):
    fruit, card = Fruit(), Card()

    with pytest.raises(ValidationError) as exc:
        Basket(fruits=[fruit], card=card, **values)
    assert exc.value.messages == messages

    for child in (fruit, card):
        assert child._root is None
        assert child._owner is None
        assert child.basket_id is None

    basket = Basket(badge=Badge(), fruits=[fruit], card=card)
    assert fruit.basket is basket
    assert card.basket is basket


class TestAnOverriddenInit:
    def test_a_held_pallet_stays_with_its_shipment(self, test_domain):
        box = PalletBox()
        pallet = Pallet(boxes=[box])
        first = Shipment(pallets=[pallet])

        with pytest.raises(IncorrectUsageError, match="This `Pallet` belongs to"):
            Shipment(weigh=True, pallets=[pallet])

        assert pallet.weight == 1
        assert box.size == 1
        assert pallet._root is first
        assert pallet._owner is first
        assert pallet.shipment is first
        assert box._root is first
        assert box._owner is pallet
        test_domain.repository_for(Shipment).add(first)
        assert test_domain.repository_for(Shipment).get(first.id).pallets == [pallet]

    @pytest.mark.parametrize(
        "values, key",
        [
            pytest.param({"cap": 0}, "cap", id="post invariant"),
            pytest.param({"cap": "many"}, "cap", id="field check"),
            pytest.param({"refuse": True}, "refuse", id="the override"),
        ],
    )
    def test_a_change_made_before_the_base_constructor_is_undone(self, values, key):
        box = PalletBox()
        pallet = Pallet(boxes=[box])

        with pytest.raises(ValidationError) as exc:
            Shipment(weigh=True, pallets=[pallet], **values)
        assert set(exc.value.messages) == {key}

        assert pallet.weight == 1
        assert box.size == 1
        assert pallet._root is None
        assert box._owner is pallet

    def test_a_pallet_the_override_adds_stays_unattached(self):
        pallet, extra = Pallet(), Pallet()

        with pytest.raises(ValidationError) as exc:
            Shipment(cap=0, extra=extra, pallets=[pallet])
        assert set(exc.value.messages) == {"cap"}

        for each in (pallet, extra):
            assert each._root is None
            assert each.shipment is None

    def test_a_pallet_under_another_name_keeps_an_earlier_change(self):
        pallet, extra = Pallet(boxes=[PalletBox()]), Pallet()

        with pytest.raises(ValidationError) as exc:
            Shipment(cap=0, weigh=True, extra=extra, pallets=[pallet])
        assert set(exc.value.messages) == {"cap"}

        assert pallet.weight == 1
        assert extra.weight == 99
        assert extra._root is None

    def test_a_change_to_the_other_shipment_stays(self):
        pallet = Pallet()
        first = Shipment(pallets=[pallet])

        with pytest.raises(IncorrectUsageError, match="This `Pallet` belongs to"):
            Shipment(source=first, pallets=[pallet])

        assert first.cap == 5
        assert [each.weight for each in first.pallets] == [7]

    def test_a_held_box_stays_with_its_pallet(self):
        box = PalletBox()
        pallet = Pallet(boxes=[box])

        with pytest.raises(ValidationError):
            Pallet(refuse=True, boxes=[box])

        assert box._owner is pallet
        assert box.pallet_id == pallet.id


def test_a_version_of_the_wrong_type_leaves_a_new_item_unattached():
    item = OrderItem()

    with pytest.raises(TypeError):
        _order(_version="1", items=[item])

    assert item._root is None
    assert item.order is None


def test_model_validate_restores_a_new_item():
    item = OrderItem()

    with pytest.raises(ValidationError):
        Order.model_validate({"badge": Badge(), "cap": 0, "items": [item]})

    assert item._root is None
    assert item.order is None


def test_an_item_an_override_adds_still_waits_for_an_order():
    item = OrderItem()
    added_on_init.append(item)

    _refuse("cap", badge=Badge(), cap=0, on_init="append early")

    item.quantity = -5
    assert item.quantity == -5


def test_children_saved_during_the_failed_call_can_be_saved_again(test_domain):
    part = Part(name="bolt")
    item = OrderItem(parts=[part])
    first = _order(items=[item])
    saved_on_init.append(first)

    _refuse_held(on_init="save", items=[item])

    assert item._root is first
    assert not item.state_.is_new
    assert not part.state_.is_new

    part.name = "nut"
    repository = test_domain.repository_for(Order)
    repository.add(first)
    loaded = repository.get(first.id)
    assert loaded.items == [item]
    assert [each.name for each in loaded.items[0].parts] == ["nut"]


class TestASaveDuringTheFailedCall:
    """The next save of the order stores the children that its items hold after the failure."""

    @pytest.fixture(params=[False, True], ids=["new", "stored"])
    def stored(self, request):
        """Whether the order is saved before the failed call."""
        return request.param

    @pytest.fixture
    def fail_after_save(self, test_domain, stored):
        def fail(first, *changes):
            if stored:
                test_domain.repository_for(Order).add(first)
            saved_on_init.append(first)
            changes_before_save.extend(changes)
            _refuse_held(on_init="save", items=first.items)

        return fail

    @staticmethod
    def _save_and_load(test_domain, first):
        repository = test_domain.repository_for(Order)
        repository.add(first)
        return repository.get(first.id)

    def test_an_added_part_is_deleted(self, test_domain, fail_after_save):
        item = OrderItem(parts=[Part(name="bolt")])
        first = _order(items=[item])

        fail_after_save(first, lambda: item.parts.append(Part(name="nut")))

        assert [part.name for part in item.parts] == ["bolt"]
        loaded = self._save_and_load(test_domain, first)
        assert [part.name for part in loaded.items[0].parts] == ["bolt"]
        assert len(test_domain.repository_for(Part)._dao.query.all().items) == 1

    def test_a_removed_part_is_stored_again(self, test_domain, fail_after_save):
        item = OrderItem(parts=[Part(name="bolt"), Part(name="nut")])
        first = _order(items=[item])

        fail_after_save(first, lambda: item.parts.pop())

        assert [part.name for part in item.parts] == ["bolt", "nut"]
        loaded = self._save_and_load(test_domain, first)
        assert {part.name for part in loaded.items[0].parts} == {"bolt", "nut"}

    def test_a_replaced_part_is_stored_again(self, test_domain, fail_after_save):
        part = Part(name="bolt")
        item = OrderItem(parts=[part])
        first = _order(items=[item])

        fail_after_save(
            first,
            lambda: item.parts.remove(part),
            lambda: item.parts.append(Part(id=part.id, name="nut")),
        )

        assert item.parts[0] is part
        loaded = self._save_and_load(test_domain, first)
        assert [each.name for each in loaded.items[0].parts] == ["bolt"]

    def test_a_part_moved_to_another_item_moves_back(
        self, test_domain, fail_after_save
    ):
        part = Part(name="bolt")
        item, other = OrderItem(parts=[part]), OrderItem()
        first = _order(items=[item, other])

        fail_after_save(
            first, lambda: item.parts.remove(part), lambda: other.parts.append(part)
        )

        loaded = self._save_and_load(test_domain, first)
        by_id = {each.id: [p.name for p in each.parts] for each in loaded.items}
        assert by_id == {item.id: ["bolt"], other.id: []}

    @pytest.mark.parametrize("before", ["old", None])
    @pytest.mark.parametrize("during", ["refused", None])
    def test_a_replaced_seal_is_stored_again(
        self, test_domain, fail_after_save, before, during
    ):
        item = OrderItem(seal=Seal(text=before) if before else None)
        first = _order(items=[item])

        fail_after_save(
            first,
            lambda: setattr(item, "seal", Seal(text=during) if during else None),
        )

        loaded = self._save_and_load(test_domain, first)
        seal = loaded.items[0].seal
        assert (seal and seal.text) == before
        stored = test_domain.repository_for(Seal)._dao.query.all().items
        assert [each.text for each in stored] == ([before] if before else [])

    def test_children_saved_and_then_deleted_are_stored_again(
        self, test_domain, fail_after_save
    ):
        item = OrderItem(parts=[Part(name="bolt")], seal=Seal(text="old"))
        first = _order(items=[item])

        def save_changed_children():
            item.parts[0].name = "changed"
            item.seal.text = "changed"
            test_domain.repository_for(Order).add(first)

        fail_after_save(
            first,
            save_changed_children,
            lambda: item.parts.clear(),
            lambda: setattr(item, "seal", None),
        )

        loaded = self._save_and_load(test_domain, first)
        assert [part.name for part in loaded.items[0].parts] == ["bolt"]
        assert loaded.items[0].seal.text == "old"

    def test_a_rolled_back_save_leaves_the_part_to_be_stored(
        self, test_domain, fail_after_save
    ):
        item = OrderItem(parts=[Part(name="bolt")])
        first = _order(items=[item])

        with pytest.raises(KeyError), UnitOfWork():
            fail_after_save(first, lambda: item.parts.append(Part(name="nut")))
            raise KeyError("undo")

        loaded = self._save_and_load(test_domain, first)
        assert [part.name for part in loaded.items[0].parts] == ["bolt"]


class TestAnIdentifierAssignedDuringTheFailedCall:
    """A child that a save stored keeps the identifier its row has."""

    @pytest.fixture
    def tray(self):
        return Tray(cups=[Cup(size=1)], lid=Lid(size=1))

    @staticmethod
    def _refuse_after(*changes, tray):
        changes_before_save.extend(changes)
        with pytest.raises(IncorrectUsageError, match="belongs to an aggregate object"):
            Tray(cups=tray.cups, lid=tray.lid)

    @staticmethod
    def _assign_identifiers(tray):
        tray.cups[0].code = "cup-1"
        tray.lid.code = "lid-1"
        tray.cups[0].size = tray.lid.size = 2

    @pytest.mark.parametrize("deleted", [False, True])
    def test_a_saved_child_can_be_saved_again(self, test_domain, tray, deleted):
        cup, lid = tray.cups[0], tray.lid
        repository = test_domain.repository_for(Tray)

        def delete():
            if deleted:
                for child_cls, child in ((Cup, cup), (Lid, lid)):
                    test_domain.repository_for(child_cls)._dao.delete(child)

        self._refuse_after(
            lambda: self._assign_identifiers(tray),
            lambda: repository.add(tray),
            delete,
            tray=tray,
        )

        assert (cup.code, cup.size, cup.tray_id) == ("cup-1", 1, tray.id)
        assert (lid.code, lid.size, lid.tray_id) == ("lid-1", 1, tray.id)

        repository.add(tray)
        for child_cls, code in ((Cup, "cup-1"), (Lid, "lid-1")):
            rows = test_domain.repository_for(child_cls)._dao.query.all().items
            assert [(row.code, row.size, row.tray_id) for row in rows] == [
                (code, 1, tray.id)
            ]

    def test_an_unsaved_child_loses_the_identifier(self, tray):
        self._refuse_after(lambda: self._assign_identifiers(tray), tray=tray)

        assert tray.cups[0].code is None
        assert tray.lid.code is None

    def test_a_child_of_a_rolled_back_save_loses_the_identifier(
        self, test_domain, tray
    ):
        with pytest.raises(KeyError), UnitOfWork():
            self._refuse_after(
                lambda: self._assign_identifiers(tray),
                lambda: test_domain.repository_for(Tray).add(tray),
                tray=tray,
            )
            raise KeyError("undo")

        assert tray.cups[0].state_.is_new
        self._assign_identifiers(tray)
        test_domain.repository_for(Tray).add(tray)
        loaded = test_domain.repository_for(Tray).get(tray.id)
        assert [cup.code for cup in loaded.cups] == ["cup-1"]


def test_a_part_stays_with_its_item_when_another_item_fails():
    part = Part()
    held_item = OrderItem(parts=[part])

    with pytest.raises(ValidationError):
        OrderItem(fail=True, parts=[part])

    assert part._root is None
    assert part._owner is held_item
    assert part.order_item_id == held_item.id
    assert held_item.parts == [part]


def test_a_part_stays_with_the_new_item_that_a_failed_order_was_given():
    part = Part()
    OrderItem(parts=[part])
    new_item = OrderItem(parts=[part])

    _refuse("cap", badge=Badge(), cap=0, items=[new_item])

    assert part._owner is new_item
    assert part.order_item_id == new_item.id
    assert new_item._owner is None


def test_a_new_item_given_in_two_fields_stays_unattached():
    item = OrderItem()

    with pytest.raises(ValidationError):
        _order(cap=0, items=[item], spares=[item])

    assert item._owner is None
    assert item.order_id is None
    assert item.spare_order_id is None
    assert item.order is None


def test_a_changed_item_takes_back_its_field_values():
    item = OrderItem(quantity=2, tags=["old"])
    tags = item.tags

    _refuse("on_init", badge=Badge(), on_init="change", items=[item])

    assert item.quantity == 2
    assert item.tags == ["old"]
    assert item.tags is tags
    assert item._root is None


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

    with contextlib.suppress(ValidationError):
        OrderItem(fail=True, parts=[part])
    _refuse("cap", badge=Badge(), cap=0, items=[item])

    assert item._root is None
    assert item.order is None
    assert part._root is None
    assert part._owner is item


def test_an_atomic_change_goes_on_after_a_failed_constructor():
    item = OrderItem()
    first = _order(items=[item])

    with atomic_change(first):
        _refuse_held(items=[item])
        item.quantity = 5

    assert item.quantity == 5
    assert item._root is first

    with pytest.raises(ValidationError), atomic_change(first):
        _refuse_held(items=[item])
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

        _refuse_held(items=[item])

        assert not item.state_.is_changed
        assert item._root is loaded
        assert item.order_id == loaded.id

    def test_an_item_loaded_without_its_order_stays_unchanged(
        self, test_domain, loaded
    ):
        item = test_domain.repository_for(OrderItem).get(loaded.items[0].id)
        assert item._root is None

        _refuse("cap", badge=Badge(), cap=0, items=[item])

        assert not item.state_.is_changed
        assert item._root is None
        assert item.order_id == loaded.id

    def test_a_part_read_after_the_failure_joins_the_order_that_holds_it(self, loaded):
        item = loaded.items[0]

        _refuse_held(items=[item])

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


def test_a_handler_keeps_the_time_a_failed_constructor_assigned_to_another_line(
    test_domain,
):
    test_domain.clock = FrozenClock(T1)
    cart = Cart._create_new()
    cart.raise_(LineAdded(cart_id=cart.id))

    cart.raise_(LineRetimed(cart_id=cart.id))

    line = cart.boxes[0].lines[0]
    assert line.note == "retimed"
    assert line.updated_at == T0


def test_a_handler_keeps_the_time_an_override_assigned_before_it_passed_the_line_on(
    test_domain,
):
    test_domain.clock = FrozenClock(T1)
    cart = Cart._create_new()

    cart.raise_(LineRepacked(cart_id=cart.id))

    line = cart.boxes[0].lines[0]
    assert line.note == "repacked"
    assert line.updated_at == T0


def test_a_successful_constructor_moves_a_part_of_an_unattached_item():
    part = Part()
    OrderItem(parts=[part])

    second = OrderItem(parts=[part])
    order = _order(items=[second])

    assert part._owner is second
    assert part.order_item_id == second.id
    assert part.order_item is second
    assert part._root is order
