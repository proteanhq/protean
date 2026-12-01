"""Answer queries from the OrderSummary projection with a query handler.

Usage:
    order = domain.dispatch(GetOrderById(order_id="ORD-1"))
    placed = domain.dispatch(ListOrdersByStatus(status="placed"))
"""

from protean import Domain, current_domain, read
from protean.fields import Decimal, Identifier, Integer, String

domain = Domain()


@domain.projection
class OrderSummary:
    """A read model of a customer's order."""

    order_id: Identifier(identifier=True)
    customer_id: Identifier()
    status: String(max_length=20)
    total_amount: Decimal(precision=19, scale=4, default=0)


@domain.query(part_of="OrderSummary")
class GetOrderById:
    """Fetch one order summary by its identifier."""

    order_id: Identifier(required=True)


@domain.query(part_of="OrderSummary")
class ListOrdersByStatus:
    """List the order summaries in one status."""

    status: String(required=True)


@domain.query_handler(part_of="OrderSummary")
class OrderQueryHandler:
    """Answers the queries that read OrderSummary."""

    @read(GetOrderById)
    def get_by_id(self, query: GetOrderById):
        return current_domain.view_for(OrderSummary).get(query.order_id)

    @read(ListOrdersByStatus)
    def list_by_status(self, query: ListOrdersByStatus):
        view = current_domain.view_for(OrderSummary)
        return view.query.filter(status=query.status).all().items


if __name__ == "__main__":
    domain.init(traverse=False)

    with domain.domain_context():
        # A projector fills the read model from events. This example adds the
        # records directly.
        repo = current_domain.repository_for(OrderSummary)
        repo.add(OrderSummary(order_id="ORD-1", status="placed", total_amount=100))
        repo.add(OrderSummary(order_id="ORD-2", status="shipped", total_amount=200))
        repo.add(OrderSummary(order_id="ORD-3", status="placed", total_amount=300))

        one = domain.dispatch(GetOrderById(order_id="ORD-1"))
        print("get_by_id:", one.order_id, one.status)

        placed = domain.dispatch(ListOrdersByStatus(status="placed"))
        print("placed count:", len(placed))
