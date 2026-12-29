"""Two entities that read the ``LIMIT`` of this module, and one that extends ``Sized``."""

from boxes import Shelf, Sized, d

from protean import Entity
from protean.fields import HasMany, Integer

LIMIT = 5


class Crate(Entity, domain=d, part_of=Shelf):
    weight = Integer(default=LIMIT)


class Pallet(Entity, domain=d, part_of=Shelf):
    weight = Integer(default=LIMIT)
    layers = HasMany("Layer")


class Layer(Sized, domain=d, part_of=Pallet):
    pass
