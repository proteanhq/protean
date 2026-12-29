from protean import Projection, Query, QueryHandler
from protean.fields import auto, field
from protean.utils.mixins import read


class OrderSummary(Projection):
    order_id: str = auto(identifier=True)
    customer_name: str | None = field(max_length=100, default=None)
    status: str | None = field(max_length=20, default=None)
    total_amount: float | None = None


class ProductCatalog(Projection):
    product_id: str = auto(identifier=True)
    name: str | None = field(max_length=200, default=None)
    category: str | None = field(max_length=50, default=None)


class GetOrdersByCustomer(Query):
    customer_id: str
    status: str | None = None
    page: int = 1
    page_size: int = 20


class GetOrderById(Query):
    order_id: str


class SearchProducts(Query):
    keyword: str
    category: str | None = None


class OrderSummaryQueryHandler(QueryHandler):
    @read(GetOrdersByCustomer)
    def get_by_customer(self, query):
        return [
            {
                "order_id": "order-1",
                "customer_id": query.customer_id,
                "status": "shipped",
            },
            {
                "order_id": "order-2",
                "customer_id": query.customer_id,
                "status": "pending",
            },
        ]

    @read(GetOrderById)
    def get_by_id(self, query):
        return {"order_id": query.order_id, "status": "shipped"}
