"""A class that a later class of the same name replaces leaves no reference.

``init()`` drops the string references of a replaced class, and raises when an
aggregate or entity names a replaced entity as a class.
"""

import gc
import logging
from collections import defaultdict

import pytest

from protean import (
    Aggregate,
    DatabaseModel,
    Entity,
    Event,
    Projection,
    Projector,
    Query,
    QueryHandler,
    ValueObject,
)
from protean.domain import _forget_pending_resolutions
from protean.exceptions import ConfigurationError, NotSupportedError, ValidationError
from protean.fields import auto, field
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


def _register_pair(domain, part_of_by_name: bool) -> tuple[type, type]:
    """Register an ``Order`` and a ``LineItem``. Each call builds two new classes."""

    class Order(Aggregate):
        items: list["LineItem"] = field(default_factory=list)

    domain.register(Order)

    class LineItem(Entity, part_of="Order" if part_of_by_name else Order):
        sku: str | None = None

    domain.register(LineItem)
    return Order, LineItem


def _register_replaced_pair(domain) -> tuple[type, type]:
    first_pair = _register_pair(domain, part_of_by_name=True)
    pair = _register_pair(domain, part_of_by_name=False)
    assert first_pair != pair
    return pair


class TestReplacedClasses:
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
        _, first_item = _register_pair(test_domain, part_of_by_name=True)
        order_cls, item_cls = _register_pair(test_domain, part_of_by_name=False)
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
        class Order(Aggregate):
            address: "Missing | None" = None  # noqa: F821

        test_domain.register(Order)

        class Order(Aggregate):
            name: str | None = None

        test_domain.register(Order)

        test_domain.init(traverse=False)

        assert test_domain.registry.aggregates[fqn(Order)].cls is Order

    def test_a_part_of_only_the_replaced_class_named_is_not_checked(self, test_domain):
        class Order(Aggregate):
            name: str | None = None

        test_domain.register(Order)

        class LineItem(Entity, part_of="Missing"):
            sku: str | None = None

        test_domain.register(LineItem)

        class LineItem(Entity, part_of=Order):
            sku: str | None = None

        test_domain.register(LineItem)

        test_domain.init(traverse=False)

        assert test_domain.registry.entities[fqn(LineItem)].cls is LineItem


class TestUnresolvedReferences:
    def test_a_class_nothing_replaced_still_raises(self, test_domain):
        class Order(Aggregate):
            gone: list["Removed"] = field(default_factory=list)  # noqa: F821

        test_domain.register(Order)

        with pytest.raises(ConfigurationError) as exc:
            test_domain.init(traverse=False)

        assert (
            "`Order.gone` has a type annotation that names undefined `Removed`"
            in str(exc.value)
        )

    def test_the_replacing_class_s_own_reference_still_raises(self, test_domain):
        class Order(Aggregate):
            gone: list["Removed"] = field(default_factory=list)  # noqa: F821

        test_domain.register(Order)

        class Order(Aggregate):
            gone: list["Removed"] = field(default_factory=list)  # noqa: F821

        test_domain.register(Order)

        with pytest.raises(ConfigurationError) as exc:
            test_domain.init(traverse=False)

        message = str(exc.value)
        assert (
            message.count(
                "`Order.gone` has a type annotation that names undefined `Removed`"
            )
            == 1
        )


