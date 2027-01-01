from protean.core.aggregate import BaseAggregate

from protean.fields import String


class Order(BaseAggregate):
    name = String()


# ruff: noqa: I001
