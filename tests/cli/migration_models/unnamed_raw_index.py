from protean import Aggregate, Domain, Index
from protean.fields import String

domain = Domain(name="Shop")


class Product(
    Aggregate,
    indexes=[
        Index.from_sql(
            "sqlite", "CREATE UNIQUE INDEX ix_product_raw ON product (name)"
        ),
    ],
):
    name = String(max_length=50)
