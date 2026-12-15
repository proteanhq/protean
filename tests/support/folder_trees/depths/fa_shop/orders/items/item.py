from protean import Entity
from protean.fields import String


class Item(Entity, part_of="Order"):
    sku = String(required=True)
