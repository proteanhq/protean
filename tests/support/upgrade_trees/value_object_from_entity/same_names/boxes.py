from stock import SHARED, Stock, domain

from protean.fields import HasOne, Integer, String

LIMIT = 3


@domain.entity(part_of=Stock)
class Box:
    size = Integer(default=LIMIT)
    code = String(max_length=SHARED)


@domain.entity(part_of=Stock)
class Crate:
    size = Integer(default=LIMIT)
    lid = HasOne("Lid")
