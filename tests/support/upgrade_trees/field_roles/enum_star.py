from enum import *

from protean import Aggregate
from protean.fields import Auto, DateTime


class Order(Aggregate):
    order_id = Auto(identifier=True)
    placed_at = DateTime(auto_now_add=True)
