from protean import Entity


class Item(Entity, part_of="Order"):
    sku: str
