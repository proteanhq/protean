# ruff: noqa: F401, I001
from typing import Any

from protean.core.aggregate import BaseAggregate

from protean.core.entity import BaseEntity


class Order(BaseAggregate):
    pass


class Line(BaseEntity):
    pass
