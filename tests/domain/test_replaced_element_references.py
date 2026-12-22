"""A class that a later class of the same name replaces leaves no reference.

``init()`` drops the string references of a replaced class, and raises when an
aggregate or entity names a replaced entity as a class.
"""

import gc
import logging
from collections import defaultdict

import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.database_model import BaseDatabaseModel
from protean.core.projection import BaseProjection
from protean.core.value_object import BaseValueObject
from protean.domain import _forget_pending_resolutions
from protean.exceptions import ConfigurationError, NotSupportedError, ValidationError
from protean.fields import HasMany, Identifier, List, String, ValueObject
from protean.utils import fqn
from tests.domain import test_folder_assignment as folder_assignment

_records = folder_assignment._records
# The class statements need a package tree that a domain claims at ``init()``.
trees = folder_assignment.trees
no_other_claims = folder_assignment.no_other_claims


def _init_without_collection(domain, **kwargs) -> None:
    # With collection off, the replaced class stays alive as it does between
    # two collections.
    gc.disable()
    try:
        domain.init(**kwargs)
    finally:
        gc.enable()


@pytest.mark.no_test_domain
class TestClassStatements:
    def test_the_registry_holds_the_replacing_classes(self, trees):
        trees.copy("replaced_refs")
        shop = trees.domain("fa_shop", "Shop")

        _init_without_collection(shop)

        order = trees.module("fa_shop.order")
        assert _records(shop) == {order.Order, order.LineItem}

    def test_the_replacing_aggregate_holds_the_replacing_entity(self, trees):
        trees.copy("replaced_refs")
        shop = trees.domain("fa_shop", "Shop")

        _init_without_collection(shop)

        order = trees.module("fa_shop.order")
        with shop.domain_context():
            placed = order.Order(items=[order.LineItem(sku="A1")])
        assert [item.sku for item in placed.items] == ["A1"]

    def test_init_after_collection_holds_the_replacing_classes(self, trees):
        trees.copy("replaced_refs")
        shop = trees.domain("fa_shop", "Shop")
        gc.collect()

        shop.init()

        order = trees.module("fa_shop.order")
        assert _records(shop) == {order.Order, order.LineItem}

    def test_each_replacement_logs_one_warning(self, trees, caplog):
        caplog.set_level(logging.WARNING, logger="protean.domain.registry")
        trees.copy("replaced_refs")
        shop = trees.domain("fa_shop", "Shop")

        _init_without_collection(shop)

        messages = [
            r.getMessage()
            for r in caplog.records
            if r.name == "protean.domain.registry"
        ]
        assert [m for m in messages if "Replacing Element" in m] == [
            (
                "Replacing Element `fa_shop.order.Order` in the registry "
                "with a different class object"
            ),
            (
                "Replacing Element `fa_shop.order.LineItem` in the registry "
                "with a different class object"
            ),
        ]

    def test_a_reference_only_the_replaced_class_made_is_not_checked(self, trees):
        trees.copy("replaced_gone")
        shop = trees.domain("fa_shop", "Shop")

        _init_without_collection(shop)

        assert _records(shop) == {trees.module("fa_shop.order").Order}


def _register_replaced_pair(domain) -> tuple[type, type]:
    @domain.aggregate
    class Order:
        items = HasMany("LineItem")

    @domain.entity(part_of="Order")
    class LineItem:
        sku = String()

    first_order, first_item = Order, LineItem

    @domain.aggregate
    class Order:
        items = HasMany("LineItem")

    @domain.entity(part_of=Order)
    class LineItem:
        sku = String()

    assert (first_order, first_item) != (Order, LineItem)
    return Order, LineItem


