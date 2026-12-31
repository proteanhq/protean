"""``auto()`` declarations for the type-checker test.

The checkers read this file and never run it. Each line marked ``bad`` is a
call a checker reports.
"""

from protean import Aggregate
from protean.fields import auto


class Ticket(Aggregate):
    ticket_id: str = auto(identifier=True)
    batch: int = auto(min_value=1)


class NumberedTicket(Aggregate):
    number: int = auto(increment=True)  # bad: removed keyword


class UnnumberedTicket(Aggregate):
    number: int = auto(increment=False)  # bad: removed keyword
