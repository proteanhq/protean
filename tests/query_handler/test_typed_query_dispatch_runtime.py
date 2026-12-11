"""A ``BaseQuery[Result]`` subclass behaves at runtime like a bare ``BaseQuery`` subclass.

The result type exists only for type checkers.
"""

from protean.core.projection import BaseProjection
from protean.core.query import BaseQuery
from protean.core.query_handler import BaseQueryHandler
from protean.fields import Identifier, String
from protean.utils.mixins import read


class OrderSummary(BaseProjection):
    order_id = Identifier(identifier=True)
    status = String(max_length=20)


class GetTypedOrder(BaseQuery[OrderSummary]):
    order_id = Identifier(required=True)


class GetUntypedOrder(BaseQuery):
    order_id = Identifier(required=True)


class OrderSummaryQueryHandler(BaseQueryHandler):
    @read(GetTypedOrder)
    def get_typed(self, query):
        # Python ignores the declared result type at runtime. The domain author
        # makes the handler return that type.
        return OrderSummary(order_id=query.order_id, status="shipped")

    @read(GetUntypedOrder)
    def get_untyped(self, query):
        return {"order_id": query.order_id, "status": "pending"}


def _register(test_domain):
    test_domain.register(OrderSummary)
    test_domain.register(GetTypedOrder, part_of=OrderSummary)
    test_domain.register(GetUntypedOrder, part_of=OrderSummary)
    test_domain.register(OrderSummaryQueryHandler, part_of=OrderSummary)
    test_domain.init(traverse=False)


class TestTypedQueryRuntime:
    def test_typed_query_has_declared_fields(self):
        assert list(GetTypedOrder.model_fields) == ["order_id"]
        assert list(GetUntypedOrder.model_fields) == ["order_id"]
        assert list(GetTypedOrder.__container_fields__) == ["order_id"]
        assert list(GetUntypedOrder.__container_fields__) == ["order_id"]

    def test_typed_query_instantiates(self, test_domain):
        _register(test_domain)

        query = GetTypedOrder(order_id="order-1")
        assert query.order_id == "order-1"
        assert query.payload == {"order_id": "order-1"}

    def test_typed_query_dispatches(self, test_domain):
        _register(test_domain)

        typed_result = test_domain.dispatch(GetTypedOrder(order_id="order-1"))
        untyped_result = test_domain.dispatch(GetUntypedOrder(order_id="order-2"))

        assert isinstance(typed_result, OrderSummary)
        assert typed_result.order_id == "order-1"
        assert typed_result.status == "shipped"
        assert untyped_result == {"order_id": "order-2", "status": "pending"}
