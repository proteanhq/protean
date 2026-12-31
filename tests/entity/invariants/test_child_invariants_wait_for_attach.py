"""An entity runs its invariants once an aggregate holds it, and its field checks from the start."""

import copy
from enum import Enum
from uuid import uuid4

import pytest

from protean import (
    Aggregate,
    Entity,
    Event,
    ValueObject,
    apply,
    atomic_change,
    invariant,
)
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import auto, field

TOO_MANY = {"quantity": ["Over the order's maximum"]}
PART_BROKEN = {"name": ["Part is broken"]}

checked: list[str] = []
# The most entries a ``Line`` accepts, which a test lowers to tighten the validator.
entry_limit: list[int] = [5]


class Stage(Enum):
    OPEN = "OPEN"
    PACKED = "PACKED"
    SENT = "SENT"


class Order(Aggregate):
    max_quantity: int = 10
    max_items: int = 10
    first_quantity: int | None = None
    items: list["OrderItem"] = field(default_factory=list)
    label: "Label | None" = None

    def model_post_init(self, context):
        super().model_post_init(context)
        if self.first_quantity is not None:
            self.items[0].quantity = self.first_quantity

    @invariant.post
    def maximum_must_be_positive(self):
        if self.max_quantity <= 0:
            raise ValidationError({"max_quantity": ["Must be positive"]})


class OrderItem(Entity, part_of=Order):
    quantity: int = 1
    note: str | None = field(max_length=5, default=None)
    stage: Stage = field(
        transitions={Stage.OPEN: [Stage.PACKED], Stage.PACKED: [Stage.SENT]},
        default=Stage.OPEN,
    )
    parts: list["Part"] = field(default_factory=list)
    tag: "Tag | None" = None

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
    name: str | None = field(max_length=20, default=None)

    @invariant.post(code="PART_BROKEN")
    def part_must_not_be_broken(self):
        if self.name == "broken":
            raise ValidationError({"name": ["Part is broken"]})


class Tag(Entity, part_of=OrderItem):
    name: str | None = field(max_length=20, default=None)

    @invariant.post
    def tag_must_not_be_broken(self):
        if self.name == "broken":
            raise ValidationError({"name": ["Tag is broken"]})


class Label(Entity, part_of=Order):
    text: str | None = field(max_length=20, default=None)
    stamp: "Stamp | None" = None

    @invariant.post(code="LABEL_BROKEN")
    def label_must_not_be_broken(self):
        checked.append("label")
        if self.text == "broken":
            raise ValidationError({"text": ["Label is broken"]})


class Stamp(Entity, part_of=Label):
    ink: str | None = field(max_length=20, default=None)

    @invariant.post
    def ink_must_not_be_dry(self):
        if self.ink == "dry":
            raise ValidationError({"ink": ["Ink is dry"]})


class Vault(Aggregate):
    boxes: list["Box"] = field(default_factory=list)


class Box(Entity, part_of=Vault):
    content: str | None = field(max_length=20, default=None)
    sealed: str | None = field(max_length=20, default=None)
    coins: list["Coin"] = field(default_factory=list)
    lock: "Lock | None" = None

    @invariant.pre
    def sealed_box_takes_no_change(self):
        if self.sealed == "yes":
            raise ValidationError({"_entity": ["The box is sealed"]})


class Coin(Entity, part_of=Box):
    metal: str | None = field(max_length=20, default=None)


class Lock(Entity, part_of=Box):
    metal: str | None = field(max_length=20, default=None)


class Shelf(Aggregate):
    books: list["Book"] = field(default_factory=list)


class Book(Entity, part_of=Shelf):
    pages: int = 1
    trim_to: int | None = None

    @invariant.post
    def pages_must_be_positive(self):
        if self.pages <= 0:
            raise ValidationError({"pages": ["Must be positive"]})

    @invariant.post
    def trim(self):
        if self.trim_to is not None and self.pages != self.trim_to:
            self.pages = self.trim_to


class Counter(Aggregate):
    value: int = 1
    start_at: int | None = None

    def model_post_init(self, context):
        super().model_post_init(context)
        if self.start_at is not None:
            self.value = self.start_at

    @invariant.post
    def value_must_be_positive(self):
        if self.value <= 0:
            raise ValidationError({"value": ["Must be positive"]})


class Size(ValueObject):
    width: int = 1


class Crate(Aggregate):
    fill_to: int | None = None
    size: Size
    jars: list["Jar"] = field(default_factory=list)

    def model_post_init(self, context):
        super().model_post_init(context)
        if self.fill_to is not None:
            self.jars[0].volume = self.fill_to


