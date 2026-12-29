# --8<-- [start:typed]
from protean import Domain, Projection, Query, QueryHandler, current_domain, read
from protean.fields import auto, field

domain = Domain(name="Orders")


class OrderSummary(Projection):
    order_id: str = auto(identifier=True)
    status: str | None = field(max_length=20, default=None)
    total_amount: float | None = None


class GetOrderById(Query[OrderSummary], Query, part_of=OrderSummary):
    order_id: str


class OrderSummaryQueryHandler(QueryHandler, part_of=OrderSummary):
    @read(GetOrderById)
    def get_by_id(self, query: GetOrderById) -> OrderSummary:
        return current_domain.view_for(OrderSummary).get(query.order_id)


domain.init()

with domain.domain_context():
    domain.repository_for(OrderSummary).add(
        OrderSummary(order_id="order-1", status="shipped", total_amount=42.0)
    )

    order = domain.dispatch(GetOrderById(order_id="order-1"))
    # order is typed as OrderSummary, not Any
# --8<-- [end:typed]


# --8<-- [start:errors]
from protean.exceptions import IncorrectUsageError, ObjectNotFoundError

with domain.domain_context():
    try:
        result = domain.dispatch(GetOrderById(order_id="nonexistent"))
    except ObjectNotFoundError:
        # No projection record with this identifier
        ...
    except IncorrectUsageError:
        # Handle missing handler or unregistered query
        ...
# --8<-- [end:errors]
