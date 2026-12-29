"""An entity with the name of the entity in ``shop.py``."""

from protean import Domain, Entity

d = Domain(name="shop")


class OrderItem(Entity, domain=d):
    pass
