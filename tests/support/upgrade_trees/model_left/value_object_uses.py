# isort: skip_file
from typing import Union

from protean import Aggregate, Domain, ValueObject
from protean.fields import String
from protean.fields import ValueObject as Embedded

d = Domain()
VO = Embedded
KINDS = {}


class Address(ValueObject):
    city = String(referenced_as="town")


class Price(ValueObject):
    amount = String(referenced_as="price_amount")


class Weight(ValueObject):
    grams = String(referenced_as="weight_grams")


class Height(ValueObject):
    metres = String(referenced_as="height_metres")


class Colour(ValueObject):
    shade = String(referenced_as="colour_shade")


class Shape(ValueObject):
    corners = String(referenced_as="shape_corners")


class Size(ValueObject):
    width = String(referenced_as="size_width")


COLOUR = "Colour"
KINDS["shape"] = Shape
SIZES = []
SIZES.append(Size)


class Customer(Aggregate):
    name = String(referenced_as="full_name")
    home: Union[Address, None] = None  # noqa: UP007
    price: "Union[Price, None]" = None  # noqa: UP007
    weight = VO(Weight) if True else None
    height: object = VO(Height)
    colour = Embedded(COLOUR)
    shape = Embedded(KINDS["shape"])
