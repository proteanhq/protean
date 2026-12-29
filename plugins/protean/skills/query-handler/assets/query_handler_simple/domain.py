"""Answer queries from the OrderSummary projection with a query handler.

Usage:
    order = domain.dispatch(GetOrderById(order_id="ORD-1"))
    placed = domain.dispatch(ListOrdersByStatus(status="placed"))
"""

from decimal import Decimal

from protean import Domain, Projection, Query, QueryHandler, current_domain, read
from protean.fields import field

domain = Domain()


class OrderSummary(Projection):
    """A read model of a customer's order."""

    order_id: str = field(identifier=True, max_length=36)
    customer_id: str | None = None
    status: str | None = field(max_length=20, default=None)
    total_amount: Decimal = field(precision=19, scale=4, default=Decimal(0))


class GetOrderById(Query, part_of="OrderSummary"):
    """Fetch one order summary by its identifier."""

    order_id: str


class ListOrdersByStatus(Query, part_of="OrderSummary"):
    """List the order summaries in one status."""

    status: str = field(max_length=20)


class OrderQueryHandler(QueryHandler, part_of="OrderSummary"):
    """Answers the queries that read OrderSummary."""

    @read(GetOrderById)
    def get_by_id(self, query: GetOrderById):
        return current_domain.view_for(OrderSummary).get(query.order_id)

    @read(ListOrdersByStatus)
    def list_by_status(self, query: ListOrdersByStatus):
        view = current_domain.view_for(OrderSummary)
        return view.query.filter(status=query.status).all().items


domain.init()


if __name__ == "__main__":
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
