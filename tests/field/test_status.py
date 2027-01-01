from enum import Enum
from typing import Any

import pytest

from protean import Aggregate, ValueObject
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import FieldSpec, field
from protean.utils.reflection import declared_fields


class OrderStatus(Enum):
    DRAFT = "DRAFT"
    PLACED = "PLACED"
    CONFIRMED = "CONFIRMED"
    SHIPPED = "SHIPPED"
    DELIVERED = "DELIVERED"
    CANCELLED = "CANCELLED"


def _status_spec(**options: Any) -> FieldSpec:
    return FieldSpec(str, field_kind="status", choices=OrderStatus, **options)


class Order(Aggregate):
    status: OrderStatus = OrderStatus.DRAFT


class OrderWithTransitions(Aggregate):
    status: OrderStatus = field(
        transitions={
            OrderStatus.DRAFT: [OrderStatus.PLACED],
        },
        default=OrderStatus.DRAFT,
    )


class OrderWithStatusSpec(Aggregate):
    status = _status_spec(default="DRAFT")


class StatusVO(ValueObject):
    status: OrderStatus | None = None


class TestStatusFieldSpec:
    def test_status_with_transitions_stores_normalized(self):
        spec = _status_spec(
            transitions={
                OrderStatus.DRAFT: [OrderStatus.PLACED, OrderStatus.CANCELLED],
                OrderStatus.PLACED: [OrderStatus.CONFIRMED],
            },
        )
        assert spec.transitions == {
            "DRAFT": ["PLACED", "CANCELLED"],
            "PLACED": ["CONFIRMED"],
        }

    def test_status_transitions_with_string_keys(self):
        spec = _status_spec(
            transitions={
                "DRAFT": ["PLACED"],
            },
        )
        assert spec.transitions == {"DRAFT": ["PLACED"]}

    def test_status_repr_without_transitions(self):
        spec = _status_spec()
        assert repr(spec) == "Status()"

    def test_status_repr_with_transitions(self):
        spec = _status_spec(
            transitions={
                OrderStatus.DRAFT: [OrderStatus.PLACED, OrderStatus.CANCELLED],
                OrderStatus.PLACED: [OrderStatus.CONFIRMED],
            },
        )
        assert "transitions=<3 rules>" in repr(spec)

    def test_status_repr_with_default(self):
        spec = _status_spec(default="DRAFT")
        assert "default='DRAFT'" in repr(spec)


class TestStatusOnAggregate:
    def test_status_valid_value_accepted(self, test_domain):
        test_domain.register(Order)

        test_domain.init(traverse=False)

        order = Order()
        assert order.status is OrderStatus.DRAFT

    def test_status_invalid_value_rejected(self, test_domain):
        test_domain.register(Order)

        test_domain.init(traverse=False)

        with pytest.raises(ValidationError):
            Order(status="INVALID")

    def test_status_member_value_builds_the_member(self, test_domain):
        test_domain.register(Order)

        test_domain.init(traverse=False)

        order = Order(status="PLACED")
        assert order.status is OrderStatus.PLACED


class TestStatusResolvedField:
    def test_resolved_field_has_transitions(self, test_domain):
        test_domain.register(OrderWithTransitions)

        test_domain.init(traverse=False)

        fields = declared_fields(OrderWithTransitions)
        assert fields["status"].transitions == {"DRAFT": ["PLACED"]}

    def test_resolved_field_no_transitions(self, test_domain):
        test_domain.register(Order)

        test_domain.init(traverse=False)

        fields = declared_fields(Order)
        assert fields["status"].transitions is None

    def test_resolved_field_field_kind(self, test_domain):
        test_domain.register(OrderWithStatusSpec)

        test_domain.init(traverse=False)

        fields = declared_fields(OrderWithStatusSpec)
        assert fields["status"].field_kind == "status"


class TestStatusOnValueObject:
    def test_status_without_transitions_on_vo(self):
        vo = StatusVO(status="DRAFT")
        assert vo.status is OrderStatus.DRAFT

    def test_status_with_transitions_on_vo_rejected(self):
        with pytest.raises(
            IncorrectUsageError,
            match="Value Objects are immutable.*transitions",
        ):

            class StatusVOWithTransitions(ValueObject):
                status: OrderStatus | None = field(
                    transitions={OrderStatus.DRAFT: [OrderStatus.PLACED]}, default=None
                )
