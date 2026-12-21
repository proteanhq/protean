"""Elements declared in a module that postpones annotation evaluation."""

from __future__ import annotations

from protean import Aggregate, Entity
from protean.fields import field


class Order(Aggregate):
    items: list[OrderItem] = field(default_factory=list)


class OrderItem(Entity, part_of=Order):
    sku: str
