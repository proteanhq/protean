"""Define queries that read the OrderSummary projection.

Usage:
    query = GetOrderById(order_id="ORD-1")
    # answered by a query handler: domain.dispatch(query)
"""

from protean import Domain, Projection, Query
from protean.fields import Decimal, Identifier, Integer, String

domain = Domain()


class OrderSummary(Projection):
    """A read model of a customer's order."""

    order_id: Identifier(identifier=True)
    customer_name: String(max_length=100)
    status: String(max_length=20)
    total_amount: Decimal(precision=19, scale=4, default=0)


class GetOrderById(Query, part_of="OrderSummary"):
    """Fetch one order summary by its identifier."""

    order_id: Identifier(required=True)


class SearchOrders(Query, part_of="OrderSummary"):
    """Search order summaries one page at a time."""

    status: String()
    customer_name: String()
    page: Integer(default=1)
    page_size: Integer(default=20)


domain.init()


if __name__ == "__main__":
    by_id = GetOrderById(order_id="ORD-1")
    print("lookup:", by_id.order_id)

    search = SearchOrders(status="placed")
    print("search defaults:", search.page, search.page_size)
