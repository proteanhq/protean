from protean import Aggregate, DatabaseModel, Domain, Index
from protean.fields import String

domain = Domain(name="Shop")


class Product(Aggregate):
    name = String(max_length=50)


class ProductModel(
    DatabaseModel,
    part_of=Product,
    indexes=[
        Index.from_sql(
            "sqlite", "CREATE UNIQUE INDEX ix_product_raw ON product (name)"
        ),
    ],
):
    pass
