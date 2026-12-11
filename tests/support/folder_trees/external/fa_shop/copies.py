from protean.core.event import BaseEvent
from protean.fields import Identifier


class OrderShipped(BaseEvent):
    order_id = Identifier()
