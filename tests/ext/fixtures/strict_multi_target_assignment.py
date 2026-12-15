"""Fixture: a chained or tuple assignment in a class body declares no field.

The plugin skips ``left = right = String()`` and
``first, second = String(), String()``, so ``__init__`` takes none of their
names as keywords. The same holds for ``HasMany``: neither form gets
``add_<name>`` or ``remove_<name>``.
"""

from protean import Aggregate, Entity
from protean.domain import Domain
from protean.fields import HasMany, String

domain = Domain(name="Strict")


class LineItem(Entity, part_of="Order", domain=domain):
    sku: String(required=True)


class Order(Aggregate, domain=domain):
    left = right = String()
    first, second = String(), String()
    lines_a = lines_b = HasMany(LineItem)
    head, tail = HasMany(LineItem)


Order(left="x")  # E: call-arg
Order(first="x")  # E: call-arg
order = Order()
order.add_lines_a(LineItem(sku="a"))  # E: attr-defined
order.add_head(LineItem(sku="a"))  # E: attr-defined
