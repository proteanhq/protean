from typing import TypeVar

from protean import Projection, Query
from protean.fields import auto

T = TypeVar("T")


class OrderSummary(Projection):
    order_id: str = auto(identifier=True)


class GetOrder(Query[OrderSummary], part_of="OrderSummary"):
    order_id: str | None = None


class Paged(Query[T], abstract=True):
    page: int | None = None


def paged_summaries() -> type:
    return Paged[OrderSummary]
