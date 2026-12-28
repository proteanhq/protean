# --8<-- [start:full]
from protean import Aggregate, Domain, ValueObject
from protean.fields import field

domain = Domain(name="Theatre")


class Seat(ValueObject):
    row: str = field(max_length=2)
    number: int


class Ticket(Aggregate):
    holder: str = field(max_length=50)
    seat: Seat = field(unique=True)


# --8<-- [end:full]

domain.register(Seat)
domain.register(Ticket)
domain.init(traverse=False)
