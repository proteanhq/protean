import datetime as dt
from datetime import datetime
from decimal import Decimal as Amount
from enum import Enum

from protean.core.value_object import BaseValueObject
from protean.fields import Date, DateTime, Decimal, Float, Integer, Status, String


class Moments(Enum):
    MORNING = datetime(2026, 1, 1, 9)


class Days(Enum):
    FIRST: dt.date = dt.date(2026, 1, 1)


class Prices(Enum):
    LOW = Amount("1.50")


class Ratios(Enum):
    HALF = 0.5


class Rates(float, Enum):
    FULL = 1


class Holidays(dt.date, Enum):
    NEW_YEAR = 2026, 1, 1


class Sizes(int, Enum):
    SMALL = 1


class Codes(Enum):
    WEB = "web"
    PHONE = "Phone".lower()


class Countries(Enum):
    US = ("US", "United States")
    FR = ("FR", "France")

    def __init__(self, code, label):
        self._value_ = code
        self.label = label


class Grades(float, Enum):
    PASS = 0.5

    def __new__(cls, score):
        member = float.__new__(cls, score)
        member._value_ = str(score)
        return member


class Refused(BaseValueObject):
    moment = DateTime(choices=Moments)
    day = Date(choices=Days, required=True)
    price = Decimal(choices=Prices)
    ratio = Float(choices=Ratios)
    status = Status(Moments)
    rate = Float(choices=Rates)
    holiday = Date(choices=Holidays)


class Taken(BaseValueObject):
    code = String(choices=Codes)
    state = Status(Codes)
    size = Integer(choices=Sizes)
    country = String(choices=Countries)
    home = Status(Countries)
    grade = String(choices=Grades)
