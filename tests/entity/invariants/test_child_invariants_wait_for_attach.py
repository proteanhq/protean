"""An entity runs its invariants once an aggregate holds it, and its field checks from the start."""

from enum import Enum
from uuid import uuid4

import pytest

from protean import Aggregate, Entity, Event, apply, atomic_change, invariant
from protean.exceptions import ValidationError
from protean.fields import HasMany, HasOne, Identifier, Integer, Status, String, field

TOO_MANY = {"quantity": ["Over the order's maximum"]}
PART_BROKEN = {"name": ["Part is broken"]}

checked: list[str] = []


class Stage(Enum):
    OPEN = "OPEN"
    PACKED = "PACKED"
    SENT = "SENT"


class Order(Aggregate):
    max_quantity: Integer(default=10)
    max_items: Integer(default=10)
    items = HasMany("OrderItem")
    label = HasOne("Label")

    @invariant.post
    def maximum_must_be_positive(self):
        if self.max_quantity <= 0:
            raise ValidationError({"max_quantity": ["Must be positive"]})


class OrderItem(Entity, part_of=Order):
    quantity: Integer(default=1)
    note: String(max_length=5)
    stage: Status(
        Stage,
        default="OPEN",
        transitions={"OPEN": ["PACKED"], "PACKED": ["SENT"]},
    )
    parts = HasMany("Part")
    tag = HasOne("Tag")

    @invariant.post(code="ITEM_OVER_MAXIMUM")
    def quantity_must_fit_the_order(self):
        checked.append("item")
        if self.quantity > self.order.max_quantity:
            raise ValidationError({"quantity": ["Over the order's maximum"]})

    @invariant.post
    def items_must_fit_the_order(self):
        if len(self.order.items) > self.order.max_items:
            raise ValidationError({"_entity": ["The order holds too many items"]})


class Part(Entity, part_of=OrderItem):
    name: String(max_length=20)

    @invariant.post(code="PART_BROKEN")
    def part_must_not_be_broken(self):
        if self.name == "broken":
            raise ValidationError({"name": ["Part is broken"]})


class Tag(Entity, part_of=OrderItem):
    name: String(max_length=20)

    @invariant.post
    def tag_must_not_be_broken(self):
        if self.name == "broken":
            raise ValidationError({"name": ["Tag is broken"]})


class Label(Entity, part_of=Order):
    text: String(max_length=20)
    stamp = HasOne("Stamp")

    @invariant.post(code="LABEL_BROKEN")
    def label_must_not_be_broken(self):
        checked.append("label")
        if self.text == "broken":
            raise ValidationError({"text": ["Label is broken"]})


class Stamp(Entity, part_of=Label):
    ink: String(max_length=20)

    @invariant.post
    def ink_must_not_be_dry(self):
        if self.ink == "dry":
            raise ValidationError({"ink": ["Ink is dry"]})


class Vault(Aggregate):
    boxes = HasMany("Box")


class Box(Entity, part_of=Vault):
    content: String(max_length=20)
    sealed: String(max_length=20)

    @invariant.pre
    def sealed_box_takes_no_change(self):
        if self.sealed == "yes":
            raise ValidationError({"_entity": ["The box is sealed"]})


def _refuse_bent(valves):
    if any(valve.shape == "bent" for valve in valves):
        raise ValueError("holds a bent valve")


class Garage(Aggregate):
    engines = HasMany("Engine")


class Engine(Entity, part_of=Garage):
    pistons: list["Piston"]
    valves: list["Valve"] = field(
        default_factory=list,
        min_length=1,
        max_length=2,
        validators=[_refuse_bent],
    )
    casing: "Casing"


class Piston(Entity, part_of=Engine):
    size: Integer(default=1)


class Valve(Entity, part_of=Engine):
    shape: String(max_length=20)


class Casing(Entity, part_of=Engine):
    metal: String(max_length=20)


class CartOpened(Event, part_of="Cart"):
    cart_id: Identifier(required=True)


class LineAdded(Event, part_of="Cart"):
    cart_id: Identifier(required=True)
    name: String(required=True)


class Cart(Aggregate, event_sourced=True):
    cart_id: Identifier(identifier=True)
    lines = HasMany("Line")

    @apply
    def opened(self, event: CartOpened):
        self.cart_id = event.cart_id

    @apply
    def line_added(self, event: LineAdded):
        self.add_lines(Line(name=event.name))


class Line(Entity, part_of=Cart):
    name: String(max_length=50)

    @invariant.post
    def name_must_not_be_broken(self):
        if self.name == "broken":
            raise ValidationError({"name": ["Line is broken"]})


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    for element in (
        Order,
        OrderItem,
        Part,
        Tag,
        Label,
        Stamp,
        Vault,
        Box,
        Garage,
        Engine,
        Piston,
        Valve,
        Casing,
        Cart,
        Line,
        CartOpened,
        LineAdded,
    ):
        test_domain.register(element)
    test_domain.init(traverse=False)
    checked.clear()


