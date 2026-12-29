# --8<-- [start:full]
from protean import Aggregate, Domain, Entity
from protean.fields import field

domain = Domain()


class InventoryManager(Entity, part_of="Warehouse"):
    name: str | None = field(max_length=100, default=None)


class Warehouse(Aggregate):
    name: str = field(max_length=100)
    capacity: int | None = field(min_value=0, default=None)
    manager: "InventoryManager | None" = field(via="warehouse_ref", default=None)


# --8<-- [end:full]

domain.init()
