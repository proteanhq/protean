"""A class statement on ``Query[Result]`` registers only the query it declares."""

import pytest

from protean import Domain, Projection, Query
from protean.fields import Identifier, String

pytestmark = pytest.mark.no_test_domain

shop = Domain(name="Shop")


class OrderSummary(Projection, domain=shop):
    order_id = Identifier(identifier=True)
    name = String()


class GetOrder(Query[OrderSummary], domain=shop, part_of=OrderSummary):
    order_id = Identifier()


def test_a_module_level_generic_query_registers_only_the_query():
    queries = [record.cls for record in shop.registry.queries.values()]

    assert queries == [GetOrder]
    assert GetOrder.meta_.part_of is OrderSummary


def test_a_generic_query_inside_a_function_registers_only_the_query():
    local = Domain(name="Local")

    class Summary(Projection, domain=local):
        order_id = Identifier(identifier=True)

    class GetSummary(Query[Summary], domain=local, part_of=Summary):
        order_id = Identifier()

    local.init(traverse=False)

    queries = [record.cls for record in local.registry.queries.values()]
    assert queries == [GetSummary]
    assert "order_id" in GetSummary.model_fields
