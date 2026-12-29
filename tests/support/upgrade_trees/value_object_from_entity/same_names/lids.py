from stock import SHARED, Stock, domain

from protean.fields import Integer, String

LIMIT = 5


@domain.entity(part_of=Stock)
class Lid:
    size = Integer(default=LIMIT)
    code = String(max_length=SHARED)
