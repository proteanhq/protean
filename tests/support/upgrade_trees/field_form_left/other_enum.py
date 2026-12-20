from enum import Enum

from protean.fields import String


class Color(Enum):
    RED = "RED"


class Other(Enum):
    RED = "OTHER"


class Order:
    color = String(choices=Color, default=Other.RED)
