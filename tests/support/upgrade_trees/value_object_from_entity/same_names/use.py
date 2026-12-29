from boxes import Box, Crate
from lids import Lid
from stock import Stock, domain

from protean.fields import ValueObjectFromEntity


@domain.command(part_of=Stock)
class AddLid:
    lid = ValueObjectFromEntity(Lid)


@domain.command(part_of=Stock)
class AddBox:
    box = ValueObjectFromEntity(Box)


@domain.command(part_of=Stock)
class AddCrate:
    crate = ValueObjectFromEntity(Crate)
