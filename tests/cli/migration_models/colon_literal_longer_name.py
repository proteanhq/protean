from protean import Domain, Index
from protean.fields import String

domain = Domain(name="Shop")


@domain.aggregate(
    indexes=[
        Index.from_sql(
            "sqlite",
            "CREATE INDEX ix_product_tagged ON product (name) WHERE name != ':draft'",
            name="ix_product_tagged",
        ),
    ]
)
class Product:
    name = String(max_length=100)
