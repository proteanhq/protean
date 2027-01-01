"""Doc."""

from protean.core.aggregate import BaseAggregate

from protean.fields import DateTime, String

from protean import Domain


class Order(BaseAggregate):
    placed_at = DateTime()
    name = String()


# ruff: noqa: F401, I001
