from protean import Aggregate, Index
from protean.fields import field


class Product(
    Aggregate,
    indexes=[Index("price", desc=["price"], name="ix_product_price_desc")],
):
    name: str | None = field(max_length=50, default=None)
    sku: str | None = field(max_length=20, unique=True, default=None)
    price: int | None = None
