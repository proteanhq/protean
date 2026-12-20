from enum import Enum

from protean.fields import String


class Color(Enum):
    RED = "red"


class Shade(Enum):
    DARK = "dark"


class Order:
    Color = Shade
    color = String(choices=Color, default="red")
