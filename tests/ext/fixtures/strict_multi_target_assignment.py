"""Fixture: a chained or tuple assignment in a class body declares no field.

The plugin skips ``left = right = String()`` and
``first, second = String(), String()``, so ``__init__`` takes none of their
names as keywords.
"""

from protean import Aggregate
from protean.domain import Domain
from protean.fields import String

domain = Domain(name="Strict")


class Order(Aggregate, domain=domain):
    left = right = String()
    first, second = String(), String()


Order(left="x")  # E: call-arg
Order(first="x")  # E: call-arg
