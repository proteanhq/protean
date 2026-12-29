"""A subclass gets its own ``meta_`` and leaves its parent's alone."""

import pytest

from protean import Aggregate, Domain

pytestmark = pytest.mark.no_test_domain


def test_a_subclass_of_a_class_form_aggregate_gets_its_own_meta():
    shop = Domain(name="Shop")

    class Order(Aggregate, domain=shop):
        name: str | None = None

    class Special(Order):
        code: str | None = None

    shop.init(traverse=False)

    assert Special.meta_ is not Order.meta_
    assert Special.meta_.stream_category == "shop::special"
    assert Special.meta_.schema_name == "special"
    assert Order.meta_.stream_category == "shop::order"
    assert Order.meta_.schema_name == "order"
