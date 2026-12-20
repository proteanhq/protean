# fmt: off
# ruff: noqa: I001
from protean.fields import Integer; FLAG = 1


class Order:
    count = Integer(required=True)
