"""``Domain.dispatch()`` delegates to ``QueryProcessor``, so most tests reach it through the domain."""

import pytest

from protean import Projection, Query, QueryHandler
from protean.exceptions import IncorrectUsageError
from protean.fields import auto, field
from protean.utils.mixins import read


class OrderSummary(Projection):
    order_id: str = auto(identifier=True)
    customer_name: str | None = field(max_length=100, default=None)
    status: str | None = field(max_length=20, default=None)
    total_amount: float | None = None


class GetOrdersByCustomer(Query, part_of=OrderSummary):
    customer_id: str


class GetOrderById(Query, part_of=OrderSummary):
    order_id: str


class OrderSummaryQueryHandler(QueryHandler, part_of=OrderSummary):
    @read(GetOrdersByCustomer)
    def get_by_customer(self, query: GetOrdersByCustomer):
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
    def get_by_id(self, query: GetOrderById):
        return {"order_id": query.order_id, "status": "shipped"}


class OrphanQuery(Query):
    value: str | None = None


class ProductCatalog(Projection):
    product_id: str = auto(identifier=True)
    name: str | None = field(max_length=200, default=None)


class SearchProducts(Query, part_of=ProductCatalog):
    keyword: str


class TestQueryProcessorDispatch:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(OrderSummary)
        test_domain.register(GetOrdersByCustomer)
        test_domain.register(GetOrderById)
        test_domain.register(OrderSummaryQueryHandler)
        test_domain.init(traverse=False)

    def test_dispatch_routes_query_to_handler_and_returns_result(self, test_domain):
        result = test_domain.dispatch(GetOrdersByCustomer(customer_id="cust-42"))

        assert isinstance(result, list)
        assert len(result) == 2
        assert all(r["customer_id"] == "cust-42" for r in result)

    def test_dispatch_rejects_non_query_object(self, test_domain):
        with pytest.raises(IncorrectUsageError, match="is not a Query"):
            test_domain.dispatch("not a query")

    def test_dispatch_rejects_unregistered_query(self, test_domain):
        with pytest.raises(IncorrectUsageError, match="is not registered"):
            test_domain.dispatch(OrphanQuery(value="test"))

    def test_dispatch_rejects_query_without_handler(self, test_domain):
        test_domain.register(ProductCatalog)
        test_domain.register(SearchProducts)
        test_domain.init(traverse=False)

        with pytest.raises(IncorrectUsageError, match="No Query Handler registered"):
            test_domain.dispatch(SearchProducts(keyword="widgets"))


class TestQueryProcessorHandlerFor:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(OrderSummary)
        test_domain.register(GetOrdersByCustomer)
        test_domain.register(GetOrderById)
        test_domain.register(OrderSummaryQueryHandler)
        test_domain.init(traverse=False)

    def test_handler_for_returns_handler_class(self, test_domain):
        query = GetOrdersByCustomer(customer_id="cust-1")
        handler_cls = test_domain._query_processor.handler_for(query)

        assert handler_cls is OrderSummaryQueryHandler

    def test_handler_for_returns_none_when_no_handler(self, test_domain):
        test_domain.register(ProductCatalog)
        test_domain.register(SearchProducts)
        test_domain.init(traverse=False)

        handler_cls = test_domain._query_processor.handler_for(
            SearchProducts(keyword="widgets")
        )
        assert handler_cls is None
