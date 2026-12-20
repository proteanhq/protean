# ruff: noqa: F401, I001
from protean.fields import String, field as fld


class Order:
    name = String(max_length=5, required=True)
