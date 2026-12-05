"""Class statements on ``Repository`` for the type-checker test.

The checkers read this file and never run it. Each bad keyword sits in its own
class, because a checker can stop at the first bad keyword of a class. The
aggregate line marked ``unchecked`` holds a bad keyword that neither checker
reports, because a checker reads Pydantic's metaclass on the aggregate base.
"""

from protean import Aggregate, Repository


class Order(Aggregate):
    pass


class OrderRepository(Repository, part_of=Order, database_type="memory"):
    pass


class MisspelledRepository(Repository, part_off=Order):  # bad: part_off
    pass


class MistypedRepository(Repository, part_of=Order, database_type=1):  # bad: type
    pass


class UncheckedOrder(Aggregate, part_of=Order):  # unchecked: Pydantic kind
    pass
