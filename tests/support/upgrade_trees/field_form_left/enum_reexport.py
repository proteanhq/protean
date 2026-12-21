from colors import Color

from protean.fields import String


class Order:
    color = String(choices=Color, default="RED")
