import datetime

from protean.fields import Date, DateTime, Decimal

Money = Decimal(required=True)


class Order:
    decimal = Decimal(required=True)
    datetime = DateTime(required=True)
    born = Date(required=True)


WINDOW = datetime.timedelta(days=1)
