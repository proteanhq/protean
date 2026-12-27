"""A field refuses an entity or an aggregate its element cannot hold.

An aggregate and an entity hold a child entity and no aggregate. A command,
an event, a value object, a projection, a query and a process manager hold
neither. A class named directly raises when Python creates the element. A
quoted name in a field's own type raises once it resolves, when Python creates
the element or at ``Domain.init()``. A quoted annotation beside a
``ValueObject(...)`` field is checked when Python creates the element, if the
whole annotation resolves there. When any part does not resolve,
``Domain.init()`` checks the annotation, and refuses only a class that is
registered. On a process manager, ``Domain.init()`` also refuses a class that
is not registered.
"""

import sys
from collections.abc import Callable
from enum import Enum
from types import ModuleType
from typing import Annotated, ClassVar, Literal, NewType, Optional

import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.command import BaseCommand
from protean.core.entity import BaseEntity
from protean.core.event import BaseEvent
from protean.core.process_manager import BaseProcessManager
from protean.core.projection import BaseProjection
from protean.core.query import BaseQuery
from protean.core.value_object import BaseValueObject
from protean.exceptions import IncorrectUsageError
from protean.fields import (
    HasMany,
    HasOne,
    Identifier,
    List,
    Reference,
    String,
    ValueObject,
    ValueObjectFromEntity,
    field,
)
from protean.fields.association import Association
from protean.utils.reflection import declared_fields

OLD_TEXT = "can only contain basic field types"


class Order(BaseAggregate):
    number: str | None = None


class Customer(BaseAggregate):
    name: str | None = None


class Item(BaseEntity):
    sku: str | None = None


class Address(BaseValueObject):
    street: str | None = None


type Line = Item
type Tree = dict[str, Tree | Item]
type Pair[T] = tuple[T, T]
type Broken = Item.missing
type Wrap[T] = list[Item]
ItemId = NewType("ItemId", Item)


def _value_object_advice(owner: str, name: str) -> str:
    return f"Declare a value object with the fields `{owner}.{name}` needs"


DATA_BASES = {
    "command": (BaseCommand, "A command"),
    "event": (BaseEvent, "An event"),
    "value object": (BaseValueObject, "A value object"),
    "projection": (BaseProjection, "A projection"),
    "query": (BaseQuery, "A query"),
}


def _projection_namespace() -> dict:
    return {"id": Identifier(identifier=True)}


def _declare(kind: str, name: str, annotations: dict, namespace: dict) -> type:
    """Create an element class of ``kind`` with ``annotations`` and ``namespace``."""
    base, _ = DATA_BASES[kind]
    body = {"__annotations__": annotations, "__module__": __name__, **namespace}
    if kind == "projection":
        body.update(_projection_namespace())
    return type(name, (base,), body)


