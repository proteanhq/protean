"""The total of an order with no items is a ``Decimal`` in the example domains."""

from decimal import Decimal

import pytest

from tests.dx.support import SKILLS_ROOT, load_asset

pytestmark = pytest.mark.no_test_domain


@pytest.mark.parametrize(
    "asset",
    [
        "event-sourced-aggregate/assets/es_aggregate_with_entities",
        "generate-test-scaffold/assets/scaffold_aggregate_unit/myapp",
        "repository/assets/repository_with_children",
    ],
)
def test_an_order_with_no_items_totals_a_decimal_zero(asset):
    module = load_asset(SKILLS_ROOT / asset / "domain.py")
    module.domain.init()

    with module.domain.domain_context():
        order = module.Order(customer_id="C-1")

        assert order.total == Decimal(0)
        assert isinstance(order.total, Decimal)