class TestDecoratedClasses:
    def test_the_registry_holds_the_replacing_classes(self, test_domain):
        order_cls, item_cls = _register_replaced_pair(test_domain)

        test_domain.init(traverse=False)

        assert test_domain.registry.aggregates[fqn(order_cls)].cls is order_cls
        assert test_domain.registry.entities[fqn(item_cls)].cls is item_cls

    def test_the_replacing_aggregate_holds_the_replacing_entity(self, test_domain):
        order_cls, item_cls = _register_replaced_pair(test_domain)

        test_domain.init(traverse=False)

        placed = order_cls(items=[item_cls(sku="A1")])
        assert [item.sku for item in placed.items] == ["A1"]

    def test_the_replacing_aggregate_refuses_the_replaced_entity(self, test_domain):
        @test_domain.entity(part_of="Order")
        class LineItem:
            sku = String()

        first_item = LineItem
        order_cls, item_cls = _register_replaced_pair(test_domain)
        assert item_cls is not first_item

        test_domain.init(traverse=False)

        with pytest.raises(ValidationError) as exc:
            order_cls(items=[first_item(sku="A1")])
        assert exc.value.messages == {
            "_entity": ["Value assigned to 'items' is not of type 'LineItem'"]
        }

    def test_each_replacement_logs_one_warning(self, test_domain, caplog):
        caplog.set_level(logging.WARNING, logger="protean.domain.registry")
        order_cls, item_cls = _register_replaced_pair(test_domain)

        test_domain.init(traverse=False)

        assert [
            r.getMessage()
            for r in caplog.records
            if r.name == "protean.domain.registry"
            and "Replacing Element" in r.getMessage()
        ] == [
            (
                f"Replacing Element `{fqn(order_cls)}` in the registry "
                "with a different class object"
            ),
            (
                f"Replacing Element `{fqn(item_cls)}` in the registry "
                "with a different class object"
            ),
        ]

    def test_init_after_collection_holds_the_replacing_entity(self, test_domain):
        order_cls, item_cls = _register_replaced_pair(test_domain)
        gc.collect()

        test_domain.init(traverse=False)

        placed = order_cls(items=[item_cls(sku="A1")])
        assert [item.sku for item in placed.items] == ["A1"]

    def test_a_value_object_only_the_replaced_class_named_is_not_checked(
        self, test_domain
    ):
        @test_domain.aggregate
        class Order:
            address = ValueObject("Missing")

        @test_domain.aggregate
        class Order:  # noqa: F811
            name = String()

        test_domain.init(traverse=False)

        assert test_domain.registry.aggregates[fqn(Order)].cls is Order

    def test_a_part_of_only_the_replaced_class_named_is_not_checked(self, test_domain):
        @test_domain.aggregate
        class Order:
            name = String()

        @test_domain.entity(part_of="Missing")
        class LineItem:
            sku = String()

        @test_domain.entity(part_of=Order)
        class LineItem:  # noqa: F811
            sku = String()

        test_domain.init(traverse=False)

        assert test_domain.registry.entities[fqn(LineItem)].cls is LineItem


class TestUnresolvedReferences:
    def test_a_class_nothing_replaced_still_raises(self, test_domain):
        @test_domain.aggregate
        class Order:
            gone = HasMany("Removed")

        with pytest.raises(ConfigurationError) as exc:
            test_domain.init(traverse=False)

        assert "`Order.gone` references `Removed`" in str(exc.value)

    def test_the_replacing_class_s_own_reference_still_raises(self, test_domain):
        @test_domain.aggregate
        class Order:
            gone = HasMany("Removed")

        @test_domain.aggregate
        class Order:  # noqa: F811
            gone = HasMany("Removed")

        with pytest.raises(ConfigurationError) as exc:
            test_domain.init(traverse=False)

        message = str(exc.value)
        assert message.count("`Order.gone` references `Removed`") == 1


class TestForgetPendingResolutions:
    @pytest.mark.parametrize(
        "resolution_type",
        ["ValueObjectName", "ValueObjectAnnotation", "ElementAnnotation"],
    )
    def test_an_entry_the_resolver_recorded_is_forgotten(self, resolution_type):
        class Replaced:
            pass

        class Kept:
            pass

        pending = defaultdict(list)
        pending["Missing"].append((resolution_type, ("address", Replaced)))
        pending["Missing"].append((resolution_type, ("address", Kept)))
        pending["Other"].append(("ProjectionCls", Replaced))

        _forget_pending_resolutions(pending, Replaced)

        assert dict(pending) == {"Missing": [(resolution_type, ("address", Kept))]}

    def test_an_unknown_entry_raises(self):
        pending = defaultdict(list)
        pending["Missing"].append(("Unknown", object))

        with pytest.raises(NotSupportedError):
            _forget_pending_resolutions(pending, object)


