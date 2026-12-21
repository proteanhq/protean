from enum import Enum

from protean.fields import String


class Color(Enum):
    RED = "red"


class Shade(Enum):
    DARK = "dark"


Color = Shade  # noqa: F811


class Order:
    color = String(choices=Color, default="red")
