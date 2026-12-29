"""Entities whose defaults are another constant with the name ``LIMIT``."""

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
