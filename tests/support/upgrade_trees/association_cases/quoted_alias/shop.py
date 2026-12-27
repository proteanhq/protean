from other import Thing as Item  # noqa: F401

from protean import Aggregate, Domain
from protean.fields import HasMany

d = Domain()


class Order(Aggregate):
    items = HasMany("Item")
