from protean import Aggregate, Domain, Index
from protean.fields import String

domain = Domain(name="Shop")


class Order(
    Aggregate,
    indexes=[
        Index.from_sql(
            "sqlite",
            'CREATE INDEX ix_order_raw ON "order" (lower(name))',
            name="ix_order_raw",
        ),
    ],
):
    name = String(max_length=50)
