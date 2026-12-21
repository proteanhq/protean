from protean.fields import String

vendor = object()


def make_enum():
    return object


class Color(make_enum()):
    RED = "RED"


class Order:
    color = String(choices=Color, default="RED")
    other = String(choices=vendor.Color, default="RED")
