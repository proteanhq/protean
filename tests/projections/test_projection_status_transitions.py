"""A projection enforces a field's transition map on assignment."""

from enum import Enum

import pytest

from protean.core.projection import BaseProjection
from protean.exceptions import ValidationError
from protean.fields import field


class OrderStatus(Enum):
    DRAFT = "DRAFT"
    PLACED = "PLACED"
    CONFIRMED = "CONFIRMED"


class OrderSummary(BaseProjection):
    order_id: str = field(identifier=True)
    status: OrderStatus = field(
        default=OrderStatus.DRAFT,
        transitions={
            OrderStatus.DRAFT: [OrderStatus.PLACED],
            OrderStatus.PLACED: [OrderStatus.CONFIRMED],
        },
    )


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(OrderSummary)
    test_domain.init(traverse=False)


def _value(status: object) -> object:
    return status.value if isinstance(status, Enum) else status


def test_allowed_assignment_succeeds():
    summary = OrderSummary(order_id="1")
    summary.status = OrderStatus.PLACED
    assert _value(summary.status) == "PLACED"


def test_forbidden_assignment_raises_and_keeps_the_state():
    summary = OrderSummary(order_id="1")
    with pytest.raises(ValidationError) as exc:
        summary.status = OrderStatus.CONFIRMED

    assert exc.value.messages["status"] == [
        (
            "Invalid status transition from 'DRAFT' to 'CONFIRMED'. "
            "Allowed transitions: PLACED"
        )
    ]
    assert _value(summary.status) == "DRAFT"


def test_construction_takes_any_state():
    summary = OrderSummary(order_id="1", status=OrderStatus.CONFIRMED)
    assert _value(summary.status) == "CONFIRMED"


def test_load_from_the_repository_raises_nothing(test_domain):
    repo = test_domain.repository_for(OrderSummary)
    summary = OrderSummary(order_id="1")
    summary.status = OrderStatus.PLACED
    repo.add(summary)

    loaded = repo.get("1")
    assert _value(loaded.status) == "PLACED"

    with pytest.raises(ValidationError):
        loaded.status = OrderStatus.DRAFT
