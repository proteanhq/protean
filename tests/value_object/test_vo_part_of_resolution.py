import pytest

from protean import Aggregate, Entity, ValueObject
from protean.exceptions import ConfigurationError
from protean.fields import Float, HasMany, String

from .vo_tier_price_of_line import TierPrice as TierPriceOfLine


class Product(Aggregate):
    name: String()


class Order(Aggregate):
    lines = HasMany("Line")


class Line(Entity, part_of=Order):
    sku: String()


class TierPriceOfProductByName(ValueObject, part_of="Product"):
    amount: Float(required=True)


class TierPriceOfProduct(ValueObject, part_of=Product):
    amount: Float(required=True)


class TierPriceWithoutPartOf(ValueObject):
    amount: Float(required=True)


class TierPrice(ValueObject, part_of="Prodct"):
    amount: Float(required=True)


def test_string_part_of_resolves_to_aggregate_class(test_domain):
    test_domain.register(Product)
    test_domain.register(TierPriceOfProductByName)
    test_domain.init(traverse=False)

    assert TierPriceOfProductByName.meta_.part_of is Product


def test_class_part_of_is_unchanged(test_domain):
    test_domain.register(Product)
    test_domain.register(TierPriceOfProduct)
    test_domain.init(traverse=False)

    assert TierPriceOfProduct.meta_.part_of is Product


def test_value_object_without_part_of_keeps_none(test_domain):
    test_domain.register(Product)
    test_domain.register(TierPriceWithoutPartOf)
    test_domain.init(traverse=False)

    assert TierPriceWithoutPartOf.meta_.part_of is None


def test_misspelled_aggregate_name_fails_init(test_domain):
    test_domain.register(Product)
    test_domain.register(TierPrice)

    with pytest.raises(ConfigurationError) as exc:
        test_domain.init(traverse=False)

    message = str(exc.value)
    assert "`TierPrice` references `Prodct` via part_of" in message


def test_entity_name_fails_init(test_domain):
    test_domain.register(Order)
    test_domain.register(Line)
    test_domain.register(TierPriceOfLine)

    with pytest.raises(ConfigurationError) as exc:
        test_domain.init(traverse=False)

    message = str(exc.value)
    assert "`TierPrice` references `Line` via part_of" in message
    # `Order.lines` resolved to the `Line` entity, so init does not report it.
    assert "via HasMany" not in message
