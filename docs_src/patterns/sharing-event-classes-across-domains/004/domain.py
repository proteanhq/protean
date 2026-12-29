# --8<-- [start:shared_kernel]
# shared_kernel/events.py -- intentionally shared
from typing import Any

from protean import Event


class OrderPlacedEvent(Event):
    order_id: str
    customer_id: str
    items: list[Any]
    total: float


# --8<-- [end:shared_kernel]
