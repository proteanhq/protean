"""Define queries that read the OrderSummary projection.

Usage:
    query = GetOrderById(order_id="ORD-1")
    # answered by a query handler: domain.dispatch(query)
"""

from decimal import Decimal

from protean import Domain, Projection, Query
from protean.fields import field

domain = Domain()


class OrderSummary(Projection):
    """A read model of a customer's order."""

    order_id: str = field(identifier=True, max_length=36)
    customer_name: str | None = field(max_length=100, default=None)
    status: str | None = field(max_length=20, default=None)
    total_amount: Decimal = field(precision=19, scale=4, default=Decimal(0))


class GetOrderById(Query, part_of="OrderSummary"):
    """Fetch one order summary by its identifier."""

    order_id: str


class SearchOrders(Query, part_of="OrderSummary"):
    """Search order summaries one page at a time."""

    status: str | None = field(max_length=20, default=None)
    customer_name: str | None = field(max_length=100, default=None)
    page: int = 1
    page_size: int = 20


domain.init()


if __name__ == "__main__":
    by_id = GetOrderById(order_id="ORD-1")
    print("lookup:", by_id.order_id)

    search = SearchOrders(status="placed")
    print("search defaults:", search.page, search.page_size)
