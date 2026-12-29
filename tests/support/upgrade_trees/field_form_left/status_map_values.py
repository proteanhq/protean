from enum import Enum

from protean.core.aggregate import BaseAggregate
from protean.fields import Status


class OrderStatus(Enum):
    DRAFT = "DRAFT"
    PLACED = "PLACED"


MOVES = {OrderStatus.DRAFT: [OrderStatus.PLACED]}
DONE = [OrderStatus.DRAFT]
FIRST = OrderStatus.DRAFT
SECOND = OrderStatus.PLACED.value


class Order(BaseAggregate):
    status = Status(OrderStatus, transitions={"DRAFT": ["PLACED"]}, default="DRAFT")
