from datetime import datetime

from protean import Aggregate
from protean.fields import Date, DateTime


class Order(Aggregate):
    born = Date(required=True)
    earliest = DateTime(default=datetime.min)
    latest = DateTime(default=datetime.max)
