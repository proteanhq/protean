from protean.core.aggregate import BaseAggregate
from protean.fields import HasMany, String


class Order(BaseAggregate):
    name = String(required=True)
    items = HasMany("Item")
