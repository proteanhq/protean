from protean import Aggregate
from protean.fields import field


class Product(Aggregate):
    name: str | None = field(max_length=50, default=None)
    sku: str | None = field(max_length=20, default=None)
    stock_keeping_unit_code_long_enough_to_fill_the_name: str | None = field(
        max_length=20, unique=True, default=None
    )
