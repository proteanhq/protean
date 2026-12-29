from protean import Aggregate, ValueObject
from protean.fields import field
from protean.ir.builder import IRBuilder
from protean.utils import fqn


class TierPrice(ValueObject, part_of="Product"):
    amount: float


def _assert_in_cluster(ir, vo_cls, aggregate_cls):
    cluster = ir["clusters"][fqn(aggregate_cls)]
    assert fqn(vo_cls) in cluster["value_objects"]
    assert cluster["value_objects"][fqn(vo_cls)]["part_of"] == fqn(aggregate_cls)


class Product(Aggregate):
    name: str | None = None


def test_unembedded_value_object_is_in_part_of_cluster(test_domain):

    test_domain.register(Product)
    test_domain.register(TierPrice)
    test_domain.init(traverse=False)

    ir = IRBuilder(test_domain).build()

    _assert_in_cluster(ir, TierPrice, Product)
    assert TierPrice.meta_.part_of is Product


class TierPriceOfProductWithTiers(ValueObject, part_of="ProductWithTiers"):
    amount: float


class ProductWithTiers(Aggregate):
    name: str | None = None
    tiers: dict[str, TierPriceOfProductWithTiers] = field(default_factory=dict)


def test_value_object_inside_dict_is_in_part_of_cluster(test_domain):

    test_domain.register(ProductWithTiers)
    test_domain.register(TierPriceOfProductWithTiers)
    test_domain.init(traverse=False)

    ir = IRBuilder(test_domain).build()

    _assert_in_cluster(ir, TierPriceOfProductWithTiers, ProductWithTiers)
    assert TierPriceOfProductWithTiers.meta_.part_of is ProductWithTiers


class TierPriceOfProductWithPrice(ValueObject, part_of="ProductWithPrice"):
    amount: float


class ProductWithPrice(Aggregate):
    name: str | None = None
    price: TierPriceOfProductWithPrice | None = None


def test_embedded_value_object_with_string_part_of_keeps_building(test_domain):

    test_domain.register(ProductWithPrice)
    test_domain.register(TierPriceOfProductWithPrice)
    test_domain.init(traverse=False)

    ir = IRBuilder(test_domain).build()

    _assert_in_cluster(ir, TierPriceOfProductWithPrice, ProductWithPrice)
    assert TierPriceOfProductWithPrice.meta_.part_of is ProductWithPrice
