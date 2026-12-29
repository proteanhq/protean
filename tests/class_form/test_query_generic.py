"""A class statement on ``Query[Result]`` registers only the query it declares."""

from typing import TypeVar

import pytest

from protean import Domain, Projection, Query
from protean.fields import auto

pytestmark = pytest.mark.no_test_domain

T = TypeVar("T")

shop = Domain(name="Shop")


class OrderSummary(Projection, domain=shop):
    order_id: str = auto(identifier=True)
    name: str | None = None


class GetOrder(Query[OrderSummary], domain=shop, part_of=OrderSummary):
    order_id: str | None = None


def test_a_module_level_generic_query_registers_only_the_query():
    queries = [record.cls for record in shop.registry.queries.values()]

    assert queries == [GetOrder]
    assert GetOrder.meta_.part_of is OrderSummary


def test_a_generic_query_inside_a_function_registers_only_the_query():
    local = Domain(name="Local")

    class Summary(Projection, domain=local):
        order_id: str = auto(identifier=True)

    class GetSummary(Query[Summary], domain=local, part_of=Summary):
        order_id: str | None = None

    local.init(traverse=False)

    queries = [record.cls for record in local.registry.queries.values()]
    assert queries == [GetSummary]
    assert "order_id" in GetSummary.model_fields


def test_a_parametrized_base_with_a_domain_registers_nothing():
    local = Domain(name="Local")

    class Summary(Projection, domain=local):
        summary_id: str = auto(identifier=True)

    class Lookup(Query[T], domain=local, abstract=True):
        summary_id: str | None = None

    parametrized = Lookup[Summary]

    assert parametrized is not Lookup
    assert list(local.registry.queries) == []
