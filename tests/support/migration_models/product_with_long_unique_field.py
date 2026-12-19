from protean import Aggregate
from protean.fields import String


class Product(Aggregate):
    name = String(max_length=50)
    sku = String(max_length=20)
    stock_keeping_unit_code_long_enough_to_fill_the_name = String(
        max_length=20, unique=True
    )
