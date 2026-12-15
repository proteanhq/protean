from protean import Aggregate, Domain, Entity, ValueObject
from protean.fields import String

domain = Domain(name="ShadowFieldsRenamed")


class Order(Aggregate):
    placed_by: String(max_length=100)


# isort: split

# --8<-- [start:reference_referenced_as]
from protean.fields import Reference, String


class LineItem(Entity, part_of="Order"):
    description: String(max_length=200)
    order = Reference("Order", referenced_as="order_number")


# --8<-- [end:reference_referenced_as]

# --8<-- [start:value_object_referenced_as]
from protean.fields import String
from protean.fields import ValueObject as ValueObjectField


class SupplierAddress(ValueObject):
    street: String(max_length=200, referenced_as="addr_street")
    city: String(max_length=100, referenced_as="addr_city")


class Supplier(Aggregate):
    name: String(max_length=100, required=True)
    billing_address: ValueObjectField(SupplierAddress)


# --8<-- [end:value_object_referenced_as]

domain.init()
