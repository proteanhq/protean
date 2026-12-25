from vendor import uuid

from protean import Aggregate
from protean.fields import Auto

NAMES = (uuid,)


class Order(Aggregate):
    order_id = Auto(identifier=True)
