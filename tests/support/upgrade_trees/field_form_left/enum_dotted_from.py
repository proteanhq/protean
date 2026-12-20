from pkg import colors

from protean.fields import String


class Order:
    color = String(choices=colors.Color, default="RED")
