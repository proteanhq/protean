"""A class that a second class of the same name replaces leaves no reference.

``init()`` resolves only the string references of the classes the registry
holds, so the replaced class never returns to the registry.
"""

import gc
import logging
from collections import defaultdict

import pytest

from protean.domain import _forget_pending_resolutions
from protean.exceptions import ConfigurationError, NotSupportedError
from protean.fields import HasMany, String, ValueObject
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
