import pytest

from protean import Projection, Query, QueryHandler
from protean.exceptions import IncorrectUsageError
from protean.fields import auto, field
from protean.utils.mixins import read


class OrderSummary(Projection):
    order_id: str = auto(identifier=True)
    customer_name: str | None = field(max_length=100, default=None)
    total_amount: float | None = None


class GetOrdersByCustomer(Query, part_of=OrderSummary):
    customer_id: str


class GetOrderById(Query, part_of=OrderSummary):
    order_id: str


class OrderSummaryQueryHandler(QueryHandler, part_of=OrderSummary):
    @read(GetOrdersByCustomer)
    def get_by_customer(self, query):
        return []


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(OrderSummary)
    test_domain.register(GetOrdersByCustomer)
    test_domain.register(GetOrderById)
    test_domain.register(OrderSummaryQueryHandler)
    test_domain.init(traverse=False)


class UnregisteredQuery(Query):
    value: str | None = None


class TestDispatchErrors:
    def test_dispatch_non_query_raises_error(self, test_domain):
        with pytest.raises(IncorrectUsageError, match="is not a Query"):
            test_domain.dispatch("not a query")

    def test_dispatch_non_query_dict_raises_error(self, test_domain):
        with pytest.raises(IncorrectUsageError, match="is not a Query"):
            test_domain.dispatch({"customer_id": "123"})

    def test_dispatch_unregistered_query_raises_error(self, test_domain):
        with pytest.raises(
            IncorrectUsageError,
            match="is not registered",
        ):
            test_domain.dispatch(UnregisteredQuery(value="test"))

    def test_dispatch_query_with_no_handler_raises_error(self, test_domain):
        # The fixture registers GetOrderById, and no handler method reads it.
        with pytest.raises(
            IncorrectUsageError,
            match="No Query Handler registered",
        ):
            test_domain.dispatch(GetOrderById(order_id="order-1"))
