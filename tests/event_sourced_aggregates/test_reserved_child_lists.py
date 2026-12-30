import copy
import math
import pickle
from uuid import uuid4

import pytest

from protean import Aggregate, Entity, Event
from protean.core.aggregate import apply
from protean.domain import Domain
from protean.fields import HasMany, Identifier, String, field
from protean.ir.builder import IRBuilder
from protean.ir.diff import classify_changes, diff_ir


class CartOpened(Event, part_of="Cart"):
    cart_id: Identifier(required=True)


class ItemAdded(Event, part_of="Cart"):
    """A retired event whose handler still appends to the removed ``items`` association."""

    cart_id: Identifier(required=True)
    name: String(required=True)


class ItemRemoved(Event, part_of="Cart"):
    cart_id: Identifier(required=True)
    name: String(required=True)


class ItemsRead(Event, part_of="Cart"):
    cart_id: Identifier(required=True)
    name: String(required=True)


class GhostAdded(Event, part_of="Cart"):
    cart_id: Identifier(required=True)
    name: String(required=True)


class AddOnAdded(Event, part_of="Cart"):
    cart_id: Identifier(required=True)
    name: String(required=True)


class NestedItemAdded(Event, part_of="Cart"):
    cart_id: Identifier(required=True)
    name: String(required=True)


class ListCallsMade(Event, part_of="Cart"):
    """A retired event whose handler still changes the removed ``items`` list."""

    cart_id: Identifier(required=True)
    name: String(required=True)


class LiveItemAdded(Event, part_of="LiveCart"):
    cart_id: Identifier(required=True)
    name: String(required=True)


class CartItem(Entity, part_of="LiveCart"):
    name: String(max_length=50)


# Return values of the list calls made inside the handlers below, so a test
# can check what the call returned during replay.
call_results: list = []


class Cart(Aggregate, event_sourced=True, reserved=["items", "add_on"]):
    cart_id: Identifier(identifier=True)

    @apply
    def opened(self, event: CartOpened):
        self.cart_id = event.cart_id

    @apply
    def item_added(self, event: ItemAdded):
        call_results.append(self.items.append(CartItem(name=event.name)))

    @apply
    def item_removed(self, event: ItemRemoved):
        call_results.append(self.items.remove(CartItem(name=event.name)))

    @apply
    def items_read(self, event: ItemsRead):
        # Reads the removed collection: must still raise during replay.
        for item in self.items:
            item.name = event.name

    @apply
    def ghost_added(self, event: GhostAdded):
        # ``ghosts`` is neither a field nor reserved: a typo in a retained
        # handler. Replay must still raise on it.
        self.ghosts.append(CartItem(name=event.name))

    @apply
    def add_on_added(self, event: AddOnAdded):
        # The reserved name ``add_on`` itself starts with ``add_``.
        call_results.append(self.add_on.append(CartItem(name=event.name)))

    @apply
    def nested_item_added(self, event: NestedItemAdded):
        # Applies another event from inside this handler, then changes a
        # reserved list. Replay mode must still hold for that call.
        self._apply(ItemRemoved(cart_id=event.cart_id, name=event.name))
        call_results.append(self.items.append(CartItem(name=event.name)))

    @apply
    def list_calls_made(self, event: ListCallsMade):
        item = CartItem(name=event.name)
        call_results.append(self.items.append(item))
        call_results.append(self.items.extend([item]))
        self.items += [item]
        call_results.append(self.items.remove(item))
        call_results.append(self.items.pop())
        call_results.append(self.items.pop(0))
        del self.items[0]
        del self.items[0:2]
        call_results.append(self.items.clear())


class LiveCart(Aggregate, event_sourced=True):
    """A cart that still has its ``items`` association."""

    cart_id: Identifier(identifier=True)
    items = HasMany(CartItem)

    @apply
    def item_added(self, event: LiveItemAdded):
        self.cart_id = event.cart_id
        self.items.append(CartItem(name=event.name))


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Cart)
    for event_cls in (
        CartOpened,
        ItemAdded,
        ItemRemoved,
        ItemsRead,
        GhostAdded,
        AddOnAdded,
        NestedItemAdded,
        ListCallsMade,
    ):
        test_domain.register(event_cls)
    test_domain.register(LiveCart)
    test_domain.register(LiveItemAdded)
    test_domain.register(CartItem)
    test_domain.init(traverse=False)
    call_results.clear()


def _opened():
    return CartOpened(cart_id=str(uuid4()))


def test_replay_drops_append_and_remove_on_a_reserved_name():
    opened = _opened()
    added = ItemAdded(cart_id=opened.cart_id, name="pen")
    removed = ItemRemoved(cart_id=opened.cart_id, name="pen")

    cart = Cart.from_events([opened, added, removed])

    assert cart.cart_id == opened.cart_id
    assert cart._version == 2
    assert call_results == [None, None]
    # No child entity was rebuilt for the removed association.
    assert "items" not in cart.to_dict()
    assert cart._replaying is False


