"""Two commands that carry entities of two modules."""

from boxes import Box, Shelf, d
from crates import Crate

from protean import Command
from protean.fields import ValueObjectFromEntity


class AddBox(Command, domain=d, part_of=Shelf):
    box = ValueObjectFromEntity(Box)


class AddCrate(Command, domain=d, part_of=Shelf):
    crate = ValueObjectFromEntity(Crate)
