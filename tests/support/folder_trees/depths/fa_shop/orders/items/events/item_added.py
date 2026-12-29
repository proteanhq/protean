from protean import Event


class ItemAdded(Event, part_of="Order"):
    sku: str | None = None
