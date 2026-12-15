from protean import Aggregate, DatabaseModel, Domain, Index
from protean.fields import String

domain = Domain(name="Shop")


class Product(Aggregate):
    name = String(max_length=100)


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
