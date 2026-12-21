from enum import Enum

from protean.fields import List, Status


class Color(Enum):
    RED = "RED"


class Order:
    objects = List(content_type=dict, required=True)
    ratios = List(content_type=float, required=True)
    flags = List(content_type=bool, required=True)
    states = List(content_type=Status(Color), required=True)
