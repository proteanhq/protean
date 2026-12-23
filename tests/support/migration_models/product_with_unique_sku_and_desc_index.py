from protean import Aggregate, Index
from protean.fields import Integer, String


class Product(
    Aggregate,
    indexes=[Index("price", desc=["price"], name="ix_product_price_desc")],
):
    name = String(max_length=50)
    sku = String(max_length=20, unique=True)
    price = Integer()
