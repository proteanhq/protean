from protean import Aggregate, Domain, Index
from protean.fields import Integer, String

domain = Domain(name="Shop")


class Product(
    Aggregate,
    indexes=[Index("price", desc=["price"], name="ix_product_price_desc")],
):
    name = String(max_length=50)
    price = Integer()
