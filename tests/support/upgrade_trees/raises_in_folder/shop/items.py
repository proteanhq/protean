from protean import Aggregate, Entity


class Order(Aggregate):
    name: str


class OrderItem(Entity, part_of=Order):
    sku: str