class TestOtherEntryTypes:
    def test_a_list_of_value_objects_only_the_replaced_class_named(self, test_domain):
        @test_domain.aggregate
        class Order:
            addresses = List(content_type=ValueObject("Missing"))

        @test_domain.aggregate
        class Order:  # noqa: F811
            name = String()

        test_domain.init(traverse=False)

        assert test_domain.registry.aggregates[fqn(Order)].cls is Order

    @pytest.mark.parametrize(
        "element, records", [("query", "queries"), ("query_handler", "query_handlers")]
    )
    def test_a_part_of_only_the_replaced_reader_named(
        self, test_domain, element, records
    ):
        @test_domain.projection
        class Board(BaseProjection):
            id = Identifier(identifier=True)

        register = getattr(test_domain, element)

        @register(part_of="Missing")
        class Reader:
            pass

        @register(part_of=Board)
        class Reader:  # noqa: F811
            pass

        test_domain.init(traverse=False)

        held = getattr(test_domain.registry, records)
        assert held[fqn(Reader)].cls is Reader

    def test_an_annotation_a_failed_init_recorded(self, test_domain):
        @test_domain.aggregate
        class Order(BaseAggregate):
            note: "Ghost | None" = None  # noqa: F821

        with pytest.raises(ConfigurationError):
            test_domain.init(traverse=False)

        @test_domain.aggregate
        class Order(BaseAggregate):  # noqa: F811
            note: str | None = None

        test_domain.init(traverse=False)

        assert test_domain.registry.aggregates[fqn(Order)].cls is Order

    def test_a_same_named_class_of_another_type_keeps_its_reference(self, test_domain):
        @test_domain.aggregate
        class Cart:
            name = String()

        @test_domain.entity(part_of=Cart)
        class Order:
            address = ValueObject("Addr")

        @test_domain.aggregate
        class Order:  # noqa: F811
            name = String()

        @test_domain.aggregate
        class Order:  # noqa: F811
            name = String()

        with pytest.raises(ConfigurationError) as exc:
            test_domain.init(traverse=False)

        assert "`Order.address` references `Addr` via ValueObject" in str(exc.value)


def _replaced_message(*details: str) -> str:
    return (
        "References to replaced classes in domain `Test`: "
        + "; ".join(details)
        + ". A later class of the same name replaced each named class."
    )


class TestReferencesToAReplacedClass:
    def test_a_field_that_names_the_replaced_class_raises(self, test_domain):
        @test_domain.entity(part_of="Order")
        class LineItem:
            sku = String()

        first_item = LineItem

        @test_domain.aggregate
        class Order:
            items = HasMany(first_item)

        @test_domain.entity(part_of=Order)
        class LineItem:
            sku = String()

        with pytest.raises(ConfigurationError) as exc:
            test_domain.init(traverse=False)

        assert exc.value.args[0] == {
            "element": _replaced_message(f"`Order.items` names `{fqn(first_item)}`")
        }
        assert test_domain.registry.entities[fqn(LineItem)].cls is LineItem

    def test_an_annotation_that_names_the_replaced_class_raises(self, test_domain):
        @test_domain.entity(part_of="Order")
        class LineItem:
            sku = String()

        first_item = LineItem

        @test_domain.aggregate
        class Order:
            items: list[first_item]

        @test_domain.entity(part_of=Order)
        class LineItem:
            sku = String()

        with pytest.raises(ConfigurationError) as exc:
            test_domain.init(traverse=False)

        assert exc.value.args[0] == {
            "element": _replaced_message(f"`Order.items` names `{fqn(first_item)}`")
        }

    def test_a_string_annotation_that_names_the_replaced_class_raises(
        self, test_domain, monkeypatch
    ):
        @test_domain.entity(part_of="Order")
        class LineItem:
            sku = String()

        @test_domain.aggregate
        class Order:
            items: "list[OriginalItem]"  # noqa: F821

        # The module binds the name after the class statement, and the
        # annotation resolves it from the module at ``init()``.
        monkeypatch.setitem(globals(), "OriginalItem", LineItem)
        first_item = LineItem

        @test_domain.entity(part_of=Order)
        class LineItem:
            sku = String()

        with pytest.raises(ConfigurationError) as exc:
            test_domain.init(traverse=False)

        assert exc.value.args[0] == {
            "element": _replaced_message(f"`Order.items` names `{fqn(first_item)}`")
        }

    def test_a_part_of_that_names_the_replaced_entity_raises(self, test_domain):
        @test_domain.aggregate
        class Order:
            items = HasMany("LineItem")

        @test_domain.entity(part_of="Order")
        class LineItem:
            sku = String()
            notes = HasMany("Note")

        first_item = LineItem

        @test_domain.entity(part_of=first_item)
        class Note:
            text = String()

        @test_domain.entity(part_of="Order")
        class LineItem:
            sku = String()

        with pytest.raises(ConfigurationError) as exc:
            test_domain.init(traverse=False)

        assert exc.value.args[0] == {
            "element": _replaced_message(
                f"`Note.part_of` names `{fqn(first_item)}`",
                f"`Note.line_item` names `{fqn(first_item)}`",
            )
        }


