# ``domain.dispatch()`` is the read-side counterpart of ``domain.process()``.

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
    status = String()


class GetOrderById(Query, part_of=OrderSummary):
    order_id = Identifier(required=True)


class OrderSummaryQueryHandler(QueryHandler, part_of=OrderSummary):
    @read(GetOrdersByCustomer)
    def get_by_customer(self, query):
        results = [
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
        if query.status:
            results = [r for r in results if r["status"] == query.status]
        return results

    @read(GetOrderById)
    def get_by_id(self, query):
        return {"order_id": query.order_id, "status": "shipped"}


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(OrderSummary)
    test_domain.register(GetOrdersByCustomer)
    test_domain.register(GetOrderById)
    test_domain.register(OrderSummaryQueryHandler)
    test_domain.init(traverse=False)


class TestDispatchBasic:
    def test_dispatch_routes_to_handler(self, test_domain):
        result = test_domain.dispatch(GetOrdersByCustomer(customer_id="cust-123"))
        assert isinstance(result, list)
        assert len(result) == 2
        assert all(r["customer_id"] == "cust-123" for r in result)

    def test_dispatch_with_filter_parameters(self, test_domain):
        result = test_domain.dispatch(
            GetOrdersByCustomer(customer_id="cust-123", status="shipped")
        )
        assert len(result) == 1
        assert result[0]["status"] == "shipped"

    def test_dispatch_different_queries(self, test_domain):
        result1 = test_domain.dispatch(GetOrdersByCustomer(customer_id="cust-1"))
        result2 = test_domain.dispatch(GetOrderById(order_id="order-1"))
        assert isinstance(result1, list)
        assert isinstance(result2, dict)

    def test_dispatch_returns_handler_result(self, test_domain):
        result = test_domain.dispatch(GetOrderById(order_id="order-99"))
        assert result == {"order_id": "order-99", "status": "shipped"}


class GetOrderSummary(Query, part_of=OrderSummary):
    order_id = Identifier(required=True)


class ViewBasedHandler(QueryHandler, part_of=OrderSummary):
    @read(GetOrderSummary)
    def get_summary(self, query):
        from protean.utils.globals import current_domain

        view = current_domain.view_for(OrderSummary)
        return view.get(query.order_id)


class TestDispatchWithReadView:
    def test_dispatch_with_view_for(self, test_domain):
        """A query handler method reads the record through ``current_domain.view_for``."""
        test_domain.register(GetOrderSummary)
        test_domain.register(ViewBasedHandler)
        test_domain.init(traverse=False)

        repo = test_domain.databases.repository_for(OrderSummary)
        for order_id, customer_name in [("order-1", "Alice"), ("order-2", "Bob")]:
            repo.add(
                OrderSummary(
                    order_id=order_id,
                    customer_name=customer_name,
                    status="shipped",
                    total_amount=100.0,
                )
            )

        record = test_domain.dispatch(GetOrderSummary(order_id="order-2"))
        assert isinstance(record, OrderSummary)
        assert record.order_id == "order-2"
        assert record.customer_name == "Bob"