class TestForgetPendingResolutions:
    @pytest.mark.parametrize(
        "resolution_type",
        ["ValueObjectAnnotation", "ElementAnnotation"],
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
        class Order(Aggregate):
            addresses: "list[Missing]" = field(default_factory=list)  # noqa: F821

        test_domain.register(Order)

        class Order(Aggregate):
            name: str | None = None

        test_domain.register(Order)

        test_domain.init(traverse=False)

        assert test_domain.registry.aggregates[fqn(Order)].cls is Order

    @pytest.mark.parametrize(
        "base, records", [(Query, "queries"), (QueryHandler, "query_handlers")]
    )
    def test_a_part_of_only_the_replaced_reader_named(self, test_domain, base, records):
        class Board(Projection):
            id: str = auto(identifier=True)

        test_domain.register(Board)

        class Reader(base, part_of="Missing"):
            pass

        test_domain.register(Reader)

        class Reader(base, part_of=Board):
            pass

        test_domain.register(Reader)

        test_domain.init(traverse=False)

        held = getattr(test_domain.registry, records)
        assert held[fqn(Reader)].cls is Reader

    def test_an_annotation_a_failed_init_recorded(self, test_domain):
        class Order(Aggregate):
            note: "Ghost | None" = None  # noqa: F821

        test_domain.register(Order)

        with pytest.raises(ConfigurationError):
            test_domain.init(traverse=False)

        class Order(Aggregate):
            note: str | None = None

        test_domain.register(Order)

        test_domain.init(traverse=False)

        assert test_domain.registry.aggregates[fqn(Order)].cls is Order

    def test_a_same_named_class_of_another_type_keeps_its_reference(self, test_domain):
        class Cart(Aggregate):
            name: str | None = None

        test_domain.register(Cart)

        class Order(Entity, part_of=Cart):
            address: "Addr | None" = None  # noqa: F821

        test_domain.register(Order)

        class Order(Aggregate):
            name: str | None = None

        test_domain.register(Order)

        class Order(Aggregate):
            name: str | None = None

        test_domain.register(Order)

        with pytest.raises(ConfigurationError) as exc:
            test_domain.init(traverse=False)

        assert (
            "`Order.address` has a type annotation that names undefined `Addr`"
            in str(exc.value)
        )


def _replaced_message(*details: str) -> str:
    return (
        "References to replaced classes in domain `Test`: "
        + "; ".join(details)
        + ". A later class of the same name replaced each named class."
    )


class TestReferencesToAReplacedClass:
    def test_a_field_that_names_the_replaced_class_raises(self, test_domain):
        class LineItem(Entity, part_of="Order"):
            sku: str | None = None

        test_domain.register(LineItem)

        first_item = LineItem

        class Order(Aggregate):
            items: list[first_item] = field(default_factory=list)

        test_domain.register(Order)

        class LineItem(Entity, part_of=Order):
            sku: str | None = None

        test_domain.register(LineItem)

        with pytest.raises(ConfigurationError) as exc:
            test_domain.init(traverse=False)

        assert exc.value.args[0] == {
            "element": _replaced_message(f"`Order.items` names `{fqn(first_item)}`")
        }
        assert test_domain.registry.entities[fqn(LineItem)].cls is LineItem

    def test_an_annotation_that_names_the_replaced_class_raises(self, test_domain):
        class LineItem(Entity, part_of="Order"):
            sku: str | None = None

        test_domain.register(LineItem)

        first_item = LineItem

        class Order(Aggregate):
            items: list[first_item]

        test_domain.register(Order)

        class LineItem(Entity, part_of=Order):
            sku: str | None = None

        test_domain.register(LineItem)

        with pytest.raises(ConfigurationError) as exc:
            test_domain.init(traverse=False)

        assert exc.value.args[0] == {
            "element": _replaced_message(f"`Order.items` names `{fqn(first_item)}`")
        }

    def test_a_string_annotation_that_names_the_replaced_class_raises(
        self, test_domain, monkeypatch
    ):
        class LineItem(Entity, part_of="Order"):
            sku: str | None = None

        test_domain.register(LineItem)

        class Order(Aggregate):
            items: "list[OriginalItem]"  # noqa: F821

        test_domain.register(Order)

        # The module binds the name after the class statement, and the
        # annotation resolves it from the module at ``init()``.
        monkeypatch.setitem(globals(), "OriginalItem", LineItem)
        first_item = LineItem

        class LineItem(Entity, part_of=Order):
            sku: str | None = None

        test_domain.register(LineItem)

        with pytest.raises(ConfigurationError) as exc:
            test_domain.init(traverse=False)

        assert exc.value.args[0] == {
            "element": _replaced_message(f"`Order.items` names `{fqn(first_item)}`")
        }

    def test_a_part_of_that_names_the_replaced_entity_raises(self, test_domain):
        class Order(Aggregate):
            items: list["LineItem"] = field(default_factory=list)

        test_domain.register(Order)

        class LineItem(Entity, part_of="Order"):
            sku: str | None = None
            notes: list["Note"] = field(default_factory=list)

        test_domain.register(LineItem)

        first_item = LineItem

        class Note(Entity, part_of=first_item):
            text: str | None = None

        test_domain.register(Note)

        class LineItem(Entity, part_of="Order"):
            sku: str | None = None

        test_domain.register(LineItem)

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
        class Order(Aggregate):
            items: list["LineItem"] = field(default_factory=list)

        test_domain.register(Order)

        class LineItem(Entity, part_of="Order"):
            sku: str | None = None

        test_domain.register(LineItem)

        first_item = LineItem

        class LineItemModel(DatabaseModel, part_of=first_item):
            pass

        test_domain.register(LineItemModel)

        class LineItem(Entity, part_of="Order"):
            sku: str | None = None

        test_domain.register(LineItem)

        test_domain.init(traverse=False)

        assert LineItemModel.meta_.part_of is first_item
        assert test_domain.registry.entities[fqn(LineItem)].cls is LineItem

    def test_a_value_object_annotation_keeps_the_replaced_class(self, test_domain):
        class Address(ValueObject):
            city: str | None = None

        test_domain.register(Address)

        first_address = Address

        class Order(Aggregate):
            addresses: list[first_address] | None = None

        test_domain.register(Order)

        class Address(ValueObject):
            city: str | None = None

        test_domain.register(Address)

        test_domain.init(traverse=False)

        assert Order(addresses=[first_address(city="Pune")]).addresses == [
            first_address(city="Pune")
        ]
        assert test_domain.registry.value_objects[fqn(Address)].cls is Address

    def test_an_option_keeps_the_replaced_aggregate(self, test_domain):
        class Order(Aggregate):
            name: str | None = None

        test_domain.register(Order)

        first_order = Order

        class Placed(Event, part_of=first_order):
            name: str | None = None

        test_domain.register(Placed)

        class Order(Aggregate):
            name: str | None = None

        test_domain.register(Order)

        test_domain.init(traverse=False)

        assert Placed.meta_.part_of is first_order
        assert test_domain.registry.aggregates[fqn(Order)].cls is Order

    def test_a_list_option_keeps_the_replaced_aggregate(self, test_domain):
        class Order(Aggregate):
            name: str | None = None

        test_domain.register(Order)

        first_order = Order

        class Summary(Projection):
            id: str = auto(identifier=True)

        test_domain.register(Summary)

        class SummaryProjector(
            Projector,
            projector_for=Summary,
            aggregates=[first_order],
        ):
            pass

        test_domain.register(SummaryProjector)

        class Order(Aggregate):
            name: str | None = None

        test_domain.register(Order)

        test_domain.init(traverse=False)

        assert SummaryProjector.meta_.aggregates == [first_order]
        assert test_domain.registry.aggregates[fqn(Order)].cls is Order


class TestReplacementAfterInit:
    def test_a_replacement_after_init_raises_at_the_next_init(self, test_domain):
        class Order(Aggregate):
            items: list["LineItem"] = field(default_factory=list)

        test_domain.register(Order)

        class LineItem(Entity, part_of="Order"):
            sku: str | None = None

        test_domain.register(LineItem)

        first_item = LineItem
        test_domain.init(traverse=False)

        class LineItem(Entity, part_of="Order"):
            sku: str | None = None

        test_domain.register(LineItem)

        with pytest.raises(ConfigurationError) as exc:
            test_domain.init(traverse=False)

        assert exc.value.args[0] == {
            "element": _replaced_message(f"`Order.items` names `{fqn(first_item)}`")
        }

    def test_a_class_registered_again_is_no_longer_replaced(self, test_domain):
        class LineItem(Entity, part_of="Order"):
            sku: str | None = None

        test_domain.register(LineItem)

        first_item = LineItem

        class Order(Aggregate):
            items: list[first_item] = field(default_factory=list)

        test_domain.register(Order)

        class LineItem(Entity, part_of=Order):
            sku: str | None = None

        test_domain.register(LineItem)

        test_domain.register(first_item)

        test_domain.init(traverse=False)

        assert test_domain.registry.entities[fqn(LineItem)].cls is first_item

    def test_a_replaced_aggregate_with_fact_events_passes_init(self, test_domain):
        class Order(Aggregate, fact_events=True):
            name: str | None = None

        test_domain.register(Order)

        test_domain.init(traverse=False)

        class Order(Aggregate, fact_events=True):
            name: str | None = None

        test_domain.register(Order)

        test_domain.init(traverse=False)

        assert test_domain.registry.aggregates[fqn(Order)].cls is Order
