"""A class whose ``Decimal`` annotation resolves only after the class is built."""

from __future__ import annotations

from protean import Aggregate
from protean.fields import field


class LatePrice(Aggregate):
    amount: Decimal = field(precision=19)


# The late import is the case under test.
from decimal import Decimal
