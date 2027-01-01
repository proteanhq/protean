"""Fixture: fields in a class resolve to correct types via attribute access."""

from protean import Aggregate
from protean.fields import field


class Order(Aggregate):
    customer_name: str = field(max_length=100)
    quantity: int | None = field(min_value=1, default=None)
    price: float | None = field(min_value=0, default=None)
    is_active: bool = True


order = Order()  # type: ignore[call-arg]
reveal_type(order.customer_name)  # E: Revealed type is "builtins.str"
reveal_type(order.quantity)  # E: Revealed type is "builtins.int | None"
reveal_type(order.price)  # E: Revealed type is "builtins.float | None"
reveal_type(order.is_active)  # E: Revealed type is "builtins.bool"
