import datetime
from decimal import Decimal
from typing import Any

from protean.fields import Date, Dict, List
from protean.fields import Decimal as DecimalField

CLOCK = datetime.datetime
Money = Decimal
JSONValue = Any


class Order:
    born_on = Date(required=True)
    price = DecimalField(required=True)
    items = List()
    metadata = Dict()
