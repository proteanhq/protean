"""An ``Order`` aggregate whose child entity ``LineItem`` holds a status field.

``test_status_transitions`` declares another ``Order``. Its child-entity tests
read the reference field ``order`` that this ``Order`` gives ``LineItem``.
"""

from enum import Enum

from protean import Aggregate, Entity
from protean.fields import HasMany, Status


class OrderStatus(Enum):
    DRAFT = "DRAFT"
    PLACED = "PLACED"
    SHIPPED = "SHIPPED"


class Order(Aggregate):
    items = HasMany("LineItem")


class LineItem(Entity, part_of=Order):
    status = Status(
        OrderStatus,
        default="DRAFT",
        transitions={OrderStatus.DRAFT: [OrderStatus.PLACED]},
    )
