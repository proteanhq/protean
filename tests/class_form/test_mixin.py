"""A class statement keeps a plain mixin among its bases."""

import pytest

from protean import Aggregate, Domain
from protean.fields import String

pytestmark = pytest.mark.no_test_domain


class Labelled:
    def label(self) -> str:
        return f"Order {self.name}"


def test_a_class_statement_keeps_a_mixin():
    shop = Domain(name="Shop")

    class Order(Aggregate, Labelled, domain=shop):
        name = String()

    shop.init(traverse=False)

    assert issubclass(Order, Labelled)
    assert [record.cls for record in shop.registry.aggregates.values()] == [Order]
    with shop.domain_context():
        assert Order(name="A1").label() == "Order A1"
