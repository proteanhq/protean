"""Fixture: a parent that names its child in the second branch of an ``if``."""

import sys

from protean import Aggregate
from protean.fields import field

from .money import Money
from .switched_child import SwitchedChild

if sys.platform == "plan9":
    Part = Money
else:
    Part = SwitchedChild


class SwitchedParent(Aggregate):
    children: list[Part] = field(default_factory=list)
