"""Define queries that read the OrderSummary projection.

Usage:
    query = GetOrderById(order_id="ORD-1")
    # answered by a query handler: domain.dispatch(query)
"""

from protean import Domain
from protean.fields import Decimal, Identifier, Integer, String

domain = Domain()


@domain.projection
class OrderSummary:
    """A read model of a customer's order."""

    order_id: Identifier(identifier=True)
    customer_name: String(max_length=100)
    status: String(max_length=20)
    total_amount: Decimal(precision=19, scale=4, default=0)


@domain.query(part_of="OrderSummary")
class GetOrderById:
    """Fetch one order summary by its identifier."""

    order_id: Identifier(required=True)


@domain.query(part_of="OrderSummary")
class SearchOrders:
    """Search order summaries one page at a time."""

    status: String()
    customer_name: String()
    page: Integer(default=1)
    page_size: Integer(default=20)


if __name__ == "__main__":
    domain.init(traverse=False)

    by_id = GetOrderById(order_id="ORD-1")
    print("lookup:", by_id.order_id)

    search = SearchOrders(status="placed")
    print("search defaults:", search.page, search.page_size)
