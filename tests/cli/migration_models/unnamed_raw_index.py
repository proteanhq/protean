from protean import Domain, Index
from protean.fields import String

domain = Domain(name="Shop")


@domain.aggregate(
    indexes=[
        Index.from_sql(
            "sqlite", "CREATE UNIQUE INDEX ix_product_raw ON product (name)"
        ),
    ]
)
class Product:
    name = String(max_length=50)
