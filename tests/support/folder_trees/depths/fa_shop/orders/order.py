from protean import Aggregate
from protean.fields import HasMany, String


class Order(Aggregate):
    name = String(required=True)
    items = HasMany("Item")
