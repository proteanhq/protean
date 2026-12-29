from protean import Aggregate, DatabaseModel, Domain, Index
from protean.fields import field

domain = Domain(name="Shop")


class Product(Aggregate):
    name: str | None = field(max_length=50, default=None)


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
