"""Elements declared under ``from __future__ import annotations``.

Each annotation is a string until the class evaluates it, so each class is
declared inside a function that a test calls.
"""

from __future__ import annotations

from protean import Aggregate, Entity


def declare_a_tuple_field() -> type:
    class Reading(Aggregate):
        pair: tuple[int, int]

    return Reading


def declare_a_list_of_a_local_entity() -> type:
    class LineItem(Entity):
        sku: str

    class Order(Aggregate):
        items: list[LineItem]

    return Order


def declare_an_entity_after_its_aggregate() -> type:
    class Order(Aggregate):
        items: list[LineItem]

    class LineItem(Entity):
        sku: str

    return Order
