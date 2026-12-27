from enum import Enum as Base

from protean.fields import String

Base = object  # noqa: F811


class Color(Base):
    RED = "red"


class Order:
    color = String(choices=Color, default="red")
