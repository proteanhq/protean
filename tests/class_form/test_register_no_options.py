"""``domain.register(cls)`` with no options registers a class-form class."""

import pytest

from protean import Aggregate, Domain, Entity
from protean.exceptions import (
    ConfigurationError,
    IncorrectUsageError,
    NotSupportedError,
)
from protean.fields import HasMany, String

pytestmark = pytest.mark.no_test_domain


declaring_shop = Domain(name="Shop")


@pytest.fixture(scope="module", autouse=True)
def close_declaring_shop():
    yield
    declaring_shop.close()


class UndeclaredOrder(Aggregate, stream_category="orders"):
    name = String()


class AbstractOrder(Aggregate, abstract=True):
    name = String()


class DeclaredOrder(Aggregate, domain=declaring_shop):
    name = String()


class SpecialDeclaredOrder(DeclaredOrder):
    code = String()


class OrderWithItems(Aggregate, domain=declaring_shop):
    items = HasMany("LineItem")


class LineItem(Entity, part_of=OrderWithItems):
    sku = String()


def test_a_class_without_a_domain_registers_itself():
    shop = Domain(name="Shop")
    try:
        shop.register(UndeclaredOrder)
        shop.init(traverse=False)

        records = [record.cls for record in shop.registry.aggregates.values()]
        assert records == [UndeclaredOrder]
        assert UndeclaredOrder.meta_.stream_category == "shop::orders"
    finally:
        shop.close()


def test_an_abstract_class_raises():
    shop = Domain(name="Shop")
    try:
        with pytest.raises(IncorrectUsageError, match="abstract"):
            shop.register(AbstractOrder)
    finally:
        shop.close()


def test_a_class_with_a_domain_from_domain_raises():
    with pytest.raises(IncorrectUsageError, match="`Shop` through its class statement"):
        declaring_shop.register(DeclaredOrder)


def test_a_class_with_a_domain_from_a_base_raises():
    with pytest.raises(IncorrectUsageError, match="`Shop` through its class statement"):
        declaring_shop.register(SpecialDeclaredOrder)


def test_a_class_with_a_domain_from_part_of_raises():
    with pytest.raises(IncorrectUsageError, match="`Shop` through its class statement"):
        declaring_shop.register(LineItem)


def test_a_class_on_no_element_base_raises():
    shop = Domain(name="Shop")

    class Order:
        name = String()

    with pytest.raises(NotSupportedError, match="not a valid element class"):
        shop.register(Order)


def test_register_with_options_keeps_the_class_keywords():
    shop = Domain(name="Shop")

    class Order(Aggregate, stream_category="orders"):
        name = String()

    shop.register(Order, schema_name="ord")
    shop.init(traverse=False)

    records = list(shop.registry.aggregates.values())
    assert len(records) == 1
    assert records[0].cls.meta_.stream_category == "shop::orders"
    assert records[0].cls.meta_.schema_name == "ord"


def test_a_decorator_keeps_the_class_keywords():
    shop = Domain(name="Shop")

    @shop.aggregate
    class Order(Aggregate, stream_category="orders"):
        name = String()

    shop.init(traverse=False)

    assert Order.meta_.stream_category == "shop::orders"


def test_an_option_that_changes_a_class_keyword_raises():
    shop = Domain(name="Shop")

    class Order(Aggregate, stream_category="orders"):
        name = String()

    with pytest.raises(
        ConfigurationError, match="`stream_category` as a class keyword"
    ):
        shop.register(Order, stream_category="ledger")


def test_an_option_that_repeats_a_class_keyword_registers():
    shop = Domain(name="Shop")

    class Order(Aggregate, stream_category="orders"):
        name = String()

    shop.register(Order, stream_category="orders")
    shop.init(traverse=False)

    assert Order.meta_.stream_category == "shop::orders"


def test_another_domain_cannot_register_a_class_with_a_domain():
    shop = Domain(name="Shop")
    billing = Domain(name="Billing")

    class Order(Aggregate, domain=shop):
        name = String()

    with pytest.raises(IncorrectUsageError, match="cannot register it"):
        billing.register(Order, schema_name="ord")
    with pytest.raises(IncorrectUsageError, match="cannot register it"):
        billing.aggregate(Order)

    assert list(billing.registry.aggregates) == []


def test_another_domain_cannot_decorate_a_subclass_of_a_class_with_a_domain():
    shop = Domain(name="Shop")
    billing = Domain(name="Billing")

    class Order(Aggregate, domain=shop):
        name = String()

    with pytest.raises(IncorrectUsageError, match="domain `Shop`"):

        @billing.aggregate
        class Special(Order):
            code = String()


def test_a_decorator_abstract_class_raises():
    shop = Domain(name="Shop")

    @shop.aggregate(abstract=True)
    class Tracked:
        name = String()

    with pytest.raises(IncorrectUsageError, match="`Tracked` is abstract"):
        shop.register(Tracked)

    assert Tracked.meta_.abstract is True


def test_register_auto_generated_keeps_the_option_path():
    shop = Domain(name="Shop")
    try:
        shop.register(AbstractOrder, auto_generated=True)

        records = list(shop.registry.aggregates.values())
        assert len(records) == 1
        assert records[0].auto_generated is True
    finally:
        shop.close()