def test_replay_drops_list_calls_on_a_reserved_name_that_starts_with_add():
    opened = _opened()
    cart = Cart.from_events(
        [opened, AddOnAdded(cart_id=opened.cart_id, name="gift wrap")]
    )

    assert call_results == [None]
    assert cart._version == 1

    cart._replaying = True
    try:
        with pytest.raises(AttributeError, match="add_on"):
            len(cart.add_on)
    finally:
        cart._replaying = False


def test_apply_on_a_live_aggregate_also_drops_list_calls():
    # Snapshot catch-up calls ``_apply`` on a built aggregate with invariant
    # checks on. ``__getattr__`` drops the list call when the replay flag is
    # set and the name is in ``meta_.reserved``. ``_disable_invariant_checks``
    # plays no part.
    opened = _opened()
    cart = Cart.from_events([opened])
    assert cart._disable_invariant_checks is False

    cart._apply(ItemAdded(cart_id=opened.cart_id, name="caught up"))

    assert call_results == [None]
    assert cart._version == 1
    assert cart._replaying is False


def test_live_path_still_raises_on_a_reserved_name():
    opened = _opened()
    cart = Cart.from_events([opened])

    with pytest.raises(AttributeError, match="has no attribute 'items'"):
        cart.raise_(ItemAdded(cart_id=opened.cart_id, name="live"))

    with pytest.raises(AttributeError, match="has no attribute 'items'"):
        cart.items.append(CartItem(name="direct"))

    with pytest.raises(AttributeError, match="has no attribute 'items'"):
        cart.items.remove(CartItem(name="direct"))


def test_replay_still_raises_on_a_name_neither_field_nor_reserved():
    opened = _opened()

    with pytest.raises(AttributeError, match="has no attribute 'ghosts'"):
        Cart.from_events([opened, GhostAdded(cart_id=opened.cart_id, name="boo")])


@pytest.mark.parametrize(
    "name",
    ["itemsx", "items_old", "item", "xitems", "add_items", "remove_items", "add"],
)
def test_replay_still_raises_on_a_near_miss_of_a_reserved_name(name):
    """Only an exact reserved name is dropped.

    A typo in a retained handler still fails replay.
    """
    cart = Cart.from_events([_opened()])

    cart._replaying = True
    try:
        with pytest.raises(AttributeError, match=f"has no attribute '{name}'"):
            getattr(cart, name)
    finally:
        cart._replaying = False


def _enter(items):
    with items:
        pass


def test_replay_drops_list_calls_on_a_reserved_name():
    opened = _opened()
    calls = ListCallsMade(cart_id=opened.cart_id, name="pen")

    cart = Cart.from_events([opened, calls])

    assert call_results == [None] * 6
    assert cart._version == 1
    assert "items" not in cart.to_dict()
    assert "items" not in cart.__dict__


@pytest.mark.parametrize(
    "use",
    [
        iter,
        len,
        bool,
        str,
        list,
        lambda items: "pen" in items,
        lambda items: items[0],
        lambda items: items == [],
        lambda items: items + items,
        lambda items: items ^ 1,
        lambda items: items**2,
        abs,
        lambda items: items.insert(0, CartItem(name="pen")),
        lambda items: items.index("pen"),
        copy.copy,
        copy.deepcopy,
        pickle.dumps,
        format,
        round,
        bytes,
        complex,
        math.floor,
        next,
        _enter,
    ],
    ids=[
        "iter",
        "len",
        "bool",
        "str",
        "list",
        "in",
        "index",
        "eq",
        "add",
        "xor",
        "pow",
        "abs",
        "insert",
        "find",
        "copy",
        "deepcopy",
        "pickle",
        "format",
        "round",
        "bytes",
        "complex",
        "floor",
        "next",
        "with",
    ],
)
def test_replay_raises_on_any_other_use_of_a_reserved_name(use):
    cart = Cart.from_events([_opened()])

    cart._replaying = True
    try:
        with pytest.raises(AttributeError, match="`Cart.items` is a reserved name"):
            use(cart.items)
    finally:
        cart._replaying = False


def test_a_reserved_name_still_raises_outside_replay():
    opened = _opened()
    cart = Cart.from_events([opened])

    with pytest.raises(AttributeError, match="has no attribute 'items'"):
        cart.items
    with pytest.raises(AttributeError, match="has no attribute 'items'"):
        cart.raise_(ListCallsMade(cart_id=opened.cart_id, name="live"))


def test_a_nested_apply_does_not_end_replay_mode_for_the_outer_handler():
    opened = _opened()
    cart = Cart.from_events(
        [opened, NestedItemAdded(cart_id=opened.cart_id, name="pen")]
    )

    # The inner ``remove`` and the outer ``append`` were both dropped.
    assert call_results == [None, None]
    assert cart._replaying is False


def test_replay_raises_when_a_handler_iterates_a_reserved_name():
    opened = _opened()

    with pytest.raises(AttributeError, match="`Cart.items` is a reserved name"):
        Cart.from_events([opened, ItemsRead(cart_id=opened.cart_id, name="pen")])