class TestReferencesThatKeepTheReplacedClass:
    def test_a_database_model_keeps_the_replaced_entity(self, test_domain):
        @test_domain.aggregate
        class Order:
            items = HasMany("LineItem")

        @test_domain.entity(part_of="Order")
        class LineItem:
            sku = String()

        first_item = LineItem

        @test_domain.database_model(part_of=first_item)
        class LineItemModel(BaseDatabaseModel):
            pass

        @test_domain.entity(part_of="Order")
        class LineItem:
            sku = String()

        test_domain.init(traverse=False)

        assert LineItemModel.meta_.part_of is first_item
        assert test_domain.registry.entities[fqn(LineItem)].cls is LineItem

    def test_a_value_object_annotation_keeps_the_replaced_class(self, test_domain):
        @test_domain.value_object
        class Address(BaseValueObject):
            city: str | None = None

        first_address = Address

        @test_domain.aggregate
        class Order(BaseAggregate):
            addresses: list[first_address] | None = None

        @test_domain.value_object
        class Address(BaseValueObject):
            city: str | None = None

        test_domain.init(traverse=False)

        assert Order(addresses=[first_address(city="Pune")]).addresses == [
            first_address(city="Pune")
        ]
        assert test_domain.registry.value_objects[fqn(Address)].cls is Address

    def test_an_option_keeps_the_replaced_aggregate(self, test_domain):
        @test_domain.aggregate
        class Order:
            name = String()

        first_order = Order

        @test_domain.event(part_of=first_order)
        class Placed:
            name = String()

        @test_domain.aggregate
        class Order:
            name = String()

        test_domain.init(traverse=False)

        assert Placed.meta_.part_of is first_order
        assert test_domain.registry.aggregates[fqn(Order)].cls is Order

    def test_a_list_option_keeps_the_replaced_aggregate(self, test_domain):
        @test_domain.aggregate
        class Order:
            name = String()

        first_order = Order

        @test_domain.projection
        class Summary(BaseProjection):
            id = Identifier(identifier=True)

        @test_domain.projector(projector_for=Summary, aggregates=[first_order])
        class SummaryProjector:
            pass

        @test_domain.aggregate
        class Order:
            name = String()

        test_domain.init(traverse=False)

        assert SummaryProjector.meta_.aggregates == [first_order]
        assert test_domain.registry.aggregates[fqn(Order)].cls is Order


class TestReplacementAfterInit:
    def test_a_replacement_after_init_raises_at_the_next_init(self, test_domain):
        @test_domain.aggregate
        class Order:
            items = HasMany("LineItem")

        @test_domain.entity(part_of="Order")
        class LineItem:
            sku = String()

        first_item = LineItem
        test_domain.init(traverse=False)

        @test_domain.entity(part_of="Order")
        class LineItem:
            sku = String()

        with pytest.raises(ConfigurationError) as exc:
            test_domain.init(traverse=False)

        assert exc.value.args[0] == {
            "element": _replaced_message(f"`Order.items` names `{fqn(first_item)}`")
        }

    def test_a_class_registered_again_is_no_longer_replaced(self, test_domain):
        @test_domain.entity(part_of="Order")
        class LineItem:
            sku = String()

        first_item = LineItem

        @test_domain.aggregate
        class Order:
            items = HasMany(first_item)

        @test_domain.entity(part_of=Order)
        class LineItem:
            sku = String()

        test_domain.register(first_item, part_of="Order")

        test_domain.init(traverse=False)

        assert test_domain.registry.entities[fqn(LineItem)].cls is first_item

    def test_a_replaced_aggregate_with_fact_events_passes_init(self, test_domain):
        @test_domain.aggregate(fact_events=True)
        class Order:
            name = String()

        test_domain.init(traverse=False)

        @test_domain.aggregate(fact_events=True)
        class Order:  # noqa: F811
            name = String()

        test_domain.init(traverse=False)

        assert test_domain.registry.aggregates[fqn(Order)].cls is Order
