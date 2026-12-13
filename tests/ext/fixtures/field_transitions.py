"""Fixture: ``field(transitions=...)`` types the map against the annotation."""

from enum import Enum

from protean.core.aggregate import BaseAggregate
from protean.fields import field


class OrderStatus(Enum):
    DRAFT = "DRAFT"
    PLACED = "PLACED"


class PaymentStatus(Enum):
    PAID = "PAID"


class Order(BaseAggregate):
    status: OrderStatus = field(
        default=OrderStatus.DRAFT,
        transitions={OrderStatus.DRAFT: [OrderStatus.PLACED]},
    )
    previous: OrderStatus | None = field(
        transitions={OrderStatus.DRAFT: [OrderStatus.PLACED]}
    )
    name: str = field(max_length=50)
    stage: OrderStatus = field(default=OrderStatus.DRAFT, transitions=None)


class WrongTarget(BaseAggregate):
    status: OrderStatus = field(transitions={OrderStatus.DRAFT: [PaymentStatus.PAID]})


class WrongKey(BaseAggregate):
    status: OrderStatus = field(transitions={"DRAFT": ["PLACED"]})