class Jar(Entity, part_of=Crate):
    volume: int = 1
    lids: list["Lid"] = field(default_factory=list)

    @invariant.post
    def volume_must_be_positive(self):
        if self.volume <= 0:
            raise ValidationError({"volume": ["Must be positive"]})


class Lid(Entity, part_of=Jar):
    width: int = 1

    @invariant.post
    def width_must_be_positive(self):
        if self.width <= 0:
            raise ValidationError({"width": ["Must be positive"]})


def _refuse_bent(valves):
    if any(valve.shape == "bent" for valve in valves):
        raise ValueError("holds a bent valve")


class Garage(Aggregate):
    engines: list["Engine"] = field(default_factory=list)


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
    size: int = 1


class Valve(Entity, part_of=Engine):
    shape: str | None = field(max_length=20, default=None)


class Casing(Entity, part_of=Engine):
    metal: str | None = field(max_length=20, default=None)


class CartOpened(Event, part_of="Cart"):
    cart_id: str


class LineAdded(Event, part_of="Cart"):
    cart_id: str
    name: str
    entries: int = 0


class Cart(Aggregate, event_sourced=True):
    cart_id: str = auto(identifier=True)
    lines: list["Line"] = field(via="cart_cart_id", default_factory=list)

    @apply
    def opened(self, event: CartOpened):
        self.cart_id = event.cart_id

    @apply
    def line_added(self, event: LineAdded):
        line = Line(name=event.name)
        for _ in range(event.entries):
            line.entries.append(Entry())
        self.lines.append(line)


def _refuse_over_limit(entries):
    if len(entries) > entry_limit[0]:
        raise ValueError("holds too many entries")


class Line(Entity, part_of=Cart):
    name: str | None = field(max_length=50, default=None)
    entries: list["Entry"] = field(
        default_factory=list, validators=[_refuse_over_limit]
    )

    @invariant.post
    def name_must_not_be_broken(self):
        if self.name == "broken":
            raise ValidationError({"name": ["Line is broken"]})


class Entry(Entity, part_of=Line):
    amount: int = 1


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
        Coin,
        Lock,
        Shelf,
        Book,
        Counter,
        Size,
        Crate,
        Jar,
        Lid,
        Garage,
        Engine,
        Piston,
        Valve,
        Casing,
        Cart,
        Line,
        Entry,
        CartOpened,
        LineAdded,
    ):
        test_domain.register(element)
    test_domain.init(traverse=False)
    checked.clear()
    entry_limit[0] = 5


def _coin():
    return Coin(metal="tin")


