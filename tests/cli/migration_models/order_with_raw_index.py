from protean import Aggregate, DatabaseModel, Domain, Index
from protean.fields import String

domain = Domain(name="Shop")


class Order(Aggregate):
    name = String(max_length=50)


class OrderModel(
    DatabaseModel,
    part_of=Order,
    indexes=[
        Index.from_sql(
            "sqlite",
            'CREATE INDEX ix_order_raw ON "order" (lower(name))',
            name="ix_order_raw",
        ),
    ],
):
    pass
