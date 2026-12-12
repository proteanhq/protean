from protean.core.entity import BaseEntity
from protean.fields import String


class Item(BaseEntity, part_of="Order"):
    sku = String(required=True)
