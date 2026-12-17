"""Elements declared under ``from __future__ import annotations``.

Each annotation is a string until the class evaluates it, so each class is
declared inside a function that a test calls.
"""

from __future__ import annotations

from protean.core.aggregate import BaseAggregate
from protean.core.entity import BaseEntity


def declare_a_tuple_field() -> type:
    class Reading(BaseAggregate):
        pair: tuple[int, int]

    return Reading


def declare_a_list_of_a_local_entity() -> type:
    class LineItem(BaseEntity):
        sku: str

    class Order(BaseAggregate):
        items: list[LineItem]

    return Order


def declare_an_entity_after_its_aggregate() -> type:
    class Order(BaseAggregate):
        items: list[LineItem]

    class LineItem(BaseEntity):
        sku: str

    return Order
