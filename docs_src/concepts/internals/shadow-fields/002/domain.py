from protean import Aggregate, Domain, Entity, ValueObject
from protean.fields import String, field

domain = Domain(name="ShadowFieldsRenamed")


class Order(Aggregate):
    placed_by: str | None = field(max_length=100, default=None)


# isort: split

# --8<-- [start:reference_referenced_as]
from protean.fields import Reference, String


class LineItem(Entity, part_of="Order"):
    description: str | None = field(max_length=200, default=None)
    order = Reference("Order", referenced_as="order_number")


# --8<-- [end:reference_referenced_as]

# --8<-- [start:value_object_referenced_as]
from protean.fields import String


class SupplierAddress(ValueObject):
    street: String(max_length=200, referenced_as="addr_street")
    city: String(max_length=100, referenced_as="addr_city")


class Supplier(Aggregate):
    name: str = field(max_length=100)
    billing_address: SupplierAddress | None = None


# --8<-- [end:value_object_referenced_as]

domain.init()
