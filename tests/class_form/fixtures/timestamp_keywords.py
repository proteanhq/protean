"""``timestamp()`` declarations for the type-checker test.

The checkers read this file and never run it. Each line marked ``bad`` is a
call a checker reports. ``Order(name="a")`` passes no time-role field, and the
checkers accept it.
"""

from datetime import datetime

from protean import Aggregate
from protean.fields import timestamp


class Order(Aggregate):
    name: str
    placed_at: datetime = timestamp(on="create")
    updated_at: datetime = timestamp(on="save")


class MissingRole(Aggregate):
    placed_at: datetime = timestamp()  # bad: missing on


class UnknownRole(Aggregate):
    placed_at: datetime = timestamp(on="update")  # bad: unknown role


Order(name="a")
