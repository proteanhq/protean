"""A command that carries an entity whose child entity reads another module."""

from boxes import Shelf, d
from crates import Pallet

from protean import Command
from protean.fields import ValueObjectFromEntity


class AddPallet(Command, domain=d, part_of=Shelf):
    pallet = ValueObjectFromEntity(Pallet)
