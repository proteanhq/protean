from protean import Aggregate, Domain
from protean.fields import HasMany

domain = Domain(name="BrokenInit")


class Order(Aggregate):
    lines = HasMany("NoSuchEntity")
