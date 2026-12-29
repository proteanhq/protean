from typing import Any

from protean import Aggregate, DatabaseModel, Domain, Index
from protean.fields import field

domain = Domain(name="Ordering")


# --8<-- [start:from_sql]
class Order(Aggregate):
    data: dict[str, Any] | list[Any] = field(default_factory=dict)


class OrderModel(
    DatabaseModel,
    part_of=Order,
    indexes=[
        Index.from_sql(
            "postgresql",
            'CREATE INDEX ix_order_data_gin ON "order" USING gin (data jsonb_path_ops)',
        ),
    ],
):
    pass


# --8<-- [end:from_sql]

domain.init()