def _add_coin_in_place(box):
    box.coins += [_coin()]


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

    @pytest.mark.parametrize(
        "change, metals",
        [
            pytest.param(lambda b: b.coins.append(_coin()), ["gold", "tin"], id="add"),
            pytest.param(
                lambda b: b.coins.append(_coin()), ["gold", "tin"], id="append"
            ),
            pytest.param(_add_coin_in_place, ["gold", "tin"], id="iadd"),
            pytest.param(lambda b: setattr(b, "coins", [_coin()]), ["tin"], id="list"),
            pytest.param(lambda b: b.coins.remove(b.coins[0]), [], id="remove"),
            pytest.param(lambda b: b.coins.clear(), [], id="clear"),
        ],
    )
    def test_a_child_list_change_passes_a_failing_pre_invariant(self, change, metals):
        box = Box(sealed="yes", coins=[Coin(metal="gold")])

        change(box)

        assert [coin.metal for coin in box.coins] == metals

    def test_a_has_one_assignment_passes_a_failing_pre_invariant(self):
        box = Box(sealed="yes")
        lock = Lock(metal="iron")

        box.lock = lock

        assert box.lock is lock

    def test_its_own_repository_stores_a_value_the_aggregate_refuses(self, test_domain):
        order = Order(items=[OrderItem(quantity=5)])
        orders = test_domain.repository_for(Order)
        orders.add(order)
        items = test_domain.repository_for(OrderItem)
        item = items.get(order.items[0].id)

        item.quantity = 50
        items.add(item)

        with pytest.raises(ValidationError) as exc:
            orders.get(order.id)
        assert exc.value.messages == TOO_MANY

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
        assert item.stage == Stage.OPEN

    @pytest.mark.parametrize(
        "attach",
        [
            pytest.param(lambda item, part: item.parts.append(part), id="add"),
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
            order.items.append(item)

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
            pytest.param(lambda e: e.pistons.remove(e.pistons[0]), id="remove-method"),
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
            pytest.param(lambda e, valves: e.valves.__iadd__(valves), id="iadd"),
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
            engine.pistons.append(Piston(size=2))

        assert [piston.size for piston in engine.pistons] == [2]


def _extend_in_place(order, item):
    order.items += [item]


ATTACH = [
    pytest.param(lambda order, item: order.items.append(item), id="add"),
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
            Order().items.append(item)

        order = Order(max_quantity=50)
        order.items.append(item)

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
            pytest.param(
                lambda: {"parts": [Part(name="broken")]}, PART_BROKEN, id="has-many"
            ),
            pytest.param(
                lambda: {"tag": Tag(name="broken")},
                {"name": ["Tag is broken"]},
                id="has-one",
            ),
        ],
    )
    def test_a_failing_grandchild_raises_when_its_parent_joins(self, values, messages):
        item = OrderItem(**values())
        order = Order()

        with pytest.raises(ValidationError) as exc:
            order.items.append(item)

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
            order.items.append(OrderItem())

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

    def test_a_failing_write_on_a_grandchild_under_a_has_one_raises(self):
        stamp = Stamp(ink="wet")
        Order(label=Label(text="fragile", stamp=stamp))

        with pytest.raises(ValidationError) as exc:
            stamp.ink = "dry"

        assert exc.value.messages == {"ink": ["Ink is dry"]}
        assert exc.value.location == "Order"
        assert stamp.ink == "wet"

    def test_a_removed_item_runs_the_checks_of_the_order_it_left(self):
        item = OrderItem(quantity=5)
        order = Order(items=[item, OrderItem(), OrderItem()])
        order.items.remove(item)
        checked.clear()

        item.quantity = 50

        # The two items the order still holds ran their check, and the removed one did not.
        assert checked == ["item", "item"]
        assert item.quantity == 50

    def test_a_removed_item_cannot_join_a_second_order_through_its_constructor(self):
        item = OrderItem(quantity=5)
        first = Order(items=[item])
        first.items.remove(item)

        with pytest.raises(IncorrectUsageError, match="removed child still belongs"):
            Order(items=[item])

        assert item._root is first
        assert item.order is first

    def test_a_failing_grandchild_added_to_a_held_item_raises(self):
        item = OrderItem()
        Order(items=[item])

        with pytest.raises(ValidationError) as exc:
            item.parts.append(Part(name="broken"))

        assert exc.value.messages == PART_BROKEN
        assert exc.value.location == "Order"
        assert item.parts == []

    def test_a_pre_invariant_runs_once_the_entity_is_held(self):
        box = Box(content="gold", sealed="yes")
        vault = Vault()
        vault.boxes.append(box)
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
            order.items.append(item)
            assert checked == []
            order.max_quantity = 50

        assert checked == ["item"]
        assert order.items == [item]

    def test_an_item_built_changed_and_added_in_one_block_is_checked_once(self):
        order = Order()

        with atomic_change(order):
            item = OrderItem(quantity=50)
            item.quantity = 9
            order.items.append(item)
            item.quantity = 8
            assert checked == []

        assert checked == ["item"]
        assert [item.quantity for item in order.items] == [8]

    def test_an_atomic_change_that_ends_invalid_drops_the_item(self):
        order = Order()

        with pytest.raises(ValidationError) as exc, atomic_change(order):
            order.items.append(OrderItem(quantity=50))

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

    def test_from_dict_keys_a_has_one_error_by_the_childs_own_field(self):
        with pytest.raises(ValidationError) as exc:
            Order.from_dict({"label": {"text": "broken"}})

        assert exc.value.messages == {"text": ["Label is broken"]}
        assert exc.value.location == "Order"

    def test_an_aggregate_without_children_runs_its_own_invariants(self):
        with pytest.raises(ValidationError) as exc:
            Order(max_quantity=0)

        assert exc.value.messages == {"max_quantity": ["Must be positive"]}
        assert exc.value.location == "Order"

    def test_a_refused_value_a_child_invariant_writes_raises(self):
        with pytest.raises(ValidationError) as exc:
            Shelf(books=[Book(pages=3, trim_to=0)])

        assert exc.value.messages == {"pages": ["Must be positive"]}

    def test_a_refused_value_model_post_init_writes_to_a_child_raises(self):
        with pytest.raises(ValidationError) as exc:
            Order(first_quantity=50, items=[OrderItem()])

        assert exc.value.messages == TOO_MANY

    def test_a_refused_value_model_post_init_writes_to_the_aggregate_raises(self):
        with pytest.raises(ValidationError) as exc:
            Counter(start_at=0)

        assert exc.value.messages == {"value": ["Must be positive"]}


# The first build fails after the invariants of the aggregate have passed. The second
# fails before the constructor links a child.
REFUSED_CRATES = [
    pytest.param(
        {"size": Size(width=1), "fill_to": 0},
        {"volume": ["Must be positive"]},
        id="model_post_init",
    ),
    pytest.param({}, {"size": ["is required"]}, id="missing value object"),
]


class TestAfterARefusedOrUnattachedConstructor:
    def test_an_item_that_never_joined_an_order_stays_unattached(self):
        item = OrderItem(quantity=5)
        with pytest.raises(ValidationError):
            Order(max_quantity=1, items=[item])
        checked.clear()

        item.quantity = 60
        assert checked == []

        order = Order(max_quantity=60, items=[item])
        assert order.items == [item]
        assert item.order is order

    @pytest.mark.parametrize("values, messages", REFUSED_CRATES)
    def test_a_late_failure_leaves_new_children_unattached(self, values, messages):
        lid = Lid()
        jar = Jar(lids=[lid])
        with pytest.raises(ValidationError) as exc:
            Crate(jars=[jar], **values)
        assert exc.value.messages == messages

        jar.volume = 0
        lid.width = 0
        assert (jar.volume, lid.width) == (0, 0)

        jar.volume = lid.width = 2
        crate = Crate(size=Size(), jars=[jar])
        assert jar.crate is crate
        with pytest.raises(ValidationError):
            lid.width = 0

    @pytest.mark.parametrize(
        "values, error",
        [
            pytest.param({"size": Size(width=1)}, IncorrectUsageError, id="held child"),
            pytest.param({}, ValidationError, id="missing value object"),
        ],
    )
    def test_a_refused_constructor_keeps_a_held_child_running_its_invariants(
        self, values, error
    ):
        jar = Jar()
        Crate(size=Size(), jars=[jar])
        with pytest.raises(error):
            Crate(jars=[jar], **values)

        with pytest.raises(ValidationError) as exc:
            jar.volume = 0

        assert exc.value.messages == {"volume": ["Must be positive"]}
        assert jar.volume == 1

    @pytest.mark.parametrize("values, messages", REFUSED_CRATES)
    def test_a_late_failure_keeps_a_copy_of_a_held_child_running_its_invariants(
        self, values, messages
    ):
        jar = Jar()
        Crate(size=Size(), jars=[jar])
        copy_ = copy.copy(jar)
        with pytest.raises(ValidationError) as exc:
            Crate(jars=[copy_], **values)
        assert exc.value.messages == messages

        with pytest.raises(ValidationError) as exc:
            copy_.volume = 0

        assert exc.value.messages == {"volume": ["Must be positive"]}
        assert copy_.volume == 1

    def test_a_held_book_still_runs_its_invariants(self):
        book = Book(pages=3)
        Shelf(books=[book])
        with pytest.raises(IncorrectUsageError, match="This `Book` belongs to"):
            Shelf(books=[Book(pages=1), book])

        with pytest.raises(ValidationError) as exc:
            book.pages = 0

        assert exc.value.messages == {"pages": ["Must be positive"]}
        assert exc.value.location == "Shelf"
        assert book.pages == 3

    @pytest.mark.parametrize(
        "attach",
        [
            pytest.param(lambda item: Order(items=[item]), id="constructor"),
            pytest.param(lambda item: Order().items.append(item), id="add"),
        ],
    )
    def test_a_held_part_that_a_new_item_cannot_take_runs_its_invariants(self, attach):
        part = Part(name="fine")
        attach(OrderItem(parts=[part]))
        with pytest.raises(IncorrectUsageError, match="This `Part` belongs to"):
            OrderItem(parts=[part])

        with pytest.raises(ValidationError) as exc:
            part.name = "broken"

        assert exc.value.messages == PART_BROKEN
        assert exc.value.location == "Order"
        assert part.name == "fine"

    def test_a_held_box_with_a_failing_pre_invariant_cannot_join_a_second_vault(self):
        box = Box(sealed="yes")
        first = Vault(boxes=[box])

        with pytest.raises(IncorrectUsageError, match="This `Box` belongs to"):
            Vault(boxes=[box])

        assert first.boxes == [box]
        assert box.vault is first

    def test_a_refused_add_leaves_the_item_unattached(self):
        item = OrderItem(quantity=50)
        with pytest.raises(ValidationError):
            Order().items.append(item)
        checked.clear()

        item.quantity = 60

        assert item.quantity == 60
        assert checked == []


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

    def test_a_replay_runs_the_child_field_checks_of_a_new_line(self, test_domain):
        cart = Cart._create_new(cart_id=str(uuid4()))
        cart.raise_(CartOpened(cart_id=cart.cart_id))
        cart.raise_(LineAdded(cart_id=cart.cart_id, name="first", entries=2))
        carts = test_domain.repository_for(Cart)
        carts.add(cart)
        assert len(carts.get(cart.cart_id).lines[0].entries) == 2

        entry_limit[0] = 1

        with pytest.raises(ValidationError) as exc:
            carts.get(cart.cart_id)
        assert exc.value.messages == {"entries": ["holds too many entries"]}
        assert exc.value.location == "Line"
