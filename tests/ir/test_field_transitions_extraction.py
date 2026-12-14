"""The IR field entry of an Enum field declared with ``field(transitions=...)``."""

from enum import Enum

import pytest

from protean import Domain
from protean.core.aggregate import BaseAggregate
from protean.fields import Status, field
from protean.ir.builder import IRBuilder


class OrderStatus(Enum):
    DRAFT = "DRAFT"
    PLACED = "PLACED"
    CONFIRMED = "CONFIRMED"


class Order(BaseAggregate):
    status: OrderStatus = field(
        default=OrderStatus.DRAFT,
        transitions={
            OrderStatus.DRAFT: [OrderStatus.PLACED],
            OrderStatus.PLACED: [OrderStatus.CONFIRMED],
        },
    )
    terminal: OrderStatus = field(default=OrderStatus.DRAFT, transitions={})
    legacy = Status(OrderStatus, default="DRAFT", transitions={})
    plain: OrderStatus = field(default=OrderStatus.DRAFT)


@pytest.fixture
def order_fields():
    domain = Domain(name="FieldTransitions", root_path=".")
    domain.register(Order)
    domain.init(traverse=False)
    yield IRBuilder(domain)._extract_fields(Order)
    domain.close()


@pytest.mark.no_test_domain
class TestTransitionsInTheIR:
    def test_map_carries_member_values(self, order_fields):
        assert order_fields["status"]["transitions"] == {
            "DRAFT": ["PLACED"],
            "PLACED": ["CONFIRMED"],
        }

    def test_empty_map_is_emitted(self, order_fields):
        assert order_fields["terminal"]["transitions"] == {}

    def test_empty_status_map_is_emitted(self, order_fields):
        assert order_fields["legacy"]["transitions"] == {}

    def test_field_without_a_map_has_no_entry(self, order_fields):
        assert "transitions" not in order_fields["plain"]
