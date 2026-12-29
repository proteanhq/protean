"""An entity and an abstract entity whose default is a constant of this module."""

from protean import Aggregate, Domain, Entity
from protean.fields import HasMany, Integer

d = Domain(name="shop")
LIMIT = 3


class Shelf(Aggregate, domain=d):
    boxes = HasMany("Box")
    crates = HasMany("Crate")
    pallets = HasMany("Pallet")


class Sized(Entity, domain=d, abstract=True):
    size = Integer(default=LIMIT)


class Box(Sized, domain=d, part_of=Shelf):
    pass
