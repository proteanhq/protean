from vendor import auto, timestamp, uuid

from protean import Aggregate
from protean.fields import Auto, DateTime


class Order(Aggregate):
    order_id = Auto(identifier=True)
    placed_at = DateTime(auto_now_add=True)
    names = (auto, timestamp, uuid)
