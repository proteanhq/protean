from protean import Entity
from protean.fields import String


class Thing(Entity, part_of="Order"):
    order_id = String(max_length=5)