class TestUnattachedEntity:
    def test_a_build_and_a_write_pass_a_failing_post_invariant(self):
        item = OrderItem(quantity=50)
        item.quantity = 60

        assert item.quantity == 60
        assert checked == []

    def test_a_write_passes_a_failing_pre_invariant(self):
        box = Box(content="gold", sealed="yes")
        box.content = "silver"

        assert box.content == "silver"

    def test_a_field_check_runs_on_build_and_on_write(self):
        with pytest.raises(ValidationError) as exc:
            OrderItem(note="too long")
        assert list(exc.value.messages) == ["note"]

        item = OrderItem(note="ok")
        with pytest.raises(ValidationError) as exc:
            item.note = "too long"
        assert list(exc.value.messages) == ["note"]
        assert item.note == "ok"

    def test_a_forbidden_status_transition_raises(self):
        item = OrderItem()

        with pytest.raises(ValidationError) as exc:
            item.stage = "SENT"

        assert list(exc.value.messages) == ["stage"]
        assert item.stage == "OPEN"

    @pytest.mark.parametrize(
        "attach",
        [
            pytest.param(lambda item, part: item.add_parts(part), id="add"),
            pytest.param(lambda item, part: item.parts.append(part), id="append"),
            pytest.param(lambda item, part: setattr(item, "parts", [part]), id="list"),
        ],
    )
    def test_taking_a_failing_child_raises_at_the_aggregate(self, attach):
        item = OrderItem()
        attach(item, Part(name="broken"))
        assert [part.name for part in item.parts] == ["broken"]

        order = Order()
        with pytest.raises(ValidationError) as exc:
            order.add_items(item)

        assert exc.value.messages == PART_BROKEN
        assert exc.value.codes == ["PART_BROKEN"]
        assert order.items == []


def _engine(**values):
    return Engine(
        **{
            "pistons": [Piston()],
            "valves": [Valve(shape="round")],
            "casing": Casing(metal="iron"),
            **values,
        }
    )


class TestChildFieldChecksOnAnUnattachedEntity:
    @pytest.mark.parametrize(
        "empty",
        [
            pytest.param(lambda e: e.pistons.remove(e.pistons[0]), id="remove"),
            pytest.param(lambda e: e.pistons.pop(), id="pop"),
            pytest.param(lambda e: e.pistons.clear(), id="clear"),
            pytest.param(lambda e: e.pistons.__delitem__(0), id="del"),
            pytest.param(lambda e: e.remove_pistons(e.pistons[0]), id="remove-method"),
            pytest.param(lambda e: setattr(e, "pistons", []), id="empty-list"),
        ],
    )
    def test_emptying_a_required_list_raises_and_keeps_the_children(self, empty):
        piston = Piston()
        engine = _engine(pistons=[piston])

        with pytest.raises(ValidationError) as exc:
            empty(engine)

        assert exc.value.messages == {"pistons": ["is required"]}
        assert exc.value.location == "Engine"
        assert engine.pistons == [piston]

    def test_a_build_with_an_empty_required_list_raises(self):
        with pytest.raises(ValidationError) as exc:
            _engine(pistons=[])

        assert exc.value.messages == {"pistons": ["is required"]}
        assert exc.value.location == "Engine"

    @pytest.mark.parametrize(
        "add",
        [
            pytest.param(lambda e, valves: e.add_valves(valves), id="add"),
            pytest.param(lambda e, valves: e.valves.extend(valves), id="extend"),
        ],
    )
    @pytest.mark.parametrize(
        "shapes, message",
        [
            pytest.param(["a", "b"], "should have at most 2 items", id="max_length"),
            pytest.param(["bent"], "holds a bent valve", id="validators"),
        ],
    )
    def test_a_refused_add_leaves_no_trace(self, add, shapes, message):
        held = Valve(shape="round")
        engine = _engine(valves=[held])
        added_before = dict(engine._temp_cache["valves"].added)
        extra = [Valve(shape=shape) for shape in shapes]

        with pytest.raises(ValidationError) as exc:
            add(engine, extra)

        assert exc.value.messages == {"valves": [message]}
        assert engine.valves == [held]
        assert dict(engine._temp_cache["valves"].added) == added_before
        assert [valve.engine_id for valve in extra] == [None] * len(extra)

    def test_a_list_below_min_length_raises(self):
        engine = _engine()

        with pytest.raises(ValidationError) as exc:
            engine.valves.clear()

        assert exc.value.messages == {"valves": ["should have at least 1 item"]}
        assert len(engine.valves) == 1

    def test_clearing_a_required_single_child_raises_and_keeps_it(self):
        casing = Casing(metal="iron")
        engine = _engine(casing=casing)

        with pytest.raises(ValidationError) as exc:
            engine.casing = None

        assert exc.value.messages == {"casing": ["is required"]}
        assert engine.casing is casing

    def test_an_atomic_change_on_the_aggregate_defers_the_checks(self):
        engine = _engine()
        garage = Garage(engines=[engine])

        with atomic_change(garage):
            engine.pistons.clear()
            engine.add_pistons(Piston(size=2))

        assert [piston.size for piston in engine.pistons] == [2]


