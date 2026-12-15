# The aggregate names a child entity that does not exist, so init() fails.
from protean import Aggregate, Domain
from protean.fields import HasMany

domain = Domain(name="Broken")


class Basket(Aggregate):
    items = HasMany("Missing")


domain.init()
