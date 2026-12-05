from protean import Domain, Index
from protean.fields import Integer, String

domain = Domain(name="Shop")


@domain.aggregate(
    indexes=[Index("price", desc=["price"], name="ix_product_price_desc")]
)
class Product:
    name = String(max_length=50)
    price = Integer()
