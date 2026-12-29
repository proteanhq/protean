from protean import Domain
from protean.fields import Identifier, Reference, String

d = Domain()


@d.aggregate
class Customer:
    customer_id = Identifier(identifier=True, referenced_as="customer_key")


@d.aggregate
class Supplier:
    supplier_id = Identifier(identifier=True, referenced_as="supplier_key")


@d.aggregate
class Order:
    supplier = Reference("elsewhere.Supplier")
    buyer = Reference("elsewhere.Buyer")


@d.entity(part_of="Second")
class First:
    label = String(referenced_as="first_label")


@d.entity(part_of="First")
class Second:
    label = String(referenced_as="second_label")
