from typing import TypeVar

from protean import Projection, Query
from protean.fields import Identifier, Integer

T = TypeVar("T")


class OrderSummary(Projection):
    order_id = Identifier(identifier=True)


class GetOrder(Query[OrderSummary], part_of="OrderSummary"):
    order_id = Identifier()


class Paged(Query[T], abstract=True):
    page = Integer()


def paged_summaries() -> type:
    return Paged[OrderSummary]
