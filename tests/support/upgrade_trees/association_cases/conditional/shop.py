from protean import Domain
from protean.fields import HasMany

d = Domain()


@d.aggregate
class Order:
    items = HasMany("Item")
