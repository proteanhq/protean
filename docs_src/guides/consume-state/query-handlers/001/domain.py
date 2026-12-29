# --8<-- [start:handler]
from protean import Domain, Projection, Query, QueryHandler, current_domain, read
from protean.fields import auto, field

domain = Domain(name="Orders")


# --8<-- [start:query]
class OrderSummary(Projection):
    order_id: str = auto(identifier=True)
    customer_id: str | None = None
    customer_name: str | None = field(max_length=100, default=None)
    status: str | None = field(max_length=20, default=None)
    total_amount: float | None = None


class GetOrdersByCustomer(Query, part_of=OrderSummary):
    customer_id: str
    status: str | None = None
    page: int = 1
    page_size: int = 20


# --8<-- [end:query]


class GetOrderById(Query, part_of=OrderSummary):
    order_id: str


class OrderSummaryQueryHandler(QueryHandler, part_of=OrderSummary):
    @read(GetOrdersByCustomer)
    def get_by_customer(self, query):
        view = current_domain.view_for(OrderSummary)
        results = view.query.filter(customer_id=query.customer_id)
        if query.status:
            results = results.filter(status=query.status)
        return results.all()

    @read(GetOrderById)
    def get_by_id(self, query):
        view = current_domain.view_for(OrderSummary)
        return view.get(query.order_id)


# --8<-- [end:handler]


# --8<-- [start:dispatch]
domain.init()

with domain.domain_context():
    # Records a projector has already written
    repo = domain.repository_for(OrderSummary)
    for order_id, status in (("order-1", "shipped"), ("order-2", "pending")):
        repo.add(
            OrderSummary(
                order_id=order_id,
                customer_id="cust-123",
                customer_name="Ann",
                status=status,
                total_amount=42.0,
            )
        )

    # From an API endpoint or application layer
    result = domain.dispatch(
        GetOrdersByCustomer(customer_id="cust-123", status="shipped")
    )
# --8<-- [end:dispatch]
