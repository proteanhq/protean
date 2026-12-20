from datetime import datetime

from protean.fields import DateTime

CLOCK = datetime


class Order:
    placed_at = DateTime(required=True)
