from typing import TypeVar

from protean.core.projection import BaseProjection
from protean.core.query import BaseQuery
from protean.fields import Identifier, Integer

T = TypeVar("T")


class OrderSummary(BaseProjection):
    order_id = Identifier(identifier=True)


class GetOrder(BaseQuery[OrderSummary], part_of="OrderSummary"):
    order_id = Identifier()


class Paged(BaseQuery[T], abstract=True):
    page = Integer()


def paged_summaries() -> type:
    return Paged[OrderSummary]
