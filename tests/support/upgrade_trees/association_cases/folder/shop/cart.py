from protean.fields import HasMany
from shop import d


@d.aggregate
class Cart:
    orders = HasMany("Order")