class TestAnAggregateInAnAggregateOrEntity:
    def test_aggregate_names_another_aggregate(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Shipment(BaseAggregate):
                customer: Customer | None = None

        message = str(exc.value)
        assert "`customer`" in message
        assert "`Customer`" in message
        assert "identifier" in message

    def test_entity_names_its_own_root(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class OrderItem(BaseEntity, part_of=Order):
                order: Order | None = None

        assert "the aggregate `Order`" in str(exc.value)
        assert "identifier" in str(exc.value)

    def test_entity_names_a_list_of_aggregates(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Membership(BaseEntity):
                customers: list[Customer] = field(default_factory=list)

        assert "the aggregate `Customer`" in str(exc.value)
        assert "identifier" in str(exc.value)

    def test_aggregate_names_aggregates_in_a_list_annotation(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Shipment(BaseAggregate):
                customers: List(content_type=Customer)

        assert "`customers`" in str(exc.value)
        assert "the aggregate `Customer`" in str(exc.value)
        assert "identifier" in str(exc.value)

    def test_optional_list_of_aggregates_gets_the_identifier_advice(self):
        """The check runs before the child-list rule that refuses ``| None``."""
        with pytest.raises(IncorrectUsageError) as exc:

            class Shipment(BaseAggregate):
                customers: list[Customer] | None = None

        assert "identifier" in str(exc.value)
        assert "child entities" not in str(exc.value)

    def test_field_call_and_bare_annotation_get_one_message(self):
        with pytest.raises(IncorrectUsageError) as bare:

            class Shipment(BaseAggregate):
                customer: Customer | None = None

        with pytest.raises(IncorrectUsageError) as called:

            class Shipment(BaseAggregate):
                customer: Customer | None = field(default=None)

        assert "identifier" in str(bare.value)
        assert str(called.value) == str(bare.value)

    def test_aggregate_beside_a_value_object_field(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Shipment(BaseAggregate):
                customer: Customer | None = ValueObject(Address)

        assert "the aggregate `Customer`" in str(exc.value)
        assert "identifier" in str(exc.value)

    def test_aggregate_beside_a_reference_states_its_type(self):
        class OrderNote(BaseEntity, part_of=Order):
            order: Order | None = Reference(Order)

        assert isinstance(declared_fields(OrderNote)["order"], Reference)

    def test_aggregate_names_itself_at_init(self, test_domain):
        @test_domain.aggregate
        class Node(BaseAggregate):
            parent: "Node | None" = None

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

            class Shipment(BaseAggregate):
                buyer: Buyer | None = None

        assert "the aggregate `Customer`" in str(exc.value)

    def test_aggregate_in_a_mixin(self):
        class HasBuyer:
            buyer: Customer | None = None

        with pytest.raises(IncorrectUsageError) as exc:

            class Shipment(HasBuyer, BaseAggregate):
                pass

        assert "`buyer`" in str(exc.value)
        assert "identifier" in str(exc.value)


class TestAnEntityOrAggregateInAMessageOrValue:
    def test_event_names_an_entity(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class ItemAdded(BaseEvent):
                item: Item

        message = str(exc.value)
        assert "`ItemAdded`" in message
        assert "`item`" in message
        assert "the entity `Item`" in message
        assert _value_object_advice("ItemAdded", "item") in message
        assert OLD_TEXT not in message

    def test_command_names_a_list_of_entities(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class PlaceOrder(BaseCommand):
                items: list[Item] = field(default_factory=list)

        assert _value_object_advice("PlaceOrder", "items") in str(exc.value)

    def test_alias_that_names_itself_finds_the_entity(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class TreeGrown(BaseEvent):
                tree: Tree

        assert "the entity `Item`" in str(exc.value)
        assert _value_object_advice("TreeGrown", "tree") in str(exc.value)

    def test_generic_alias_argument_names_an_entity(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class PairMade(BaseEvent):
                pair: Pair[Item]

        assert "the entity `Item`" in str(exc.value)
        assert _value_object_advice("PairMade", "pair") in str(exc.value)

    def test_alias_whose_value_raises_gets_the_field_reader_error(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class BrokenSent(BaseEvent):
                broken: Broken

        assert "The value of the shared type `Broken`" in str(exc.value)
        assert "raises `AttributeError`" in str(exc.value)

    def test_alias_whose_value_raises_on_an_aggregate(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Shipment(BaseAggregate):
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
    def test_entity_beside_a_value_object_field(self, kind):
        with pytest.raises(IncorrectUsageError) as exc:
            _declare(
                kind, "Holder", {"item": Item | None}, {"item": ValueObject(Address)}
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

    def test_event_names_an_entity_in_a_list_function(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class ItemsAdded(BaseEvent):
                items = List(content_type=Item)

        assert "`items`" in str(exc.value)
        assert _value_object_advice("ItemsAdded", "items") in str(exc.value)

    @pytest.mark.parametrize("kind", list(DATA_BASES))
    def test_list_function_as_the_annotation_on_each_kind(self, kind):
        with pytest.raises(IncorrectUsageError) as exc:
            _declare(kind, "Holder", {"items": List(content_type=Item)}, {})

        message = str(exc.value)
        assert "`items`" in message
        assert f"{DATA_BASES[kind][1]} holds no entity or aggregate" in message
        assert _value_object_advice("Holder", "items") in message

    @pytest.mark.parametrize(
        "declared",
        [HasMany(Item), HasOne(Item), Reference(Order)],
        ids=["has-many", "has-one", "reference"],
    )
    @pytest.mark.parametrize("kind", list(DATA_BASES))
    def test_association_field_on_each_kind(self, kind, declared):
        with pytest.raises(IncorrectUsageError) as exc:
            _declare(kind, "Holder", {}, {"link": declared})

        message = str(exc.value)
        assert f"is a `{type(declared).__name__}` field" in message
        assert _value_object_advice("Holder", "link") in message
        assert OLD_TEXT not in message

    @pytest.mark.parametrize(
        "declared",
        [HasMany(Item), HasOne(Item), Reference(Order)],
        ids=["has-many", "has-one", "reference"],
    )
    @pytest.mark.parametrize("kind", list(DATA_BASES))
    def test_association_field_as_the_annotation_on_each_kind(self, kind, declared):
        with pytest.raises(IncorrectUsageError) as exc:
            _declare(kind, "Holder", {"link": declared}, {})

        message = str(exc.value)
        assert f"is a `{type(declared).__name__}` field" in message
        assert _value_object_advice("Holder", "link") in message


class TestAProcessManager:
    def test_aggregate_gets_the_identifier_advice(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Fulfillment(BaseProcessManager):
                order: Order | None = None

        message = str(exc.value)
        assert "`order`" in message
        assert "`Order`" in message
        assert "identifier" in message

    def test_entity_gets_the_value_object_advice(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Fulfillment(BaseProcessManager):
                item: Item | None = None

        message = str(exc.value)
        assert "`Fulfillment`" in message
        assert "the entity `Item`" in message
        assert _value_object_advice("Fulfillment", "item") in message

    @pytest.mark.parametrize(
        "declared",
        [List(content_type=Item), HasMany(Item)],
        ids=["list", "has-many"],
    )
    def test_field_function_of_entities(self, declared):
        with pytest.raises(IncorrectUsageError) as exc:
            type(
                "Fulfillment",
                (BaseProcessManager,),
                {"__module__": __name__, "items": declared},
            )

        message = str(exc.value)
        assert "`Fulfillment`" in message
        assert "`items`" in message
        assert "`Item`" in message
        assert _value_object_advice("Fulfillment", "items") in message

    def test_aggregate_beside_a_value_object_field(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Fulfillment(BaseProcessManager):
                order: Order | None = ValueObject(Address)

        assert "the aggregate `Order`" in str(exc.value)
        assert "identifier" in str(exc.value)

    def test_list_function_as_the_annotation(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Fulfillment(BaseProcessManager):
                items: List(content_type=Item)

        assert "`items`" in str(exc.value)
        assert _value_object_advice("Fulfillment", "items") in str(exc.value)

    def test_quoted_reference_gets_the_identifier_advice(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Fulfillment(BaseProcessManager):
                order = Reference("Order")

        assert "`order`" in str(exc.value)
        assert "identifier" in str(exc.value)

    def test_reference_as_the_annotation_gets_the_identifier_advice(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Fulfillment(BaseProcessManager):
                order: Reference(Order)

        assert "`order`" in str(exc.value)
        assert "identifier" in str(exc.value)

    def test_has_many_as_the_annotation_gets_the_value_object_advice(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Fulfillment(BaseProcessManager):
                items: HasMany(Item)

        assert _value_object_advice("Fulfillment", "items") in str(exc.value)

    @pytest.mark.parametrize("declared", [HasMany("Item"), HasOne("Item")])
    def test_quoted_association_gets_the_value_object_advice(self, declared):
        with pytest.raises(IncorrectUsageError) as exc:
            type(
                "Fulfillment",
                (BaseProcessManager,),
                {"__module__": __name__, "items": declared},
            )

        assert "`items`" in str(exc.value)
        assert _value_object_advice("Fulfillment", "items") in str(exc.value)


class TestLegalForms:
    def test_event_holds_a_value_object(self):
        class AddressChanged(BaseEvent):
            address: Address | None = None
            addresses: list[Address] = field(default_factory=list)

        assert {"address", "addresses"} <= set(declared_fields(AddressChanged))

    def test_class_variable_names_another_aggregate(self):
        class Shipment(BaseAggregate):
            target_type: ClassVar[type[Customer]] = Customer

        assert Shipment.target_type is Customer
        assert "target_type" not in declared_fields(Shipment)

    def test_aggregate_holds_a_list_of_child_entities(self, test_domain):
        @test_domain.aggregate
        class Basket(BaseAggregate):
            items: list["BasketItem"] = field(default_factory=list)

        @test_domain.entity(part_of=Basket)
        class BasketItem(BaseEntity):
            sku: str | None = None

        test_domain.init(traverse=False)

        assert isinstance(declared_fields(Basket)["items"], HasMany)

    def test_child_reference_to_its_root_under_has_many(self, test_domain):
        @test_domain.aggregate
        class Basket(BaseAggregate):
            items = HasMany("BasketItem")

        @test_domain.entity(part_of=Basket)
        class BasketItem(BaseEntity):
            basket = Reference("Basket")

        test_domain.init(traverse=False)

        assert isinstance(declared_fields(BasketItem)["basket"], Reference)

    def test_aggregate_reference_to_another_root_passes_init(self, test_domain):
        @test_domain.aggregate
        class Invoice(BaseAggregate):
            customer = Reference(Customer)

        test_domain.register(Customer)
        test_domain.init(traverse=False)

        assert isinstance(declared_fields(Invoice)["customer"], Reference)

    def test_old_has_many_to_an_aggregate_keeps_its_init_refusal(self, test_domain):
        @test_domain.aggregate
        class Shipment(BaseAggregate):
            customers = HasMany(Customer)

        test_domain.register(Customer)
        with pytest.raises(IncorrectUsageError, match="is not linked to an Entity"):
            test_domain.init(traverse=False)

    def test_fact_event_holds_value_objects(self, test_domain):
        @test_domain.aggregate(fact_events=True)
        class Cart(BaseAggregate):
            lines: list["CartLine"] = field(default_factory=list)
            coupon: "CartCoupon | None" = None

        @test_domain.entity(part_of=Cart)
        class CartLine(BaseEntity):
            sku: str | None = None

        @test_domain.entity(part_of=Cart)
        class CartCoupon(BaseEntity):
            code: str | None = None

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

    def test_value_object_from_entity_on_a_command(self):
        class AddItem(BaseCommand):
            item = ValueObjectFromEntity(Item)

        assert "item" in declared_fields(AddItem)


def _classes_in(annotation) -> list:
    args = getattr(annotation, "__args__", ())
    found = [annotation] if isinstance(annotation, type) else []
    return found + [cls for arg in args for cls in _classes_in(arg)]


class TestQuotedNamesAtInit:
    def test_event_names_a_registered_entity(self, test_domain):
        @test_domain.event(part_of=Order)
        class ItemAdded(BaseEvent):
            item: "Thing"

        @test_domain.entity(part_of=Order)
        class Thing(BaseEntity):
            sku: str | None = None

        test_domain.register(Order)
        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        message = str(exc.value)
        assert "`ItemAdded`" in message
        assert "`item`" in message
        assert _value_object_advice("ItemAdded", "item") in message

    def test_name_pydantic_resolved_from_the_defining_function(self, test_domain):
        class Thing(BaseEntity):
            sku: str | None = None

        @test_domain.event(part_of=Order)
        class ItemAdded(BaseEvent):
            item: "Thing | None" = None

        test_domain.register(Thing, part_of=Order)
        test_domain.register(Order)
        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert _value_object_advice("ItemAdded", "item") in str(exc.value)

    def test_aggregate_names_a_registered_aggregate(self, test_domain):
        @test_domain.aggregate
        class Shipment(BaseAggregate):
            other: "Buyer | None" = None

        @test_domain.aggregate
        class Buyer(BaseAggregate):
            name: str | None = None

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        message = str(exc.value)
        assert "`other`" in message
        assert "`Buyer`" in message
        assert "identifier" in message

    def test_list_function_names_a_registered_entity(self, test_domain):
        @test_domain.event(part_of=Order)
        class ItemsAdded(BaseEvent):
            items = List(content_type="Thing")

        @test_domain.entity(part_of=Order)
        class Thing(BaseEntity):
            sku: str | None = None

        test_domain.register(Order)
        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert _value_object_advice("ItemsAdded", "items") in str(exc.value)

    def test_list_annotation_names_a_registered_entity(self, test_domain):
        @test_domain.event(part_of=Order)
        class ItemsAdded(BaseEvent):
            items: List(content_type="Thing")

        @test_domain.entity(part_of=Order)
        class Thing(BaseEntity):
            sku: str | None = None

        test_domain.register(Order)
        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert _value_object_advice("ItemsAdded", "items") in str(exc.value)

    def test_value_object_names_a_registered_entity(self, test_domain):
        @test_domain.value_object
        class Holder(BaseValueObject):
            item: "Thing | None" = None

        @test_domain.entity(part_of=Order)
        class Thing(BaseEntity):
            sku: str | None = None

        test_domain.register(Order)
        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert _value_object_advice("Holder", "item") in str(exc.value)

    def test_value_object_names_an_entity_beside_an_unknown_name(self, test_domain):
        @test_domain.value_object
        class Holder(BaseValueObject):
            item: "Thing | Unknown | None" = None  # noqa: F821 - the name under test

        @test_domain.entity(part_of=Order)
        class Thing(BaseEntity):
            sku: str | None = None

        test_domain.register(Order)
        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "the entity `Thing`" in str(exc.value)
        assert _value_object_advice("Holder", "item") in str(exc.value)

    def test_process_manager_names_a_registered_entity(self, test_domain):
        @test_domain.process_manager(stream_categories=["fulfillment"])
        class Fulfillment(BaseProcessManager):
            item: "Thing | None" = None

        @test_domain.entity(part_of=Order)
        class Thing(BaseEntity):
            sku: str | None = None

        test_domain.register(Order)
        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "A process manager holds no entity" in str(exc.value)
        assert _value_object_advice("Fulfillment", "item") in str(exc.value)

    def test_process_manager_names_a_registered_aggregate(self, test_domain):
        @test_domain.process_manager(stream_categories=["fulfillment"])
        class Fulfillment(BaseProcessManager):
            buyer: "Buyer | None" = None

        @test_domain.aggregate
        class Buyer(BaseAggregate):
            name: str | None = None

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "the aggregate `Buyer`" in str(exc.value)
        assert "identifier" in str(exc.value)

    def test_process_manager_list_function_names_a_registered_entity(self, test_domain):
        @test_domain.process_manager(stream_categories=["fulfillment"])
        class Fulfillment(BaseProcessManager):
            items = List(content_type="Thing")

        @test_domain.entity(part_of=Order)
        class Thing(BaseEntity):
            sku: str | None = None

        test_domain.register(Order)
        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert _value_object_advice("Fulfillment", "items") in str(exc.value)

    def test_projection_names_a_registered_entity(self, test_domain):
        @test_domain.projection
        class Board(BaseProjection):
            id = Identifier(identifier=True)
            item: "Thing | None" = None

        @test_domain.entity(part_of=Order)
        class Thing(BaseEntity):
            sku: str | None = None

        test_domain.register(Order)
        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "A projection holds no entity" in str(exc.value)
        assert _value_object_advice("Board", "item") in str(exc.value)

    def test_query_names_a_registered_aggregate(self, test_domain):
        @test_domain.projection
        class Board(BaseProjection):
            id = Identifier(identifier=True)

        @test_domain.query(part_of=Board)
        class FindBoard(BaseQuery):
            buyer: "Buyer | None" = None

        @test_domain.aggregate
        class Buyer(BaseAggregate):
            name: str | None = None

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "A query holds no entity" in str(exc.value)
        assert _value_object_advice("FindBoard", "buyer") in str(exc.value)

    def test_value_object_names_a_registered_value_object(self, test_domain):
        @test_domain.value_object
        class Holder(BaseValueObject):
            label: "Label | None" = None

        @test_domain.value_object
        class Label(BaseValueObject):
            text: str | None = None

        test_domain.init(traverse=False)

        assert Holder(label=Label(text="fragile")).label.text == "fragile"

    def test_deferred_field_call_names_a_registered_aggregate(self, test_domain):
        @test_domain.event(part_of=Order)
        class Placed(BaseEvent):
            buyer: "Buyer | None" = field(default=None)

        @test_domain.aggregate
        class Buyer(BaseAggregate):
            name: str | None = None

        test_domain.register(Order)
        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "the aggregate `Buyer`" in str(exc.value)
        assert _value_object_advice("Placed", "buyer") in str(exc.value)

    def test_child_entity_still_builds_at_init(self, test_domain):
        @test_domain.aggregate
        class Basket(BaseAggregate):
            item: "BasketItem | None" = None

        @test_domain.entity(part_of=Basket)
        class BasketItem(BaseEntity):
            sku: str | None = None

        test_domain.init(traverse=False)

        assert isinstance(declared_fields(Basket)["item"], Association)


def _beside(annotation) -> dict:
    """Return the arguments of ``_declare`` for ``item`` with ``annotation`` beside a value object field."""
    return {
        "annotations": {"item": annotation},
        "namespace": {"item": ValueObject(Address)},
    }


class TestQuotedNamesBesideAValueObjectField:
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
        [BaseAggregate, BaseEntity, BaseProcessManager],
        ids=lambda b: b.__name__,
    )
    def test_aggregate_gets_the_identifier_advice(self, base):
        with pytest.raises(IncorrectUsageError) as exc:

            class Shipment(base):
                customer: "Customer | None" = ValueObject(Address)

        assert "the aggregate `Customer`" in str(exc.value)
        assert "identifier" in str(exc.value)

    def test_plain_class_under_a_decorator(self, test_domain):
        with pytest.raises(IncorrectUsageError, match="the entity `Item`"):

            @test_domain.event(part_of=Order)
            class Shipped:
                item: "Item | None" = ValueObject(Address)

    def test_event_names_an_entity_declared_later(self, test_domain):
        @test_domain.event(part_of=Order)
        class Shipped:
            thing: "Thing | None" = ValueObject(Address)

        @test_domain.entity(part_of=Order)
        class Thing:
            label: str | None = None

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
            " Buyer | None",
            Optional["Buyer"],  # noqa: F821 - the name under test
            list["Buyer"],  # noqa: F821 - the name under test
            "Buyer | Unknown | None",
            "Address | Buyer | Unknown | None",
            "'Buyer' | None",
            "LaterNames",
            "LaterNames | Unknown",
            Optional["LaterNames"],
        ],
        ids=[
            "optional",
            "bare",
            "leading-space",
            "typing-optional",
            "list",
            "beside-an-unknown-name",
            "after-a-value-object",
            "quoted-union-member",
            "alias-of-a-quoted-name",
            "alias-beside-an-unknown-name",
            "quoted-alias",
        ],
    )
    @pytest.mark.parametrize("kind", [*DATA_BASES, "aggregate", "entity"])
    def test_each_kind_names_an_aggregate_declared_later(
        self, test_domain, kind, annotation
    ):
        holder = _declare_any(kind, annotation)
        _register(test_domain, kind, holder)

        @test_domain.aggregate
        class Buyer(BaseAggregate):
            name: str | None = None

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

    @pytest.mark.parametrize("base", [BaseAggregate, BaseProjection])
    def test_only_the_first_of_two_fields_names_a_refused_class(
        self, test_domain, base
    ):
        class Holder(base):
            id = Identifier(identifier=True)
            first: "Buyer | None" = ValueObject(Address)
            second: "Unknown | None" = ValueObject(Address)  # noqa: F821 - the name under test

        test_domain.register(Holder)

        @test_domain.aggregate
        class Buyer(BaseAggregate):
            name: str | None = None

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "Field `first` of `Holder` names the aggregate `Buyer`" in str(exc.value)

    def test_field_of_an_unregistered_base_names_the_base(self, test_domain):
        class Movement(BaseEvent):
            thing: "Thing | None" = ValueObject(Address)

        @test_domain.event(part_of=Order)
        class Shipped(Movement):
            note: str | None = None

        @test_domain.entity(part_of=Order)
        class Thing(BaseEntity):
            label: str | None = None

        test_domain.register(Order)
        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "Field `thing` of `Movement` names the entity `Thing`" in str(exc.value)

    @pytest.mark.parametrize(
        "annotation",
        [
            "Address | None",
            "Unknown | None",
            "not an expr!",
            Optional["5"],
            "UNHASHABLE | None",
            "ClassVar[Buyer | None]",
            " ClassVar[Buyer | None]",
            "Constant[Buyer | None]",
            "Constant['Buyer']",
            "Constant[Buyer | Unknown]",
            "'ClassVar[Buyer | Unknown]'",
            "Choice['Buyer'] | Unknown",
            "Noted[Address, 'Buyer'] | Unknown",
            "Buyer.Kind | None",
            "Buyer.Kind | Unknown",
            "Buyer.Missing | None",
            Optional["RaisingOr()"],
            "\ud800",
        ],
        ids=[
            "value-object",
            "unknown",
            "not-an-expression",
            "a-number",
            "unhashable-value",
            "class-variable",
            "class-variable-after-a-space",
            "class-variable-alias",
            "class-variable-alias-of-a-quoted-name",
            "class-variable-alias-beside-an-unknown-name",
            "quoted-class-variable-beside-an-unknown-name",
            "literal-alias-beside-an-unknown-name",
            "annotated-alias-beside-an-unknown-name",
            "class-nested-in-an-aggregate",
            "nested-class-beside-an-unknown-name",
            "missing-nested-class",
            "operator-that-raises",
            "lone-surrogate",
        ],
    )
    @pytest.mark.parametrize("kind", [*DATA_BASES, "aggregate", "entity"])
    def test_annotation_that_names_no_refused_class(
        self, test_domain, kind, annotation
    ):
        holder = _declare_any(kind, annotation)
        _register(test_domain, kind, holder)

        @test_domain.aggregate
        class Buyer(BaseAggregate):
            class Kind(Enum):
                RETAIL = "retail"

            name: str | None = None

        test_domain.init(traverse=False)

        held = holder(id="1", item=Address(street="Main"))
        assert held.item == Address(street="Main")

    @pytest.mark.parametrize("kind", [*DATA_BASES, "aggregate", "entity"])
    def test_name_that_two_aggregates_share(self, test_domain, kind):
        holder = _declare_any(kind, "Buyer | None")
        _register(test_domain, kind, holder)
        for module in ("retail", "wholesale"):
            test_domain.register(_buyer(BaseAggregate, module))

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "Field `item` of `Holder` names the aggregate `Buyer`" in str(exc.value)

    @pytest.mark.parametrize("kind", list(DATA_BASES))
    def test_name_that_an_entity_and_an_aggregate_share(self, test_domain, kind):
        holder = _declare_any(kind, "Buyer | None")
        _register(test_domain, kind, holder)
        _register_buyer_entity_and_aggregate(test_domain)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "Field `item` of `Holder` names the entity `Buyer`" in str(exc.value)

    @pytest.mark.parametrize("kind", ["aggregate", "entity"])
    def test_shared_name_passes_where_the_element_can_hold_the_entity(
        self, test_domain, kind
    ):
        holder = _declare_any(kind, "Buyer | None")
        _register(test_domain, kind, holder)
        _register_buyer_entity_and_aggregate(test_domain)

        test_domain.init(traverse=False)

        assert isinstance(declared_fields(holder)["item"], ValueObject)

    def test_process_manager_names_an_aggregate_declared_later(self, test_domain):
        @test_domain.process_manager(stream_categories=["fulfillment"])
        class Fulfillment(BaseProcessManager):
            buyer: "Buyer | None" = ValueObject(Address)

        @test_domain.aggregate
        class Buyer(BaseAggregate):
            name: str | None = None

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "the aggregate `Buyer`" in str(exc.value)
        assert "identifier" in str(exc.value)

    def test_value_object_declared_later(self, test_domain):
        @test_domain.command(part_of=Order)
        class Ship(BaseCommand):
            place: "Place | None" = ValueObject("Place", required=True)

        @test_domain.value_object
        class Place(BaseValueObject):
            street: str | None = None

        test_domain.register(Order)
        test_domain.init(traverse=False)

        assert Ship(place=Place(street="Main")).place.street == "Main"

    def test_entity_names_its_aggregate_beside_a_reference(self, test_domain):
        @test_domain.entity(part_of=Order)
        class OrderNote(BaseEntity):
            order: "Order | None" = Reference("Order")

        test_domain.register(Order)
        test_domain.init(traverse=False)

        assert isinstance(declared_fields(OrderNote)["order"], Reference)

    def test_aggregate_names_a_child_entity_declared_later(self, test_domain):
        @test_domain.aggregate
        class Basket(BaseAggregate):
            item: "BasketItem | None" = ValueObject(Address)

        @test_domain.entity(part_of=Basket)
        class BasketItem(BaseEntity):
            sku: str | None = None

        test_domain.init(traverse=False)

        assert isinstance(declared_fields(Basket)["item"], ValueObject)


class TestBindingsOfAQuotedNameBesideAValueObjectField:
    def test_value_object_nested_in_the_aggregate(self, test_domain):
        @test_domain.aggregate
        class Shop(BaseAggregate):
            @test_domain.value_object
            class Place(BaseValueObject):
                street: str | None = None

            place: "Shop.Place | None" = ValueObject(Place)

        test_domain.init(traverse=False)

        shop = Shop(place=Shop.Place(street="Main"))
        assert shop.place.street == "Main"

    def test_entity_nested_in_a_later_aggregate(self, test_domain):
        @test_domain.event(part_of=Order)
        class Shipped(BaseEvent):
            thing: "Shop.Thing | Unknown | None" = ValueObject(Address)  # noqa: F821 - the name under test

        @test_domain.aggregate
        class Shop(BaseAggregate):
            class Thing(BaseEntity):
                label: str | None = None

        test_domain.register(Order)
        test_domain.register(Shop.Thing, part_of=Shop)
        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "Field `thing` of `Shipped` names the entity `Thing`" in str(exc.value)

    def test_class_body_binding_at_class_creation(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class Shipped(BaseEvent):
                Local = Item
                thing: "Local | None" = ValueObject(Address)

        assert "Field `thing` of `Shipped` names the entity `Item`" in str(exc.value)

    def test_class_body_binding_at_init(self, test_domain):
        @test_domain.event(part_of=Order)
        class Shipped(BaseEvent):
            Buyer = Address
            thing: "Buyer | Unknown | None" = ValueObject(Address)  # noqa: F821 - the name under test

        test_domain.register(Order)
        test_domain.register(_buyer(BaseAggregate, "retail"))
        test_domain.init(traverse=False)

        assert Shipped(thing=Address(street="Main")).thing.street == "Main"

    def test_field_with_the_name_of_the_class(self, test_domain):
        @test_domain.event(part_of=Order)
        class Shipped(BaseEvent):
            Buyer: "Buyer | None" = ValueObject(Address)

        test_domain.register(Order)
        test_domain.register(_buyer(BaseAggregate, "retail"))
        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "Field `Buyer` of `Shipped` names the aggregate `Buyer`" in str(
            exc.value
        )

    @pytest.fixture
    def shipped(self, test_domain, monkeypatch):
        """Return an event that names ``Renamed``, which its module binds to the entity ``Item`` after the event."""
        module = ModuleType("shop_with_a_later_class")
        monkeypatch.setitem(sys.modules, module.__name__, module)
        event = type(
            "Shipped",
            (BaseEvent,),
            {
                "__module__": module.__name__,
                "__annotations__": {"thing": "Renamed | None"},
                "thing": ValueObject(Address),
            },
        )
        module.Renamed = Item
        test_domain.register(Order)
        test_domain.register(event, part_of=Order)
        return event

    def test_module_binding_made_after_the_class(self, test_domain, shipped):
        test_domain.register(Item, part_of=Order)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "Field `thing` of `Shipped` names the entity `Item`" in str(exc.value)

    def test_later_class_that_is_not_registered_passes(self, test_domain, shipped):
        test_domain.init(traverse=False)

        assert shipped(thing=Address(street="Main")).thing.street == "Main"

    def test_process_manager_refuses_a_later_class_that_is_not_registered(
        self, test_domain, monkeypatch
    ):
        module = ModuleType("fulfillment_with_a_later_class")
        monkeypatch.setitem(sys.modules, module.__name__, module)
        fulfillment = type(
            "Fulfillment",
            (BaseProcessManager,),
            {
                "__module__": module.__name__,
                "__annotations__": {"thing": "Renamed | None"},
                "thing": ValueObject(Address),
            },
        )
        module.Renamed = Item
        test_domain.register(fulfillment, stream_categories=["fulfillment"])

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "Field `thing` of `Fulfillment` names the entity `Item`" in str(
            exc.value
        )

    @pytest.mark.parametrize("name", ["Thing", "Warning"])
    def test_another_binding_wins_over_a_registered_entity(self, test_domain, name):
        """``Thing`` is a registered value object too, and ``Warning`` is a builtin."""
        holder = _declare_any("command", f"{name} | Unknown | None")
        _register(test_domain, "command", holder)
        test_domain.register(
            type(name, (BaseEntity,), {"__module__": "retail", "label": String()}),
            part_of=Order,
        )
        if name == "Thing":
            test_domain.register(
                type(
                    name,
                    (BaseValueObject,),
                    {"__module__": "wholesale", "label": String()},
                )
            )

        test_domain.init(traverse=False)

        held = holder(id="1", item=Address(street="Main"))
        assert held.item == Address(street="Main")


# A module value that has no hash.
UNHASHABLE: dict = {}

# An alias of a name that no class in this module has.
LaterNames = Optional["Buyer"]  # noqa: F821 - the name under test

Constant = ClassVar
Choice = Literal
Noted = Annotated


class RaisingOr:
    def __or__(self, other):
        raise ValueError("no union")


def _declare_any(kind: str, annotation) -> type:
    """Create ``Holder`` of ``kind`` with an ``id`` and ``item``, a value object field with ``annotation`` beside it."""
    bases = {
        "aggregate": BaseAggregate,
        "entity": BaseEntity,
    }
    base = bases[kind] if kind in bases else DATA_BASES[kind][0]
    is_identified = kind in ("aggregate", "entity", "projection")
    return type(
        "Holder",
        (base,),
        {
            "__module__": __name__,
            "__annotations__": {"item": annotation},
            "id": Identifier(identifier=True) if is_identified else Identifier(),
            "item": ValueObject(Address),
        },
    )


def _buyer(base: type, module: str) -> type:
    return type("Buyer", (base,), {"__module__": module, "name": String()})


def _register_buyer_entity_and_aggregate(domain) -> None:
    @domain.aggregate
    class Store(BaseAggregate):
        name: str | None = None

    domain.register(_buyer(BaseEntity, "retail"), part_of=Store)
    domain.register(_buyer(BaseAggregate, "wholesale"))


def _register(domain, kind: str, holder: type) -> None:
    options: dict = {}
    if kind in ("command", "event", "entity"):
        domain.register(Order)
        options["part_of"] = Order
    elif kind == "query":

        @domain.projection
        class Board(BaseProjection):
            id = Identifier(identifier=True)

        options["part_of"] = Board
    domain.register(holder, **options)


def test_string_field_is_unaffected():
    class Renamed(BaseEvent):
        name = String()

    assert "name" in declared_fields(Renamed)
