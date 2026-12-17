from typing import Any

from protean import Projection, Query, ValueObject
from protean.fields import Float, Identifier, Integer, String


class OrderSummary(Projection):
    order_id = Identifier(identifier=True)
    customer_name = String(max_length=100)
    status = String(max_length=20)
    total_amount = Float()


class ProductSearch(Projection):
    product_id = Identifier(identifier=True)
    name = String(max_length=200)
    category = String(max_length=50)


class Money(ValueObject):
    amount = Float(required=True)
    currency = String(max_length=3, default="USD")


class GetOrdersByCustomer(Query, part_of=OrderSummary):
    customer_id = Identifier(required=True)
    status = String()
    page = Integer(default=1)
    page_size = Integer(default=20)


class GetOrderById(Query, part_of=OrderSummary):
    order_id = Identifier(required=True)


class GetOrdersPage(Query, part_of=OrderSummary):
    """A page of a customer's orders.

    The query sets a missing page size from the page number during construction.
    """

    customer_id = Identifier(required=True)
    page = Integer(default=1)
    page_size = Integer()

    def model_post_init(self, context: Any, /) -> None:
        if self.page_size is None:
            self.page_size = 10 * self.page
