"""``Auto()`` declarations for the type-checker test.

The checkers read this file and never run it. Each line marked ``bad`` is a
call a checker reports.
"""

from protean import Aggregate
from protean.fields import Auto


class Ticket(Aggregate):
    ticket_id = Auto(identifier=True)
    batch = Auto(identity_type="integer")


class NumberedTicket(Aggregate):
    number = Auto(increment=True)  # bad: removed keyword


class UnnumberedTicket(Aggregate):
    number = Auto(increment=False)  # bad: removed keyword
