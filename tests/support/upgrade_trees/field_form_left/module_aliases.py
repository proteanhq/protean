import datetime as dt
import decimal as money
import typing as t

from protean.fields import Date, Decimal, List

CLOCK = dt.datetime
Money = money.Decimal
JSONValue = t.Any


class Order:
    born_on = Date(required=True)
    price = Decimal(required=True)
    values = List(required=True)
