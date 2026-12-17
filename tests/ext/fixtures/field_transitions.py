"""Fixture: ``field(transitions=...)`` types the map against the annotation."""

from enum import Enum

from protean import Aggregate
from protean.fields import field


class OrderStatus(Enum):
    DRAFT = "DRAFT"
    PLACED = "PLACED"


class PaymentStatus(Enum):
    PAID = "PAID"


class Order(Aggregate):
    status: OrderStatus = field(
        default=OrderStatus.DRAFT,
        transitions={OrderStatus.DRAFT: [OrderStatus.PLACED]},
    )
    previous: OrderStatus | None = field(
        transitions={OrderStatus.DRAFT: [OrderStatus.PLACED]}
    )
    name: str = field(max_length=50)
    stage: OrderStatus = field(default=OrderStatus.DRAFT, transitions=None)


class FrozenOrder(Aggregate):
    status: OrderStatus = field(
        default=OrderStatus.DRAFT,
        transitions={OrderStatus.DRAFT: [OrderStatus.PLACED]},
        frozen=True,
    )
    channel: str = field(frozen=True)


class WrongTarget(Aggregate):
    status: OrderStatus = field(transitions={OrderStatus.DRAFT: [PaymentStatus.PAID]})


class WrongKey(Aggregate):
    status: OrderStatus = field(transitions={"DRAFT": ["PLACED"]})


class WrongFrozenTarget(Aggregate):
    status: OrderStatus = field(
        transitions={OrderStatus.DRAFT: [PaymentStatus.PAID]}, frozen=True
    )
