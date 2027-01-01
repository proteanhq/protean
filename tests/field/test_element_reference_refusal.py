"""A field refuses an entity or an aggregate its element cannot hold.

An aggregate and an entity hold a child entity and no aggregate. A command,
an event, a value object, a projection, a query and a process manager hold
neither. A class named directly raises when Python creates the element. A
quoted name in a field's own type raises once it resolves, when Python creates
the element or at ``Domain.init()``. A quoted annotation beside a field function
is checked when Python creates the element, if the whole annotation resolves
there. The value of a ``type`` statement in that annotation is checked in the
same way. On a process manager, ``Domain.init()`` also refuses a class that is not
registered.
"""

import sys
from collections.abc import Callable
from types import ModuleType
from typing import Annotated, ClassVar, Literal, NewType, Optional

import pytest

from protean import (
    Aggregate,
    Command,
    Entity,
    Event,
    ProcessManager,
    Projection,
    Query,
    ValueObject,
)
from protean.exceptions import ConfigurationError, IncorrectUsageError
from protean.fields import FieldSpec, auto, field
from protean.fields.association import Association, _HasMany, _HasOne, _Reference
from protean.utils.reflection import declared_fields

OLD_TEXT = "can only contain basic field types"


class Order(Aggregate):
    number: str | None = None


class Customer(Aggregate):
    name: str | None = None


class Item(Entity, part_of=Order):
    sku: str | None = None


class Address(ValueObject):
    street: str | None = None


type Line = Item
type Tree = dict[str, Tree | Item]
type Pair[T] = tuple[T, T]
type Broken = Item.missing
type Wrap[T] = list[Item]
ItemId = NewType("ItemId", Item)

type QuotedItems = list["Item"]
type Nested = list[QuotedItems]
type QuotedItem = "Item"
type QuotedAddress = "Address"
QuotedItemId = NewType("QuotedItemId", "Item")
QuotedItemsId = NewType("QuotedItemsId", QuotedItems)
type QuotedWrap[T] = list["Item"]
type InCall = Callable[[QuotedItems], None]
type QuotedInCall = Callable[["Item"], None]
type QuotedOrders = list["Order"]
type QuotedTree = dict[str, "QuotedTree | Item"]
type MaybeAddress = Optional["Address"]  # noqa: UP045 - `"Address" | None` raises
type Box[T] = list[T]
type QuotedParameter[Item] = list["Item"]
type Unknowns = list["Unknown"]  # noqa: F821 - the name under test
type ItemOrUnknown = dict["Item", "Unknown"]  # noqa: F821 - the name under test
type Loop = list["Loop"]
type Ping = list["Pong"]
type Pong = list[Ping]
type Growing[T] = list[Growing[list[T]]]


def _value_object_advice(owner: str, name: str) -> str:
    return f"Declare a value object with the fields `{owner}.{name}` needs"


DATA_BASES = {
    "command": (Command, "A command"),
    "event": (Event, "An event"),
    "value object": (ValueObject, "A value object"),
    "projection": (Projection, "A projection"),
    "query": (Query, "A query"),
}


def _declare(kind: str, name: str, annotations: dict, namespace: dict) -> type:
    """Create an element class of ``kind`` with ``annotations`` and ``namespace``."""
    base, _ = DATA_BASES[kind]
    annotations = dict(annotations)
    body = {"__annotations__": annotations, "__module__": __name__, **namespace}
    if kind == "projection":
        annotations["id"] = str
        body["id"] = field(identifier=True, max_length=255)
    return type(name, (base,), body)


