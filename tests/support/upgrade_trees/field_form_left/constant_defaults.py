import datetime as dt
import uuid
from uuid import NAMESPACE_DNS

from protean.fields import DateTime, String


class Order:
    placed = DateTime(default=dt.datetime.min)
    identifier = String(default=uuid.NAMESPACE_DNS)
    direct_identifier = String(default=NAMESPACE_DNS)
