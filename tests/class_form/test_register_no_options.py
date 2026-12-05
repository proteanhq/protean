"""``domain.register(cls)`` with no options registers a class-form class."""

import pytest

from protean import Aggregate, Domain, Entity
from protean.exceptions import IncorrectUsageError, NotSupportedError
from protean.fields import HasMany, String

pytestmark = pytest.mark.no_test_domain


def test_a_class_without_a_domain_registers_itself():
    shop = Domain(name="Shop")

    class Order(Aggregate, stream_category="orders"):
        name = String()

    shop.register(Order)
    shop.init(traverse=False)

    assert [record.cls for record in shop.registry.aggregates.values()] == [Order]
    assert Order.meta_.stream_category == "shop::orders"


def test_an_abstract_class_raises():
    shop = Domain(name="Shop")

    class Base(Aggregate, abstract=True):
        name = String()

    with pytest.raises(IncorrectUsageError, match="abstract"):
        shop.register(Base)


def test_a_class_with_a_domain_from_domain_raises():
    shop = Domain(name="Shop")

    class Order(Aggregate, domain=shop):
        name = String()

    with pytest.raises(IncorrectUsageError, match="Shop"):
        shop.register(Order)


def test_a_class_with_a_domain_from_a_base_raises():
    shop = Domain(name="Shop")

    class Order(Aggregate, domain=shop):
        name = String()

    class Special(Order):
        code = String()

    with pytest.raises(IncorrectUsageError, match="Shop"):
        shop.register(Special)


def test_a_class_with_a_domain_from_part_of_raises():
    shop = Domain(name="Shop")

    class Order(Aggregate, domain=shop):
        items = HasMany("LineItem")

    class LineItem(Entity, part_of=Order):
        sku = String()

    with pytest.raises(IncorrectUsageError, match="Shop"):
        shop.register(LineItem)


def test_a_class_on_no_element_base_raises():
    shop = Domain(name="Shop")

    class Order:
        name = String()

    with pytest.raises(NotSupportedError):
        shop.register(Order)


def test_register_with_options_builds_the_class_from_the_options():
    shop = Domain(name="Shop")

    class Base(Aggregate, abstract=True):
        name = String()

    shop.register(Base, stream_category="ledger")
    shop.init(traverse=False)

    records = list(shop.registry.aggregates.values())
    assert len(records) == 1
    assert records[0].cls.meta_.stream_category == "shop::ledger"
    assert records[0].cls.meta_.abstract is False


def test_register_auto_generated_keeps_the_option_path():
    shop = Domain(name="Shop")

    class Base(Aggregate, abstract=True):
        name = String()

    shop.register(Base, auto_generated=True)

    records = list(shop.registry.aggregates.values())
    assert len(records) == 1
    assert records[0].auto_generated is True
