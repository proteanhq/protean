from decimal import Decimal

import sqlalchemy as sa

from protean import Aggregate, DatabaseModel, Domain
from protean.fields import field

d = Domain()


class Color:
    pass


def parse_color(value) -> Color:
    return Color()


def dump_color(value) -> str:
    return "red"


class Product(Aggregate):
    price: Decimal | None = field(precision=5, scale=2, default=None)
    brand: Color | None = field(converter=parse_color, serializer=dump_color, default=None)


class ProductSqliteModel(DatabaseModel, part_of=Product, database_type="sqlite"):
    price = sa.Column("cost")
    brand = sa.Column("colour")
