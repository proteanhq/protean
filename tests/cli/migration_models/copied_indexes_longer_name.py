from protean import Aggregate, DatabaseModel, Domain, Index
from protean.fields import field

domain = Domain(name="Shop")


class Product(
    Aggregate,
    indexes=[
        Index("price", desc=["price"], name="ix_product_price_desc"),
    ],
):
    name: str | None = field(max_length=100, default=None)
    price: int | None = None


class ProductModel(
    DatabaseModel,
    part_of=Product,
    indexes=[
        Index.from_sql(
            "sqlite",
            "CREATE INDEX ix_product_raw ON product (lower(name))",
            name="ix_product_raw",
        ),
        Index.from_sql(
            "sqlite",
            "CREATE INDEX ix_product_raw_price ON product (price)",
            name="ix_product_raw_price",
        ),
    ],
):
    pass
