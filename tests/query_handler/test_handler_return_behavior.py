import pytest

from protean import Projection, Query, QueryHandler
from protean.fields import Float, Identifier, String
from protean.utils.mixins import read


class OrderSummary(Projection):
    order_id = Identifier(identifier=True)
    customer_name = String(max_length=100)
    status = String(max_length=20)
    total_amount = Float()


class GetOrdersByCustomer(Query, part_of=OrderSummary):
    customer_id = Identifier(required=True)


class GetOrderCount(Query, part_of=OrderSummary):
    customer_id = Identifier(required=True)


class GetOrderById(Query, part_of=OrderSummary):
    order_id = Identifier(required=True)


class OrderSummaryQueryHandler(QueryHandler, part_of=OrderSummary):
    @read(GetOrdersByCustomer)
    def get_by_customer(self, query):
        return [
            {"order_id": "order-1", "customer_id": query.customer_id},
            {"order_id": "order-2", "customer_id": query.customer_id},
        ]

    @read(GetOrderCount)
    def get_count(self, query):
        return 42

    @read(GetOrderById)
    def get_by_id(self, query):
        return None


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(OrderSummary)
    test_domain.register(GetOrdersByCustomer)
    test_domain.register(GetOrderCount)
    test_domain.register(GetOrderById)
    test_domain.register(OrderSummaryQueryHandler)
    test_domain.init(traverse=False)


class TestReturnValuePassThrough:
    def test_list_return_value(self):
        result = OrderSummaryQueryHandler._handle(
            GetOrdersByCustomer(customer_id="cust-1")
        )
        assert isinstance(result, list)
        assert len(result) == 2
        assert result[0]["customer_id"] == "cust-1"

    def test_integer_return_value(self):
        result = OrderSummaryQueryHandler._handle(GetOrderCount(customer_id="cust-1"))
        assert result == 42

    def test_none_return_value(self):
        result = OrderSummaryQueryHandler._handle(GetOrderById(order_id="nonexistent"))
        assert result is None

    def test_return_value_passes_through_dispatch(self, test_domain):
        result = test_domain.dispatch(GetOrdersByCustomer(customer_id="cust-1"))
        assert isinstance(result, list)
        assert len(result) == 2

    def test_dispatch_returns_integer(self, test_domain):
        result = test_domain.dispatch(GetOrderCount(customer_id="cust-1"))
        assert result == 42

    def test_dispatch_returns_none(self, test_domain):
        result = test_domain.dispatch(GetOrderById(order_id="nonexistent"))
        assert result is None