def _extend_in_place(order, item):
    order.items += [item]


ATTACH = [
    pytest.param(lambda order, item: order.add_items(item), id="add"),
    pytest.param(lambda order, item: order.items.append(item), id="append"),
    pytest.param(lambda order, item: order.items.extend([item]), id="extend"),
    pytest.param(_extend_in_place, id="iadd"),
    pytest.param(lambda order, item: setattr(order, "items", [item]), id="list"),
]


class TestAttach:
    @pytest.mark.parametrize("attach", ATTACH)
    def test_a_failing_item_raises_and_is_not_held(self, attach):
        order = Order()
        item = OrderItem(quantity=50)

        with pytest.raises(ValidationError) as exc:
            attach(order, item)

        assert exc.value.messages == TOO_MANY
        assert exc.value.codes == ["ITEM_OVER_MAXIMUM"]
        assert exc.value.location == "Order"
        assert order.items == []
        assert item._root is None

    @pytest.mark.parametrize("attach", ATTACH)
    def test_the_invariant_reads_the_limit_of_its_order(self, attach):
        order = Order(max_quantity=50)
        item = OrderItem(quantity=50)

        attach(order, item)

        assert order.items == [item]
        assert item.order is order

    def test_a_refused_item_joins_an_order_that_allows_it(self):
        item = OrderItem(quantity=50)
        with pytest.raises(ValidationError):
            Order().add_items(item)

        order = Order(max_quantity=50)
        order.add_items(item)

        assert order.items == [item]

    def test_a_has_one_assignment_raises_and_is_not_held(self):
        order = Order()

        with pytest.raises(ValidationError) as exc:
            order.label = Label(text="broken")

        assert exc.value.messages == {"text": ["Label is broken"]}
        assert exc.value.codes == ["LABEL_BROKEN"]
        assert exc.value.location == "Order"
        assert order.label is None

    def test_a_has_one_assignment_runs_the_invariants_once(self):
        order = Order()

        order.label = Label(text="fragile")

        assert checked == ["label"]

    @pytest.mark.parametrize(
        "values, messages",
        [
            pytest.param({"parts": [{"name": "broken"}]}, PART_BROKEN, id="has-many"),
            pytest.param(
                {"tag": {"name": "broken"}}, {"name": ["Tag is broken"]}, id="has-one"
            ),
        ],
    )
    def test_a_failing_grandchild_raises_when_its_parent_joins(self, values, messages):
        values = {
            name: [Part(**v) for v in value] if name == "parts" else value
            for name, value in values.items()
        }
        item = OrderItem(**values)
        order = Order()

        with pytest.raises(ValidationError) as exc:
            order.add_items(item)

        assert exc.value.messages == messages
        assert exc.value.location == "Order"
        assert order.items == []

    def test_a_failing_grandchild_under_a_has_one_raises_when_its_parent_joins(self):
        order = Order()

        with pytest.raises(ValidationError) as exc:
            order.label = Label(text="fragile", stamp=Stamp(ink="dry"))

        assert exc.value.messages == {"ink": ["Ink is dry"]}
        assert exc.value.location == "Order"
        assert order.label is None

    def test_an_invariant_reads_the_items_of_its_order(self):
        order = Order(max_items=1, items=[OrderItem()])

        with pytest.raises(ValidationError) as exc:
            order.add_items(OrderItem())

        assert set(exc.value.messages["_entity"]) == {"The order holds too many items"}
        assert len(order.items) == 1