class ParcelSent(Event, part_of="Parcel"):
    parcel_id: str


class Parcel(Aggregate, event_sourced=True, reserved=["status"]):
    parcel_id: str = field(identifier=True, max_length=36)

    @apply
    def sent(self, event: ParcelSent):
        self.parcel_id = event.parcel_id
        call_results.append(self.status == "SENT")


def test_replay_raises_when_a_handler_compares_a_reserved_scalar_field(test_domain):
    test_domain.register(Parcel)
    test_domain.register(ParcelSent)
    test_domain.init(traverse=False)

    with pytest.raises(AttributeError, match="`Parcel.status` is a reserved name"):
        Parcel.from_events([ParcelSent(parcel_id="1")])

    assert call_results == []


def test_replaying_flag_is_reset_when_a_handler_raises():
    opened = _opened()
    cart = Cart.from_events([opened])

    with pytest.raises(AttributeError):
        cart._apply(GhostAdded(cart_id=opened.cart_id, name="boo"))

    assert cart._replaying is False
    # Back on the live path, the reserved name raises again.
    with pytest.raises(AttributeError, match="has no attribute 'items'"):
        cart.items.append(CartItem(name="after"))


def test_a_live_child_list_changes_during_replay():
    # Normal attribute lookup finds a declared child list before the
    # reserved-name handling runs.
    cart = LiveCart.from_events([LiveItemAdded(cart_id=str(uuid4()), name="pen")])

    assert [item.name for item in cart.items] == ["pen"]


def test_unknown_attribute_on_a_half_built_aggregate_raises_attribute_error():
    """Before Pydantic's private storage exists, an unknown attribute raises ``AttributeError`` and does not recurse."""
    cart = Cart.__new__(Cart)

    with pytest.raises(AttributeError):
        cart.items


def test_deepcopy_of_an_aggregate_with_reserved_names_works():
    opened = _opened()
    cart = Cart.from_events([opened, ItemAdded(cart_id=opened.cart_id, name="pen")])

    copied = copy.deepcopy(cart)

    assert copied.cart_id == cart.cart_id
    with pytest.raises(AttributeError, match="has no attribute 'items'"):
        copied.items.append(CartItem(name="pen"))


def _basket_domain(with_items: bool):
    """Build the basket domain before or after the change that removes ``items``."""
    domain = Domain(name="Shop", root_path=".")
    options = {"event_sourced": True}
    if not with_items:
        options["reserved"] = ["items"]

    class BasketOpened(Event, part_of="Basket", domain=domain):
        basket_id = Identifier(required=True)

    class BasketItemAdded(Event, part_of="Basket", domain=domain):
        basket_id = Identifier(required=True)
        name = String(required=True)

    class BasketItem(Entity, part_of="Basket", domain=domain):
        name = String()

    class Basket(Aggregate, domain=domain, **options):
        basket_id = Identifier(identifier=True)
        if with_items:
            items = HasMany(BasketItem)

        @apply
        def opened(self, event: BasketOpened):
            self.basket_id = event.basket_id

        @apply
        def item_added(self, event: BasketItemAdded):
            self.items.append(BasketItem(name=event.name))

    domain.init(traverse=False)
    return domain, Basket, BasketOpened, BasketItemAdded


def test_removing_a_reserved_has_many_is_safe_and_old_streams_still_load():
    before, basket_before, opened_cls, added_cls = _basket_domain(with_items=True)
    after, basket_after, _, _ = _basket_domain(with_items=False)

    left_ir = IRBuilder(before).build()
    right_ir = IRBuilder(after).build()
    report = classify_changes(diff_ir(left_ir, right_ir), left_ir, right_ir)

    assert report.is_breaking is False
    assert [
        (change.change_type, change.field_name, change.mitigated_by)
        for change in report.safe_changes
    ] == [("field_removed", "items", "reserved")]

    # A stream written by the old model, with an item added.
    basket_id = str(uuid4())
    with before.domain_context():
        basket = basket_before(basket_id=basket_id)
        basket.raise_(opened_cls(basket_id=basket_id))
        basket.raise_(added_cls(basket_id=basket_id, name="pen"))
        assert [item.name for item in basket.items] == ["pen"]
        before.repository_for(basket_before).add(basket)
        messages = before.event_store._adapter.get_all_messages()

    assert [message["type"] for message in messages] == [
        "Shop.BasketOpened.v1",
        "Shop.BasketItemAdded.v1",
    ]

    # The new model loads that stream through its event store.
    with after.domain_context():
        for message in messages:
            after.event_store._adapter.write_message(
                message["stream_name"],
                message["type"],
                message["data"],
                message["metadata"],
            )
        loaded = after.repository_for(basket_after).get(basket_id)

    assert loaded.basket_id == basket_id
    assert loaded._version == 1
    # The item added through the removed association is not rebuilt.
    assert "items" not in loaded.to_dict()
