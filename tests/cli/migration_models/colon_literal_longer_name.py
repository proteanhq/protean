from protean import Aggregate, Domain, Index
from protean.fields import String

domain = Domain(name="Shop")


class Product(
    Aggregate,
    indexes=[
        Index.from_sql(
            "sqlite",
            "CREATE INDEX ix_product_tagged ON product (name) WHERE name != ':draft'",
            name="ix_product_tagged",
        ),
    ],
):
    name = String(max_length=100)
