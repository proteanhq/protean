from protean import Projection, Query, QueryHandler
from protean.fields import Float, Identifier, Integer, String
from protean.utils.mixins import read


class OrderSummary(Projection):
    order_id = Identifier(identifier=True)
    customer_name = String(max_length=100)
    status = String(max_length=20)
    total_amount = Float()


class ProductCatalog(Projection):
    product_id = Identifier(identifier=True)
    name = String(max_length=200)
    category = String(max_length=50)


class GetOrdersByCustomer(Query):
    customer_id = Identifier(required=True)
    status = String()
    page = Integer(default=1)
    page_size = Integer(default=20)


class GetOrderById(Query):
    order_id = Identifier(required=True)


class SearchProducts(Query):
    keyword = String(required=True)
    category = String()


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
