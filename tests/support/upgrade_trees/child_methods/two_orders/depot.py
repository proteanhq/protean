from protean import Aggregate, Domain, Entity
from protean.fields import HasMany, String

depot = Domain(name="depot")


class Order(Aggregate, domain=depot):
    items = HasMany("OrderItem")


class OrderItem(Entity, domain=depot, part_of=Order):
    sku = String(max_length=20)
