from protean import Aggregate, Domain, Index
from protean.fields import field

domain = Domain(name="Shop")


class Product(
    Aggregate,
    indexes=[Index("price", desc=["price"], name="ix_product_price_desc")],
):
    name: str | None = field(max_length=50, default=None)
    price: int | None = None
