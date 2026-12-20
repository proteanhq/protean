from enum import StrEnum

from protean.fields import List, String

PREFIX: str = "X"
VALUES = [1, 2]


class Color(StrEnum):
    RED = "RED"


class Order:
    code = String(max_length=5, default=PREFIX)
    numbers = List(content_type=int, default=VALUES)
    color = String(max_length=3, default=Color.RED)
