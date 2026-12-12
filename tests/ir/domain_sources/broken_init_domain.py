from protean import Domain
from protean.fields import HasMany

domain = Domain(name="BrokenInit")


@domain.aggregate
class Order:
    lines = HasMany("NoSuchEntity")
