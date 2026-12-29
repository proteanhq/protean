from protean import Aggregate, Domain, Entity
from protean.fields import HasMany, String

store = Domain(name="store")


class Order(Aggregate, domain=store):
    items = HasMany("OrderItem")


class OrderItem(Entity, domain=store, part_of=Order):
    sku = String(max_length=20)
