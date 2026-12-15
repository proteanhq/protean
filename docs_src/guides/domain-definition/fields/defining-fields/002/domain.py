# --8<-- [start:full]
from protean import Aggregate, Domain, Entity
from protean.fields import HasOne, Integer, String

domain = Domain()


class InventoryManager(Entity, part_of="Warehouse"):
    name = String(max_length=100)
    warehouse_ref = String()


class Warehouse(Aggregate):
    name = String(max_length=100, required=True)
    capacity = Integer(min_value=0)
    manager = HasOne("InventoryManager", via="warehouse_ref")


# --8<-- [end:full]

domain.init()
