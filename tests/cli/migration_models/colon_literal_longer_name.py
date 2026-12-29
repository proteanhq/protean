from protean import Aggregate, DatabaseModel, Domain, Index
from protean.fields import field

domain = Domain(name="Shop")


class Product(Aggregate):
    name: str | None = field(max_length=100, default=None)


class ProductModel(
    DatabaseModel,
    part_of=Product,
    indexes=[
        Index.from_sql(
            "sqlite",
            "CREATE INDEX ix_product_tagged ON product (name) WHERE name != ':draft'",
            name="ix_product_tagged",
        ),
    ],
):
    pass
