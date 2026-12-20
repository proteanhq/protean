# fmt: off
# ruff: noqa: I001
FLAG = 1; from protean.fields import Integer


class Order:
    count = Integer(required=True)
