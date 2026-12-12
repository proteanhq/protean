from protean import Domain, Index
from protean.core.database_model import BaseDatabaseModel
from protean.fields import String

domain = Domain(name="Shop")


@domain.aggregate
class Order:
    name = String(max_length=50)


@domain.database_model(
    part_of=Order,
    indexes=[
        Index.from_sql(
            "sqlite",
            'CREATE INDEX ix_order_raw ON "order" (lower(name))',
            name="ix_order_raw",
        ),
    ],
)
class OrderModel(BaseDatabaseModel):
    pass
