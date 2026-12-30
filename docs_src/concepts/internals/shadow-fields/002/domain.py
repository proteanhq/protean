from protean import Aggregate, DatabaseModel, Domain, Entity, ValueObject
from protean.fields import field

domain = Domain(name="ShadowFieldsRenamed")


class Order(Aggregate):
    placed_by: str | None = field(max_length=100, default=None)
    items: list["LineItem"] = field(default_factory=list)


class LineItem(Entity, part_of="Order"):
    description: str | None = field(max_length=200, default=None)


# --8<-- [start:reference_referenced_as]
class LineItemMemoryModel(DatabaseModel, part_of=LineItem, database_type="memory"):
    order_id = "order_number"


# --8<-- [end:reference_referenced_as]


# --8<-- [start:value_object_referenced_as]
class SupplierAddress(ValueObject):
    street: str | None = field(max_length=200, default=None)
    city: str | None = field(max_length=100, default=None)


class Supplier(Aggregate):
    name: str = field(max_length=100)
    billing_address: SupplierAddress | None = None


class SupplierMemoryModel(DatabaseModel, part_of=Supplier, database_type="memory"):
    billing_address_street = "addr_street"
    billing_address_city = "addr_city"


# --8<-- [end:value_object_referenced_as]

domain.init()
