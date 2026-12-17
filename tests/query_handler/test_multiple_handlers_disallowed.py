import re

import pytest

from protean import Projection, Query, QueryHandler
from protean.exceptions import IncorrectUsageError, NotSupportedError
from protean.fields import Float, Identifier, String
from protean.utils.mixins import read


class OrderSummary(Projection):
    order_id = Identifier(identifier=True)
    customer_name = String(max_length=100)
    total_amount = Float()


class GetOrdersByCustomer(Query):
    customer_id = Identifier(required=True)


class TestMultipleHandlersDisallowed:
    def test_two_methods_for_same_query_in_one_handler(self, test_domain):
        test_domain.register(OrderSummary)
        test_domain.register(GetOrdersByCustomer, part_of=OrderSummary)

        class DuplicateHandler(QueryHandler, part_of=OrderSummary):
            @read(GetOrdersByCustomer)
            def method_one(self, query):
                return []

            @read(GetOrdersByCustomer)
            def method_two(self, query):
                return []

        test_domain.register(DuplicateHandler)

        with pytest.raises(
            NotSupportedError,
            match="cannot be handled by multiple handlers",
        ):
            test_domain.init(traverse=False)

    def test_two_handler_classes_for_same_query(self, test_domain):
        test_domain.register(OrderSummary)
        test_domain.register(GetOrdersByCustomer, part_of=OrderSummary)

        class FirstHandler(QueryHandler, part_of=OrderSummary):
            @read(GetOrdersByCustomer)
            def by_customer(self, query):
                return []

        class SecondHandler(QueryHandler, part_of=OrderSummary):
            @read(GetOrdersByCustomer)
            def by_customer(self, query):
                return []

        test_domain.register(FirstHandler)
        test_domain.register(SecondHandler)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert exc.value.args[0] == (
            "Queries cannot be handled by multiple handlers: "
            f"{GetOrdersByCustomer.__type__}"
        )

    def test_check_reports_two_handler_classes_for_same_query(self, test_domain):
        test_domain.register(OrderSummary)
        test_domain.register(GetOrdersByCustomer, part_of=OrderSummary)

        class FirstHandler(QueryHandler, part_of=OrderSummary):
            @read(GetOrdersByCustomer)
            def by_customer(self, query):
                return []

        class SecondHandler(QueryHandler, part_of=OrderSummary):
            @read(GetOrdersByCustomer)
            def by_customer(self, query):
                return []

        test_domain.register(FirstHandler)
        test_domain.register(SecondHandler)

        report = test_domain.check(traverse=False)

        assert report["status"] == "fail"
        assert report["errors"] == [
            {
                "code": "IncorrectUsageError",
                "element": "_validate_unique_query_handlers",
                "level": "error",
                "message": (
                    "Queries cannot be handled by multiple handlers: "
                    f"{GetOrdersByCustomer.__type__}"
                ),
            }
        ]

    def test_message_lists_every_duplicated_query_sorted(self, test_domain):
        class ZListOrders(Query, part_of=OrderSummary):
            customer_id = Identifier(required=True)

        class AGetOrder(Query, part_of=OrderSummary):
            order_id = Identifier(required=True)

        test_domain.register(OrderSummary)
        # The handlers read ZListOrders first, so only sorting puts AGetOrder first.
        test_domain.register(ZListOrders)
        test_domain.register(AGetOrder)

        class FirstHandler(QueryHandler, part_of=OrderSummary):
            @read(ZListOrders)
            def fetch_orders(self, query):
                return []

            @read(AGetOrder)
            def get_order(self, query):
                return None

        class SecondHandler(QueryHandler, part_of=OrderSummary):
            @read(ZListOrders)
            def fetch_orders(self, query):
                return []

            @read(AGetOrder)
            def get_order(self, query):
                return None

        class ThirdHandler(QueryHandler, part_of=OrderSummary):
            @read(ZListOrders)
            def fetch_orders(self, query):
                return []

        test_domain.register(FirstHandler)
        test_domain.register(SecondHandler)
        test_domain.register(ThirdHandler)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert exc.value.args[0] == (
            "Queries cannot be handled by multiple handlers: "
            f"{AGetOrder.__type__}, {ZListOrders.__type__}"
        )

    def test_handler_classes_for_different_queries_pass_init(self, test_domain):
        class GetOrderById(Query, part_of=OrderSummary):
            order_id = Identifier(required=True)

        test_domain.register(OrderSummary)
        test_domain.register(GetOrdersByCustomer, part_of=OrderSummary)
        test_domain.register(GetOrderById)

        class CustomerHandler(QueryHandler, part_of=OrderSummary):
            @read(GetOrdersByCustomer)
            def by_customer(self, query):
                return []

        class OrderHandler(QueryHandler, part_of=OrderSummary):
            @read(GetOrderById)
            def by_id(self, query):
                return None

        test_domain.register(CustomerHandler)
        test_domain.register(OrderHandler)

        test_domain.init(traverse=False)

        assert test_domain.check(traverse=False)["errors"] == []

    def test_dispatching_an_unread_query_leaves_the_handler_map_unchanged(
        self, test_domain
    ):
        """Dispatching an unread query adds no key to the handler map (#2448)."""

        class GetOrderById(Query, part_of=OrderSummary):
            order_id = Identifier(required=True)

        test_domain.register(OrderSummary)
        test_domain.register(GetOrdersByCustomer, part_of=OrderSummary)
        test_domain.register(GetOrderById)

        class OrderHandler(QueryHandler, part_of=OrderSummary):
            @read(GetOrderById)
            def by_id(self, query):
                return None

        class CustomerHandler(QueryHandler, part_of=OrderSummary):
            @read(GetOrdersByCustomer)
            def by_customer(self, query):
                return ["customer-orders"]

        test_domain.register(OrderHandler)
        test_domain.register(CustomerHandler)
        test_domain.init(traverse=False)

        query = GetOrdersByCustomer(customer_id="c1")
        with pytest.raises(
            IncorrectUsageError,
            match=f"^{re.escape('`OrderHandler` has no handler method for `GetOrdersByCustomer`')}$",
        ):
            OrderHandler._handle(query)

        assert set(OrderHandler._handlers) == {GetOrderById.__type__}
        assert test_domain._query_processor.handler_for(query) is CustomerHandler
        assert test_domain.dispatch(query) == ["customer-orders"]
        assert test_domain.check(traverse=False)["errors"] == []
