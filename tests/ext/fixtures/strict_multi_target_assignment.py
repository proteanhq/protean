"""Fixture: a chained or tuple assignment in a class body declares no field.

The plugin skips ``left = right = FieldSpec(str)`` and
``first, second = FieldSpec(str), FieldSpec(str)``, so ``__init__`` takes none of their
names as keywords.
"""

from protean import Aggregate
from protean.domain import Domain
from protean.fields import FieldSpec

domain = Domain(name="Strict")


class Order(Aggregate, domain=domain):
    left = right = FieldSpec(str)
    first, second = FieldSpec(str), FieldSpec(str)


Order(left="x")  # E: call-arg
Order(first="x")  # E: call-arg
