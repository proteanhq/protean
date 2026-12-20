from enum import Enum

from protean.fields import String


class Color(Enum):
    """Order colors."""

    RED = "RED"
    ALIAS = RED
    GREEN, BLUE = ("GREEN", "BLUE")


class Order:
    color = String(choices=Color, default="RED")