class TestAfterAttach:
    def test_a_failing_write_raises_and_is_undone(self):
        item = OrderItem(quantity=5)
        Order(items=[item])

        with pytest.raises(ValidationError) as exc:
            item.quantity = 50

        assert exc.value.messages == TOO_MANY
        assert exc.value.location == "Order"
        assert item.quantity == 5

    def test_a_failing_write_on_a_grandchild_raises_and_is_undone(self):
        part = Part(name="fine")
        Order(items=[OrderItem(parts=[part])])

        with pytest.raises(ValidationError) as exc:
            part.name = "broken"

        assert exc.value.messages == PART_BROKEN
        assert exc.value.location == "Order"
        assert part.name == "fine"

    def test_a_failing_grandchild_added_to_a_held_item_raises(self):
        item = OrderItem()
        Order(items=[item])

        with pytest.raises(ValidationError) as exc:
            item.add_parts(Part(name="broken"))

        assert exc.value.messages == PART_BROKEN
        assert exc.value.location == "Order"
        assert item.parts == []

    def test_a_pre_invariant_runs_once_the_entity_is_held(self):
        box = Box(content="gold", sealed="yes")
        vault = Vault()
        vault.add_boxes(box)
        assert vault.boxes == [box]

        with pytest.raises(ValidationError) as exc:
            box.content = "silver"

        assert exc.value.messages == {"_entity": ["The box is sealed"]}
        assert exc.value.location == "Vault"
        assert box.content == "gold"

    def test_an_atomic_change_checks_the_added_item_once_at_the_end(self):
        order = Order()
        item = OrderItem(quantity=50)

        with atomic_change(order):
            order.add_items(item)
            assert checked == []
            order.max_quantity = 50

        assert checked == ["item"]
        assert order.items == [item]

    def test_an_atomic_change_that_ends_invalid_drops_the_item(self):
        order = Order()

        with pytest.raises(ValidationError) as exc, atomic_change(order):
            order.add_items(OrderItem(quantity=50))

        assert exc.value.messages == TOO_MANY
        assert order.items == []


class TestAggregateConstruction:
    def test_a_failing_item_raises(self):
        with pytest.raises(ValidationError) as exc:
            Order(items=[OrderItem(quantity=50)])

        assert exc.value.messages == TOO_MANY
        assert exc.value.codes == ["ITEM_OVER_MAXIMUM"]
        assert exc.value.location == "Order"

    def test_the_invariant_reads_the_limit_of_its_order(self):
        order = Order(max_quantity=50, items=[OrderItem(quantity=50)])

        assert order.items[0].quantity == 50
        assert checked == ["item"]

    def test_a_has_one_dict_raises_under_the_childs_own_field(self):
        with pytest.raises(ValidationError) as exc:
            Order(label={"text": "broken"})

        assert exc.value.messages == {"text": ["Label is broken"]}
        assert exc.value.location == "Order"

    def test_an_aggregate_without_children_runs_its_own_invariants(self):
        with pytest.raises(ValidationError) as exc:
            Order(max_quantity=0)

        assert exc.value.messages == {"max_quantity": ["Must be positive"]}
        assert exc.value.location == "Order"


class TestFromDict:
    @pytest.mark.parametrize(
        "data, messages",
        [
            pytest.param({"items": [{"quantity": 50}]}, TOO_MANY, id="has-many"),
            pytest.param(
                {"label": {"text": "ok", "stamp": {"ink": "dry"}}},
                {"ink": ["Ink is dry"]},
                id="nested-has-one",
            ),
        ],
    )
    def test_a_failing_child_raises_at_the_aggregate(self, data, messages):
        with pytest.raises(ValidationError) as exc:
            Order.from_dict(data)

        assert exc.value.messages == messages
        assert exc.value.location == "Order"

    def test_a_failed_field_check_leaves_the_invariants_for_later(self):
        with pytest.raises(ValidationError) as exc:
            Order.from_dict({"items": [{"quantity": 50}, {"note": "too long"}]})

        assert list(exc.value.messages) == ["note"]
        assert checked == []


class TestLoad:
    @pytest.fixture
    def loaded(self, test_domain):
        order = Order(items=[OrderItem(quantity=5), OrderItem(quantity=6)])
        repo = test_domain.repository_for(Order)
        repo.add(order)
        return repo.get(order.id)

    def test_an_invariant_that_reads_the_parents_items_passes(self, loaded):
        assert sorted(item.quantity for item in loaded.items) == [5, 6]
        assert all(item.order is loaded for item in loaded.items)

    def test_a_change_of_the_loaded_limit_checks_the_loaded_items(self, loaded):
        with pytest.raises(ValidationError) as exc:
            loaded.max_quantity = 3

        assert set(exc.value.messages["quantity"]) == set(TOO_MANY["quantity"])
        assert exc.value.location == "Order"
        assert loaded.max_quantity == 10


class TestEventSourced:
    def test_a_handler_that_adds_a_failing_child_raises_and_keeps_the_others(self):
        cart = Cart._create_new(cart_id=str(uuid4()))
        cart.raise_(CartOpened(cart_id=cart.cart_id))
        cart.raise_(LineAdded(cart_id=cart.cart_id, name="first"))

        with pytest.raises(ValidationError) as exc:
            cart.raise_(LineAdded(cart_id=cart.cart_id, name="broken"))

        assert exc.value.messages == {"name": ["Line is broken"]}
        assert exc.value.location == "Cart"
        assert [line.name for line in cart.lines] == ["first"]
        assert len(cart._events) == 2
