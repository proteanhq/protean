from typing import Any

from protean import Projection, Query, ValueObject
from protean.fields import auto, field


class OrderSummary(Projection):
    order_id: str = auto(identifier=True)
    customer_name: str | None = field(max_length=100, default=None)
    status: str | None = field(max_length=20, default=None)
    total_amount: float | None = None


class ProductSearch(Projection):
    product_id: str = auto(identifier=True)
    name: str | None = field(max_length=200, default=None)
    category: str | None = field(max_length=50, default=None)


class Money(ValueObject):
    amount: float
    currency: str = field(max_length=3, default="USD")


class GetOrdersByCustomer(Query, part_of=OrderSummary):
    customer_id: str
    status: str | None = None
    page: int = 1
    page_size: int = 20


class GetOrderById(Query, part_of=OrderSummary):
    order_id: str


class GetOrdersPage(Query, part_of=OrderSummary):
    """A page of a customer's orders.

    The query sets a missing page size from the page number during construction.
    """

    customer_id: str
    page: int = 1
    page_size: int | None = None

    def model_post_init(self, context: Any, /) -> None:
        if self.page_size is None:
            self.page_size = 10 * self.page
