from protean import Event
from protean.fields import Identifier


class OrderShipped(Event):
    order_id = Identifier()
