from protean import Event
from protean.fields import Identifier


class OrderShipped(Event, part_of="Order"):
    order_id = Identifier()
