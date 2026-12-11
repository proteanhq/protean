from protean.core.event import BaseEvent
from protean.fields import Identifier


class OrderShipped(BaseEvent, part_of="Order"):
    order_id = Identifier()
