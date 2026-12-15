from protean import Event
from protean.fields import String


class ItemAdded(Event, part_of="Order"):
    sku = String()
