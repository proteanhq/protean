from protean import Domain, Index
from protean.fields import String

domain = Domain(name="Shop")


@domain.aggregate(
    indexes=[
        Index.from_sql(
            "sqlite",
            'CREATE INDEX ix_order_raw ON "order" (lower(name))',
            name="ix_order_raw",
        ),
    ]
)
class Order:
    name = String(max_length=50)
