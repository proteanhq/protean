from protean.core.event import BaseEvent
from protean.fields import String


class ItemAdded(BaseEvent, part_of="Order"):
    sku = String()