class TestAnAggregateInAnAggregateOrEntity:
    def test_aggregate_names_another_aggregate(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Shipment(Aggregate):
                customer: Customer | None = None

        message = str(exc.value)
        assert "`customer`" in message
        assert "`Customer`" in message
        assert "identifier" in message

    def test_entity_names_its_own_root(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class OrderItem(Entity, part_of=Order):
                order: Order | None = None

        assert "the aggregate `Order`" in str(exc.value)
        assert "identifier" in str(exc.value)

    def test_entity_names_a_list_of_aggregates(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Membership(Entity):
                customers: list[Customer] = field(default_factory=list)

        assert "the aggregate `Customer`" in str(exc.value)
        assert "identifier" in str(exc.value)

    def test_aggregate_names_aggregates_in_a_list_annotation(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Shipment(Aggregate):
                customers: FieldSpec(list[Customer], default=list)

        assert "`customers`" in str(exc.value)
        assert "the aggregate `Customer`" in str(exc.value)
        assert "identifier" in str(exc.value)

    def test_optional_list_of_aggregates_gets_the_identifier_advice(self):
        """The check runs before the child-list rule that refuses ``| None``."""
        with pytest.raises(IncorrectUsageError) as exc:

            class Shipment(Aggregate):
                customers: list[Customer] | None = None

        assert "identifier" in str(exc.value)
        assert "child entities" not in str(exc.value)

    def test_field_call_and_bare_annotation_get_one_message(self):
        with pytest.raises(IncorrectUsageError) as bare:

            class Shipment(Aggregate):
                customer: Customer | None = None

        with pytest.raises(IncorrectUsageError) as called:

            class Shipment(Aggregate):
                customer: Customer | None = field(default=None)

        assert "identifier" in str(bare.value)
        assert str(called.value) == str(bare.value)

    def test_aggregate_beside_a_field_function(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Shipment(Aggregate):
                customer: Customer | None = field(default=None)

        assert "the aggregate `Customer`" in str(exc.value)
        assert "identifier" in str(exc.value)

    def test_aggregate_beside_a_reference_states_its_type(self):
        class OrderNote(Entity, part_of=Order):
            order: Order | None = _Reference(Order)

        assert isinstance(declared_fields(OrderNote)["order"], _Reference)

    def test_aggregate_names_itself_at_init(self, test_domain):
        class Node(Aggregate):
            parent: "Node | None" = None

        test_domain.register(Node)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert str(exc.value) == (
            "Field `parent` of `Node` names the aggregate `Node`. A field holds "
            "its own aggregate only by its identifier. Declare a field that holds "
            "the identifier of `Node` in its place."
        )

    def test_aggregate_in_a_type_statement(self):
        type Buyer = Customer
        with pytest.raises(IncorrectUsageError) as exc:

            class Shipment(Aggregate):
                buyer: Buyer | None = None

        assert "the aggregate `Customer`" in str(exc.value)

    def test_aggregate_in_a_mixin(self):
        class HasBuyer:
            buyer: Customer | None = None

        with pytest.raises(IncorrectUsageError) as exc:

            class Shipment(HasBuyer, Aggregate):
                pass

        assert "`buyer`" in str(exc.value)
        assert "identifier" in str(exc.value)


class TestAnEntityOrAggregateInAMessageOrValue:
    def test_event_names_an_entity(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class ItemAdded(Event):
                item: Item

        message = str(exc.value)
        assert "`ItemAdded`" in message
        assert "`item`" in message
        assert "the entity `Item`" in message
        assert _value_object_advice("ItemAdded", "item") in message
        assert OLD_TEXT not in message

    def test_command_names_a_list_of_entities(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class PlaceOrder(Command):
                items: list[Item] = field(default_factory=list)

        assert _value_object_advice("PlaceOrder", "items") in str(exc.value)

    def test_alias_that_names_itself_finds_the_entity(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class TreeGrown(Event):
                tree: Tree

        assert "the entity `Item`" in str(exc.value)
        assert _value_object_advice("TreeGrown", "tree") in str(exc.value)

    def test_generic_alias_argument_names_an_entity(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class PairMade(Event):
                pair: Pair[Item]

        assert "the entity `Item`" in str(exc.value)
        assert _value_object_advice("PairMade", "pair") in str(exc.value)

    def test_alias_whose_value_raises_gets_the_field_reader_error(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class BrokenSent(Event):
                broken: Broken

        assert "The value of the shared type `Broken`" in str(exc.value)
        assert "raises `AttributeError`" in str(exc.value)

    def test_alias_whose_value_raises_on_an_aggregate(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Shipment(Aggregate):
                broken: Broken

        assert "The value of the shared type `Broken`" in str(exc.value)

    @pytest.mark.parametrize("kind", ["value object", "projection", "query"])
    def test_optional_entity_on_each_kind(self, kind):
        with pytest.raises(IncorrectUsageError) as exc:
            _declare(kind, "Holder", {"item": Item | None}, {"item": None})

        assert "the entity `Item`" in str(exc.value)
        assert DATA_BASES[kind][1] in str(exc.value)
        assert _value_object_advice("Holder", "item") in str(exc.value)

    @pytest.mark.parametrize("kind", list(DATA_BASES))
    def test_optional_aggregate_on_each_kind(self, kind):
        with pytest.raises(IncorrectUsageError) as exc:
            _declare(kind, "Holder", {"order": Order | None}, {"order": None})

        assert "the aggregate `Order`" in str(exc.value)
        assert f"{DATA_BASES[kind][1]} holds no entity" in str(exc.value)
        assert _value_object_advice("Holder", "order") in str(exc.value)

    @pytest.mark.parametrize(
        "annotation, namespace",
        [
            (Item, {}),
            (Item | None, {"item": None}),
            (Optional[Item], {"item": None}),  # noqa: UP045 - the form under test
            (list[Item], {"item": field(default_factory=list)}),
            (list[Item] | None, {"item": None}),
            (set[Item], {"item": field(default_factory=set)}),
            (dict[str, Item], {"item": field(default_factory=dict)}),
            (Line, {}),
            (Line | None, {"item": None}),
            (list[Line], {"item": field(default_factory=list)}),
        ],
        ids=[
            "bare",
            "optional",
            "typing-optional",
            "list",
            "optional-list",
            "set",
            "dict",
            "alias",
            "optional-alias",
            "list-of-alias",
        ],
    )
    @pytest.mark.parametrize("kind", list(DATA_BASES))
    def test_every_shape_on_each_kind(self, kind, annotation, namespace):
        with pytest.raises(IncorrectUsageError) as exc:
            _declare(kind, "Holder", {"item": annotation}, namespace)

        assert "the entity `Item`" in str(exc.value)
        assert f"{DATA_BASES[kind][1]} holds no entity" in str(exc.value)
        assert _value_object_advice("Holder", "item") in str(exc.value)

    @pytest.mark.parametrize(
        "annotation",
        [Wrap[int], Callable[[Item], None], ItemId],
        ids=["generic-alias-value", "callable-argument", "new-type"],
    )
    def test_entity_inside_another_form(self, annotation):
        with pytest.raises(IncorrectUsageError) as exc:
            _declare("event", "Holder", {"item": annotation}, {})

        assert "the entity `Item`" in str(exc.value)
        assert _value_object_advice("Holder", "item") in str(exc.value)

    @pytest.mark.parametrize("kind", list(DATA_BASES))
    def test_entity_beside_a_field_function(self, kind):
        with pytest.raises(IncorrectUsageError) as exc:
            _declare(
                kind,
                "Holder",
                {"item": Item | None},
                {"item": field(default=None)},
            )

        assert "the entity `Item`" in str(exc.value)
        assert _value_object_advice("Holder", "item") in str(exc.value)

    @pytest.mark.parametrize(
        "annotation, namespace",
        [
            (Item, {}),
            (Item | None, {"item": None}),
            (list[Customer] | None, {"item": None}),
        ],
        ids=["entity", "optional-entity", "optional-list-of-aggregates"],
    )
    @pytest.mark.parametrize("kind", list(DATA_BASES))
    def test_field_call_and_bare_annotation_get_one_message(
        self, kind, annotation, namespace
    ):
        with pytest.raises(IncorrectUsageError) as bare:
            _declare(kind, "Holder", {"item": annotation}, namespace)
        default = namespace.get("item")
        with pytest.raises(IncorrectUsageError) as called:
            _declare(
                kind, "Holder", {"item": annotation}, {"item": field(default=default)}
            )

        assert "holds no entity or aggregate" in str(bare.value)
        assert str(called.value) == str(bare.value)

    def test_event_names_an_entity_in_a_list_field_spec(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class ItemsAdded(Event):
                items = FieldSpec(list[Item], default=list)

        assert "`items`" in str(exc.value)
        assert _value_object_advice("ItemsAdded", "items") in str(exc.value)

    @pytest.mark.parametrize("kind", list(DATA_BASES))
    def test_list_field_spec_as_the_annotation_on_each_kind(self, kind):
        with pytest.raises(IncorrectUsageError) as exc:
            _declare(kind, "Holder", {"items": FieldSpec(list[Item], default=list)}, {})

        message = str(exc.value)
        assert "`items`" in message
        assert f"{DATA_BASES[kind][1]} holds no entity or aggregate" in message
        assert _value_object_advice("Holder", "items") in message

    @pytest.mark.parametrize(
        "declared",
        [_HasMany(Item), _HasOne(Item), _Reference(Order)],
        ids=["has-many", "has-one", "reference"],
    )
    @pytest.mark.parametrize("kind", list(DATA_BASES))
    def test_association_field_on_each_kind(self, kind, declared):
        with pytest.raises(IncorrectUsageError) as exc:
            _declare(kind, "Holder", {}, {"link": declared})

        message = str(exc.value)
        assert f"is a {declared.noun} of type" in message
        assert _value_object_advice("Holder", "link") in message
        assert OLD_TEXT not in message

    @pytest.mark.parametrize(
        "declared",
        [_HasMany(Item), _HasOne(Item), _Reference(Order)],
        ids=["has-many", "has-one", "reference"],
    )
    @pytest.mark.parametrize("kind", list(DATA_BASES))
    def test_association_field_as_the_annotation_on_each_kind(self, kind, declared):
        with pytest.raises(IncorrectUsageError) as exc:
            _declare(kind, "Holder", {"link": declared}, {})

        message = str(exc.value)
        assert f"is a {declared.noun} of type" in message
        assert _value_object_advice("Holder", "link") in message


class TestAProcessManager:
    def test_aggregate_gets_the_identifier_advice(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Fulfillment(ProcessManager):
                order: Order | None = None

        message = str(exc.value)
        assert "`order`" in message
        assert "`Order`" in message
        assert "identifier" in message

    def test_entity_gets_the_value_object_advice(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Fulfillment(ProcessManager):
                item: Item | None = None

        message = str(exc.value)
        assert "`Fulfillment`" in message
        assert "the entity `Item`" in message
        assert _value_object_advice("Fulfillment", "item") in message

    @pytest.mark.parametrize(
        "declared",
        [FieldSpec(list[Item], default=list), _HasMany(Item)],
        ids=["list", "has-many"],
    )
    def test_field_of_entities(self, declared):
        with pytest.raises(IncorrectUsageError) as exc:
            type(
                "Fulfillment",
                (ProcessManager,),
                {"__module__": __name__, "items": declared},
            )

        message = str(exc.value)
        assert "`Fulfillment`" in message
        assert "`items`" in message
        assert "`Item`" in message
        assert _value_object_advice("Fulfillment", "items") in message

    def test_aggregate_beside_a_field_function(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Fulfillment(ProcessManager):
                order: Order | None = field(default=None)

        assert "the aggregate `Order`" in str(exc.value)
        assert "identifier" in str(exc.value)

    def test_list_field_spec_as_the_annotation(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Fulfillment(ProcessManager):
                items: FieldSpec(list[Item], default=list)

        assert "`items`" in str(exc.value)
        assert _value_object_advice("Fulfillment", "items") in str(exc.value)

    def test_quoted_reference_gets_the_identifier_advice(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Fulfillment(ProcessManager):
                order = _Reference("Order")

        assert "`order`" in str(exc.value)
        assert "identifier" in str(exc.value)

    def test_reference_as_the_annotation_gets_the_identifier_advice(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Fulfillment(ProcessManager):
                order: _Reference(Order)

        assert "`order`" in str(exc.value)
        assert "identifier" in str(exc.value)

    def test_has_many_as_the_annotation_gets_the_value_object_advice(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Fulfillment(ProcessManager):
                items: _HasMany(Item)

        assert _value_object_advice("Fulfillment", "items") in str(exc.value)

    @pytest.mark.parametrize("declared", [_HasMany("Item"), _HasOne("Item")])
    def test_quoted_association_gets_the_value_object_advice(self, declared):
        with pytest.raises(IncorrectUsageError) as exc:
            type(
                "Fulfillment",
                (ProcessManager,),
                {"__module__": __name__, "items": declared},
            )

        assert "`items`" in str(exc.value)
        assert _value_object_advice("Fulfillment", "items") in str(exc.value)


class TestLegalForms:
    def test_event_holds_a_value_object(self):
        class AddressChanged(Event):
            address: Address | None = None
            addresses: list[Address] = field(default_factory=list)

        assert {"address", "addresses"} <= set(declared_fields(AddressChanged))

    def test_class_variable_names_another_aggregate(self):
        class Shipment(Aggregate):
            target_type: ClassVar[type[Customer]] = Customer

        assert Shipment.target_type is Customer
        assert "target_type" not in declared_fields(Shipment)

    def test_aggregate_holds_a_list_of_child_entities(self, test_domain):
        class Basket(Aggregate):
            items: list["BasketItem"] = field(default_factory=list)

        test_domain.register(Basket)

        class BasketItem(Entity, part_of=Basket):
            sku: str | None = None

        test_domain.register(BasketItem)

        test_domain.init(traverse=False)

        assert isinstance(declared_fields(Basket)["items"], _HasMany)

    def test_child_reference_to_its_root_under_has_many(self, test_domain):
        class Basket(Aggregate):
            items = _HasMany("BasketItem")

        test_domain.register(Basket)

        class BasketItem(Entity, part_of=Basket):
            basket = _Reference("Basket")

        test_domain.register(BasketItem)

        test_domain.init(traverse=False)

        assert isinstance(declared_fields(BasketItem)["basket"], _Reference)

    def test_aggregate_reference_to_another_root_passes_init(self, test_domain):
        class Invoice(Aggregate):
            customer = _Reference(Customer)

        test_domain.register(Invoice)

        test_domain.register(Customer)
        test_domain.init(traverse=False)

        assert isinstance(declared_fields(Invoice)["customer"], _Reference)

    def test_has_many_to_an_aggregate_is_refused_at_init(self, test_domain):
        class Shipment(Aggregate):
            customers = _HasMany(Customer)

        test_domain.register(Shipment)

        test_domain.register(Customer)
        with pytest.raises(IncorrectUsageError, match="is not linked to an Entity"):
            test_domain.init(traverse=False)

    def test_fact_event_holds_value_objects(self, test_domain):
        class Cart(Aggregate, fact_events=True):
            lines: list["CartLine"] = field(default_factory=list)
            coupon: "CartCoupon | None" = None

        test_domain.register(Cart)

        class CartLine(Entity, part_of=Cart):
            sku: str | None = None

        test_domain.register(CartLine)

        class CartCoupon(Entity, part_of=Cart):
            code: str | None = None

        test_domain.register(CartCoupon)

        test_domain.init(traverse=False)

        fact_fields = Cart._fact_event_cls.model_fields
        held = [fact_fields["lines"].annotation, fact_fields["coupon"].annotation]
        classes = [
            arg
            for annotation in held
            for arg in _classes_in(annotation)
            if hasattr(arg, "element_type")
        ]
        assert classes
        assert all(cls.element_type.value == "VALUE_OBJECT" for cls in classes)

        test_domain.init(traverse=False)

        lines = Cart._fact_event_cls.model_fields["lines"].annotation
        assert [cls.element_type.value for cls in _classes_in(lines)[-1:]] == [
            "VALUE_OBJECT"
        ]


def _classes_in(annotation) -> list:
    args = getattr(annotation, "__args__", ())
    found = [annotation] if isinstance(annotation, type) else []
    return found + [cls for arg in args for cls in _classes_in(arg)]


class TestQuotedNamesAtInit:
    def test_event_names_a_registered_entity(self, test_domain):
        class ItemAdded(Event, part_of=Order):
            item: "Thing"

        test_domain.register(ItemAdded)

        class Thing(Entity, part_of=Order):
            sku: str | None = None

        test_domain.register(Thing)

        test_domain.register(Order)
        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        message = str(exc.value)
        assert "`ItemAdded`" in message
        assert "`item`" in message
        assert _value_object_advice("ItemAdded", "item") in message

    def test_name_pydantic_resolved_from_the_defining_function(self, test_domain):
        class Thing(Entity, part_of=Order):
            sku: str | None = None

        class ItemAdded(Event, part_of=Order):
            item: "Thing | None" = None

        test_domain.register(ItemAdded)

        test_domain.register(Thing)
        test_domain.register(Order)
        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert _value_object_advice("ItemAdded", "item") in str(exc.value)

    def test_aggregate_names_a_registered_aggregate(self, test_domain):
        class Shipment(Aggregate):
            other: "Buyer | None" = None

        test_domain.register(Shipment)

        class Buyer(Aggregate):
            name: str | None = None

        test_domain.register(Buyer)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        message = str(exc.value)
        assert "`other`" in message
        assert "`Buyer`" in message
        assert "identifier" in message

    def test_list_field_spec_names_a_registered_entity(self, test_domain):
        class ItemsAdded(Event, part_of=Order):
            items = FieldSpec(list["Thing"], default=list)

        test_domain.register(ItemsAdded)

        class Thing(Entity, part_of=Order):
            sku: str | None = None

        test_domain.register(Thing)

        test_domain.register(Order)
        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert _value_object_advice("ItemsAdded", "items") in str(exc.value)

    def test_list_annotation_names_a_registered_entity(self, test_domain):
        class ItemsAdded(Event, part_of=Order):
            items: FieldSpec(list["Thing"], default=list)

        test_domain.register(ItemsAdded)

        class Thing(Entity, part_of=Order):
            sku: str | None = None

        test_domain.register(Thing)

        test_domain.register(Order)
        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert _value_object_advice("ItemsAdded", "items") in str(exc.value)

    def test_value_object_names_a_registered_entity(self, test_domain):
        class Holder(ValueObject):
            item: "Thing | None" = None

        test_domain.register(Holder)

        class Thing(Entity, part_of=Order):
            sku: str | None = None

        test_domain.register(Thing)

        test_domain.register(Order)
        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert _value_object_advice("Holder", "item") in str(exc.value)

    def test_value_object_names_an_entity_beside_an_unknown_name(self, test_domain):
        class Holder(ValueObject):
            item: "Thing | Unknown | None" = None  # noqa: F821 - the name under test

        test_domain.register(Holder)

        class Thing(Entity, part_of=Order):
            sku: str | None = None

        test_domain.register(Thing)

        test_domain.register(Order)
        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "the entity `Thing`" in str(exc.value)
        assert _value_object_advice("Holder", "item") in str(exc.value)

    def test_process_manager_names_a_registered_entity(self, test_domain):
        class Fulfillment(ProcessManager, stream_categories=["fulfillment"]):
            item: "Thing | None" = None

        test_domain.register(Fulfillment)

        class Thing(Entity, part_of=Order):
            sku: str | None = None

        test_domain.register(Thing)

        test_domain.register(Order)
        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "A process manager holds no entity" in str(exc.value)
        assert _value_object_advice("Fulfillment", "item") in str(exc.value)

    def test_process_manager_names_a_registered_aggregate(self, test_domain):
        class Fulfillment(ProcessManager, stream_categories=["fulfillment"]):
            buyer: "Buyer | None" = None

        test_domain.register(Fulfillment)

        class Buyer(Aggregate):
            name: str | None = None

        test_domain.register(Buyer)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "the aggregate `Buyer`" in str(exc.value)
        assert "identifier" in str(exc.value)

    def test_process_manager_list_field_spec_names_a_registered_entity(
        self, test_domain
    ):
        class Fulfillment(ProcessManager, stream_categories=["fulfillment"]):
            items = FieldSpec(list["Thing"], default=list)

        test_domain.register(Fulfillment)

        class Thing(Entity, part_of=Order):
            sku: str | None = None

        test_domain.register(Thing)

        test_domain.register(Order)
        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert _value_object_advice("Fulfillment", "items") in str(exc.value)

    def test_projection_names_a_registered_entity(self, test_domain):
        class Board(Projection):
            id: str = auto(identifier=True)
            item: "Thing | None" = None

        test_domain.register(Board)

        class Thing(Entity, part_of=Order):
            sku: str | None = None

        test_domain.register(Thing)

        test_domain.register(Order)
        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "A projection holds no entity" in str(exc.value)
        assert _value_object_advice("Board", "item") in str(exc.value)

    def test_query_names_a_registered_aggregate(self, test_domain):
        class Board(Projection):
            id: str = auto(identifier=True)

        test_domain.register(Board)

        class FindBoard(Query, part_of=Board):
            buyer: "Buyer | None" = None

        test_domain.register(FindBoard)

        class Buyer(Aggregate):
            name: str | None = None

        test_domain.register(Buyer)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "A query holds no entity" in str(exc.value)
        assert _value_object_advice("FindBoard", "buyer") in str(exc.value)

    def test_value_object_names_a_registered_value_object(self, test_domain):
        class Holder(ValueObject):
            label: "Label | None" = None

        test_domain.register(Holder)

        class Label(ValueObject):
            text: str | None = None

        test_domain.register(Label)

        test_domain.init(traverse=False)

        assert Holder(label=Label(text="fragile")).label.text == "fragile"

    def test_deferred_field_call_names_a_registered_aggregate(self, test_domain):
        class Placed(Event, part_of=Order):
            buyer: "Buyer | None" = field(default=None)

        test_domain.register(Placed)

        class Buyer(Aggregate):
            name: str | None = None

        test_domain.register(Buyer)

        test_domain.register(Order)
        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "the aggregate `Buyer`" in str(exc.value)
        assert _value_object_advice("Placed", "buyer") in str(exc.value)

    def test_child_entity_still_builds_at_init(self, test_domain):
        class Basket(Aggregate):
            item: "BasketItem | None" = None

        test_domain.register(Basket)

        class BasketItem(Entity, part_of=Basket):
            sku: str | None = None

        test_domain.register(BasketItem)

        test_domain.init(traverse=False)

        assert isinstance(declared_fields(Basket)["item"], Association)


def _beside(annotation) -> dict:
    """Return the arguments of ``_declare`` for ``item`` with ``annotation`` beside a field function."""
    return {
        "annotations": {"item": annotation},
        "namespace": {"item": field(default=None)},
    }


class TestQuotedNamesBesideAFieldFunction:
    @pytest.mark.parametrize(
        "quoted, unquoted",
        [
            ("Item | None", Item | None),
            ("Item", Item),
            (Optional["Item"], Item | None),
            (list["Item"], list[Item]),
            (" Item | None", Item | None),
        ],
        ids=["optional", "bare", "typing-optional", "list", "leading-space"],
    )
    @pytest.mark.parametrize("kind", list(DATA_BASES))
    def test_message_equals_the_unquoted_one(self, kind, quoted, unquoted):
        with pytest.raises(IncorrectUsageError) as expected:
            _declare(kind, "Holder", **_beside(unquoted))
        with pytest.raises(IncorrectUsageError) as exc:
            _declare(kind, "Holder", **_beside(quoted))

        assert "the entity `Item`" in str(exc.value)
        assert _value_object_advice("Holder", "item") in str(exc.value)
        assert str(exc.value) == str(expected.value)

    @pytest.mark.parametrize(
        "base",
        [Aggregate, Entity, ProcessManager],
        ids=lambda b: b.__name__,
    )
    def test_aggregate_gets_the_identifier_advice(self, base):
        with pytest.raises(IncorrectUsageError) as exc:

            class Shipment(base):
                customer: "Customer | None" = field(default=None)

        assert "the aggregate `Customer`" in str(exc.value)
        assert "identifier" in str(exc.value)


CHECKED_KINDS = [*DATA_BASES, "process manager"]

# The annotations that use a statement of the module ``shared``.
HELD_FORMS = [
    "shared.Held[int]",
    "shared.Plain",
    "shared.Plain | None",
    "list[shared.Plain]",
    "dict[str, shared.Plain]",
    "shared.Outer",
]


class TestATypeStatementBesideAFieldFunction:
    @pytest.mark.parametrize(
        "annotation",
        [
            "QuotedItems",
            QuotedItems,
            "Nested",
            Nested,
            "QuotedWrap[int]",
            QuotedWrap[int],
            Optional["QuotedItems"],
            QuotedItem | None,
            Annotated[QuotedItems, "note"],
            InCall,
            Box[QuotedItems],
            QuotedItems | Unknowns,
            Box[Broken] | QuotedItems,
            "QuotedTree",
            QuotedTree,
        ],
        ids=[
            "quoted",
            "unquoted",
            "quoted-nested",
            "nested",
            "quoted-generic",
            "generic",
            "typing-optional",
            "quoted-class-or-none",
            "annotated",
            "callable-argument",
            "generic-argument",
            "beside-an-unknown-name",
            "beside-a-value-that-raises",
            "quoted-cycle",
            "cycle",
        ],
    )
    @pytest.mark.parametrize("in_mixin", [False, True], ids=["element", "mixin"])
    @pytest.mark.parametrize("kind", CHECKED_KINDS)
    def test_message_equals_the_direct_one(self, kind, in_mixin, annotation):
        with pytest.raises(IncorrectUsageError) as expected:
            _declare_beside(kind, list["Item"], in_mixin=in_mixin)
        with pytest.raises(IncorrectUsageError) as exc:
            _declare_beside(kind, annotation, in_mixin=in_mixin)

        assert "names the entity `Item`" in str(exc.value)
        assert str(exc.value) == str(expected.value)

    @pytest.mark.parametrize("in_mixin", [False, True], ids=["element", "mixin"])
    @pytest.mark.parametrize("kind", ["aggregate", "entity"])
    def test_aggregate_on_an_aggregate_or_entity(self, kind, in_mixin):
        with pytest.raises(IncorrectUsageError) as exc:
            _declare_beside(kind, QuotedOrders, in_mixin=in_mixin)

        assert "names the aggregate `Order`" in str(exc.value)
        assert "identifier" in str(exc.value)

    @pytest.mark.parametrize(
        "annotation, named",
        [
            (QuotedWrap[int] | QuotedOrders, "the entity `Item`"),
            (QuotedOrders | QuotedWrap[int], "the aggregate `Order`"),
        ],
    )
    def test_message_names_the_first_refused_class(self, annotation, named):
        with pytest.raises(IncorrectUsageError) as exc:
            _declare_beside("event", annotation, in_mixin=True)

        assert f"names {named}" in str(exc.value)

    @pytest.mark.parametrize(
        "annotation",
        [
            "Loop",
            Loop,
            Pong,
            "MaybeAddress",
            MaybeAddress,
            Unknowns,
            ItemOrUnknown,
            QuotedInCall,
            ClassVar[QuotedItems],
            Literal["QuotedItems"],
            Annotated[str, QuotedItems],
            QuotedParameter[int],
            QuotedItemId,
            QuotedItemsId,
        ],
        ids=[
            "quoted-cycle",
            "cycle",
            "mutual-cycle",
            "quoted-value-object",
            "value-object",
            "unknown-name",
            "item-beside-an-unknown-name",
            "quoted-callable-argument",
            "class-variable",
            "literal",
            "annotated-metadata",
            "type-parameter",
            "quoted-base-of-a-new-type",
            "statement-as-the-base-of-a-new-type",
        ],
    )
    @pytest.mark.parametrize("in_mixin", [False, True], ids=["element", "mixin"])
    @pytest.mark.parametrize("kind", CHECKED_KINDS)
    def test_statement_that_passes(self, kind, in_mixin, annotation):
        holder = _declare_beside(kind, annotation, in_mixin=in_mixin)

        assert holder.__name__ == "Holder"

    # A plain mixin has no passing case: Pydantic raises on both annotations there.
    @pytest.mark.parametrize(
        "annotation",
        [Box[Broken], list[ClassVar[QuotedItems]]],
        ids=["value-that-raises", "inside-a-class-variable"],
    )
    @pytest.mark.parametrize("kind", CHECKED_KINDS)
    def test_statement_that_passes_on_the_element(self, kind, annotation):
        holder = _declare_beside(kind, annotation, in_mixin=False)

        assert holder.__name__ == "Holder"

    @pytest.mark.parametrize("kind", CHECKED_KINDS)
    def test_generic_cycle_that_grows_ends(self, kind):
        holder = _declare_beside(kind, Growing[int], in_mixin=False)

        assert holder.__name__ == "Holder"

    @pytest.mark.parametrize("held", HELD_FORMS)
    @pytest.mark.parametrize("in_mixin", [False, True], ids=["element", "mixin"])
    def test_quoted_name_is_a_value_object_in_the_module_of_the_statement(
        self, monkeypatch, in_mixin, held
    ):
        shared, shop = _shared_and_shop(
            monkeypatch, in_shared=ValueObject, in_shop=Aggregate
        )

        holder = _declare_beside(
            "event",
            eval(held, {"shared": shared}),
            in_mixin=in_mixin,
            module=shop.__name__,
        )

        assert holder.__name__ == "Holder"

    @pytest.mark.parametrize("held", HELD_FORMS)
    @pytest.mark.parametrize("in_mixin", [False, True], ids=["element", "mixin"])
    def test_quoted_name_is_an_aggregate_in_the_module_of_the_statement(
        self, monkeypatch, in_mixin, held
    ):
        shared, shop = _shared_and_shop(
            monkeypatch, in_shared=Aggregate, in_shop=ValueObject
        )

        with pytest.raises(IncorrectUsageError, match="names the aggregate `Money`"):
            _declare_beside(
                "event",
                eval(held, {"shared": shared}),
                in_mixin=in_mixin,
                module=shop.__name__,
            )

    def test_plain_field_refuses_a_statement_whose_value_is_a_quoted_name(self):
        with pytest.raises(IncorrectUsageError, match="names the entity `Item`"):

            class Shipped(Event, part_of=Order):
                item: QuotedItem | None = None

    def test_plain_field_takes_a_statement_whose_value_is_a_quoted_name(
        self, test_domain
    ):
        class Shipped(Event, part_of=Order):
            address: QuotedAddress | None = None

        test_domain.register(Order)
        test_domain.register(Shipped)
        test_domain.init(traverse=False)

        address = Address(street="1 Main St")

        assert Shipped(address=address).address == address
        assert Shipped().address is None

    def test_private_name_in_a_mixin_is_no_field(self):
        class Tagged:
            _item: QuotedItems = FieldSpec(str)

        class Shipped(Tagged, Event, part_of=Order):
            note: str | None = None

        assert list(declared_fields(Shipped)) == ["note"]

    def test_plain_field_keeps_its_error_for_an_unknown_name(self, test_domain):
        class Shipped(Event, part_of=Order):
            things: Unknowns | None = None

        test_domain.register(Order)
        test_domain.register(Shipped)

        with pytest.raises(ConfigurationError) as exc:
            test_domain.init(traverse=False)

        assert exc.value.args[0] == {
            "element": "Unresolved references in domain `Test`: `Shipped.things` "
            "has a type annotation that names undefined `Unknown`. Register the "
            "class that each reference names, or correct the name."
        }


class TestQuotedNamesOfLaterClassesAtInit:
    def test_event_names_an_entity_declared_later(self, test_domain):
        class Shipped(Event, part_of=Order):
            thing: "Thing | None" = None

        test_domain.register(Shipped)

        class Thing(Entity, part_of=Order):
            label: str | None = None

        test_domain.register(Thing)

        test_domain.register(Order)
        messages = []
        for _ in range(2):
            with pytest.raises(IncorrectUsageError) as exc:
                test_domain.init(traverse=False)
            messages.append(str(exc.value))

        assert messages[0] == messages[1]
        assert "Field `thing` of `Shipped` names the entity `Thing`" in messages[0]
        assert _value_object_advice("Shipped", "thing") in messages[0]

    @pytest.mark.parametrize(
        "annotation",
        [
            "Buyer | None",
            "Buyer",
            Optional["Buyer"],  # noqa: F821 - the name under test
            list["Buyer"],  # noqa: F821 - the name under test
        ],
        ids=[
            "optional",
            "bare",
            "typing-optional",
            "list",
        ],
    )
    @pytest.mark.parametrize("kind", [*DATA_BASES, "aggregate", "entity"])
    def test_each_kind_names_an_aggregate_declared_later(
        self, test_domain, kind, annotation
    ):
        holder = _declare_any(kind, annotation)
        _register(test_domain, kind, holder)

        class Buyer(Aggregate):
            name: str | None = None

        test_domain.register(Buyer)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        message = str(exc.value)
        assert "Field `item` of `Holder` names the aggregate `Buyer`" in message
        advice = (
            _value_object_advice("Holder", "item")
            if kind in DATA_BASES
            else "identifier of `Buyer`"
        )
        assert advice in message

    @pytest.mark.parametrize("base", [Aggregate, Projection])
    def test_only_the_first_of_two_fields_names_a_refused_class(
        self, test_domain, base
    ):
        class Holder(base):
            id: str = field(identifier=True, max_length=255)
            first: "Buyer | None" = None
            second: "Unknown | None" = None  # noqa: F821 - the name under test

        test_domain.register(Holder)

        class Buyer(Aggregate):
            name: str | None = None

        test_domain.register(Buyer)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "Field `first` of `Holder` names the aggregate `Buyer`" in str(exc.value)

    @pytest.mark.parametrize("kind", [*DATA_BASES, "aggregate", "entity"])
    def test_name_that_two_aggregates_share(self, test_domain, kind):
        holder = _declare_any(kind, "Buyer | None")
        _register(test_domain, kind, holder)
        for module in ("retail", "wholesale"):
            test_domain.register(_buyer(Aggregate, module))

        _assert_the_shared_name_is_refused(test_domain, kind)

    @pytest.mark.parametrize("kind", list(DATA_BASES))
    def test_name_that_an_entity_and_an_aggregate_share(self, test_domain, kind):
        holder = _declare_any(kind, "Buyer | None")
        _register(test_domain, kind, holder)

        class Store(Aggregate):
            name: str | None = None

        test_domain.register(Store)
        test_domain.register(_buyer(Entity, "retail", part_of=Store))
        test_domain.register(_buyer(Aggregate, "wholesale"))

        _assert_the_shared_name_is_refused(test_domain, kind)

    def test_process_manager_names_an_aggregate_declared_later(self, test_domain):
        class Fulfillment(ProcessManager, stream_categories=["fulfillment"]):
            buyer: "Buyer | None" = None

        test_domain.register(Fulfillment)

        class Buyer(Aggregate):
            name: str | None = None

        test_domain.register(Buyer)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "the aggregate `Buyer`" in str(exc.value)
        assert "identifier" in str(exc.value)

    def test_value_object_declared_later(self, test_domain):
        class Ship(Command, part_of=Order):
            place: "Place"

        test_domain.register(Ship)

        class Place(ValueObject):
            street: str | None = None

        test_domain.register(Place)

        test_domain.register(Order)
        test_domain.init(traverse=False)

        assert Ship(place=Place(street="Main")).place.street == "Main"

    def test_entity_names_its_aggregate_beside_a_reference(self, test_domain):
        class OrderNote(Entity, part_of=Order):
            order: "Order | None" = _Reference("Order")

        test_domain.register(OrderNote)

        test_domain.register(Order)
        test_domain.init(traverse=False)

        assert isinstance(declared_fields(OrderNote)["order"], _Reference)


class TestBindingsOfAQuotedName:
    def test_value_object_nested_in_the_aggregate(self, test_domain):
        class Shop(Aggregate):
            class Place(ValueObject):
                street: str | None = None

            test_domain.register(Place)

            place: "Shop.Place | None" = None

        test_domain.register(Shop)

        test_domain.init(traverse=False)

        shop = Shop(place=Shop.Place(street="Main"))
        assert shop.place.street == "Main"

    def test_entity_nested_in_a_later_aggregate(self, test_domain):
        class Shipped(Event, part_of=Order):
            thing: "Shop.Thing | None" = None

        test_domain.register(Shipped)

        class Shop(Aggregate):
            class Thing(Entity, part_of="Shop"):
                label: str | None = None

        test_domain.register(Shop)

        test_domain.register(Order)
        test_domain.register(Shop.Thing)
        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "Field `thing` of `Shipped` names the entity `Thing`" in str(exc.value)

    def test_class_body_binding_at_class_creation(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Shipped(Event):
                Local = Item
                thing: "Local | None" = None

        assert "Field `thing` of `Shipped` names the entity `Item`" in str(exc.value)

    @pytest.fixture
    def shipped(self, test_domain, monkeypatch):
        """Return an event that names ``Renamed``, which its module binds to the entity ``Item`` after the event."""
        module = ModuleType("shop_with_a_later_class")
        monkeypatch.setitem(sys.modules, module.__name__, module)
        event = type(
            "Shipped",
            (Event,),
            {
                "__module__": module.__name__,
                "__annotations__": {"thing": "Renamed | None"},
                "thing": None,
            },
            part_of=Order,
        )
        module.Renamed = Item
        test_domain.register(Order)
        test_domain.register(event)
        return event

    def test_module_binding_made_after_the_class(self, test_domain, shipped):
        test_domain.register(Item)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "Field `thing` of `Shipped` names the entity `Item`" in str(exc.value)

    def test_process_manager_refuses_a_later_class_that_is_not_registered(
        self, test_domain, monkeypatch
    ):
        module = ModuleType("fulfillment_with_a_later_class")
        monkeypatch.setitem(sys.modules, module.__name__, module)
        fulfillment = type(
            "Fulfillment",
            (ProcessManager,),
            {
                "__module__": module.__name__,
                "__annotations__": {"thing": "Renamed | None"},
                "thing": None,
            },
            stream_categories=["fulfillment"],
        )
        module.Renamed = Item
        test_domain.register(fulfillment)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "Field `thing` of `Fulfillment` names the entity `Item`" in str(
            exc.value
        )


class Board(Projection):
    id: str = auto(identifier=True)


OWNERS = {"command": Order, "event": Order, "entity": Order, "query": Board}


def _declare_beside(
    kind: str, annotation, *, in_mixin: bool, module: str = __name__
) -> type:
    """Create ``Holder`` of ``kind`` in ``module`` with ``annotation`` beside the ``FieldSpec`` field ``item``.

    With ``in_mixin``, the plain mixin ``ItemMixin`` declares ``item``.
    """
    bases = {
        "aggregate": Aggregate,
        "entity": Entity,
        "process manager": ProcessManager,
    }
    base = bases[kind] if kind in bases else DATA_BASES[kind][0]
    item = {
        "__module__": module,
        "__annotations__": {"item": annotation},
        "item": FieldSpec(str),
    }
    body = {"__module__": module, "__annotations__": {}}
    if not in_mixin:
        body = item
    if kind == "projection":
        body["__annotations__"]["id"] = str
        body["id"] = field(identifier=True, max_length=255)
    mixins = (type("ItemMixin", (), item),) if in_mixin else ()
    return type("Holder", (*mixins, base), body)


def _shared_and_shop(
    monkeypatch, in_shared: type, in_shop: type
) -> tuple[ModuleType, ModuleType]:
    """Return two modules that each hold their own ``Money``, the first with the ``type`` statements of ``HELD_FORMS`` that quote the name."""
    modules = []
    for name, base in [("shared_types", in_shared), ("shop", in_shop)]:
        module = ModuleType(name)
        monkeypatch.setitem(sys.modules, name, module)
        module.Money = type("Money", (base,), {"__module__": name})
        modules.append(module)
    shared, shop = modules
    exec(
        "type Held[T] = list['Money']\n"
        "type Plain = list['Money']\n"
        "type Outer = list[Plain]",
        vars(shared),
    )
    return shared, shop


def _declare_any(kind: str, annotation) -> type:
    """Create ``Holder`` of ``kind`` with an ``id`` and ``item``, annotated with ``annotation``."""
    bases = {
        "aggregate": Aggregate,
        "entity": Entity,
    }
    base = bases[kind] if kind in bases else DATA_BASES[kind][0]
    is_identified = kind in ("aggregate", "entity", "projection")
    return type(
        "Holder",
        (base,),
        {
            "__module__": __name__,
            "__annotations__": {
                "item": annotation,
                "id": str if is_identified else str | None,
            },
            "id": field(identifier=True, max_length=255) if is_identified else None,
            "item": None,
        },
        **({"part_of": OWNERS[kind]} if kind in OWNERS else {}),
    )


def _buyer(base: type, module: str, **keywords) -> type:
    """Create a class ``Buyer`` in ``module`` with one optional text field."""
    return type(
        "Buyer",
        (base,),
        {
            "__module__": module,
            "__annotations__": {"label": str | None},
            "label": None,
        },
        **keywords,
    )


def _assert_the_shared_name_is_refused(domain, kind: str) -> None:
    """Assert that ``init()`` refuses ``Holder.item``, whose name matches two classes."""
    error, message = (
        (ConfigurationError, "`Holder.item` has a type annotation that names undefined")
        if kind == "value object"
        else (
            IncorrectUsageError,
            "Field `item` of `Holder` is annotated `Buyer | None`",
        )
    )
    with pytest.raises(error) as exc:
        domain.init(traverse=False)

    assert message in str(exc.value)


def _register(domain, kind: str, holder: type) -> None:
    if kind in OWNERS:
        domain.register(OWNERS[kind])
    domain.register(holder)


def test_string_field_is_unaffected():
    class Renamed(Event):
        name: str | None = None

    assert "name" in declared_fields(Renamed)
