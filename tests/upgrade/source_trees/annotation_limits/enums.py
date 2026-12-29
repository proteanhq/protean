import datetime as dt
from datetime import datetime
from decimal import Decimal as Amount
from enum import Enum

from protean.core.value_object import BaseValueObject
from protean.fields import Date, DateTime, Decimal, Float, Status, String


class Moments(Enum):
    MORNING = datetime(2026, 1, 1, 9)


class Days(Enum):
    FIRST: dt.date = dt.date(2026, 1, 1)


class Prices(Enum):
    LOW = Amount("1.50")


class Ratios(Enum):
    HALF = 0.5


class Codes(Enum):
    WEB = "web"
    PHONE = "Phone".lower()


class Refused(BaseValueObject):
    moment = DateTime(choices=Moments)
    day = Date(choices=Days, required=True)
    price = Decimal(choices=Prices)
    ratio = Float(choices=Ratios)
    status = Status(Moments)


class Taken(BaseValueObject):
    code = String(choices=Codes)
    state = Status(Codes)
