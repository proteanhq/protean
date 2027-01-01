"""Fixture: a parent with one optional child, which its annotation writes as a string."""

from typing import Optional

import protean
from protean.fields import field

from .money import Money
from .single_child import SingleChild


class SingleParent(protean.Aggregate):
    child: "SingleChild | None" = None
    other: Optional["SingleChild"] = None
    price: Money = field(default_factory=Money)
    counts: dict[str, int] = field(default_factory=dict)
