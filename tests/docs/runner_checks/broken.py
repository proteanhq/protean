# The aggregate names a child entity that does not exist. Declaring it
# succeeds. Only initializing the domain fails, when Protean resolves the
# reference.
from protean import Aggregate, Domain
from protean.fields import HasMany, String

domain = Domain(name="Broken")


class Basket(Aggregate):
    name: String()
    items = HasMany("Missing")


domain.init()
