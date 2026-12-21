from protean.fields import String

from . import enums


class Order:
    color = String(choices=enums.Color, default="RED")
