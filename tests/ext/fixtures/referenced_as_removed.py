"""Fixture: the removed ``referenced_as`` keyword, which ``field()`` does not take.

A line that ends in ``# E`` is one a type checker must report.
"""

from protean import Aggregate
from protean.fields import field


class User(Aggregate):
    name: str = field(max_length=50, referenced_as="full_name")  # E
