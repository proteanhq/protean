"""Fixture: ``auto()`` with a misspelled ``error_messages`` key, which pyright reports.

``# E`` marks the line.
"""

from protean import Aggregate
from protean.fields import auto


class Order(Aggregate):
    id: str = auto(error_messages={"requird": "Give an id"})  # E
    code: str = auto(error_messages={"required": "Give a code"})
