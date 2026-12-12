from protean import Domain, Index
from protean.core.database_model import BaseDatabaseModel
from protean.fields import Integer, String

domain = Domain(name="Shop")


@domain.aggregate(
    indexes=[
        Index("price", desc=["price"], name="ix_product_price_desc"),
    ]
)
class Product:
    name = String(max_length=100)
    price = Integer()


@domain.database_model(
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
)
class ProductModel(BaseDatabaseModel):
    pass
