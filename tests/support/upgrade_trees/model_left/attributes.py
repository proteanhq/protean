# isort: skip_file
from protean import Aggregate, Domain, ValueObject
from protean.fields import String
from protean.fields import ValueObject as Embedded

d = Domain()


class Part(Aggregate):
    element_type = String(referenced_as="part_type")
    stored_names = String(referenced_as="part_names")
    metadata = String(referenced_as="part_metadata")


class Address(ValueObject):
    city = String(referenced_as="town")


class Customer(Aggregate):
    home = Embedded(Address)
    home_city = String()


class Branch(ValueObject):
    b_name = String(referenced_as="branch_name")


class Office(ValueObject):
    name = String(referenced_as="office_name")


class Supplier(Aggregate):
    a = Embedded(Branch)
    a_b = Embedded(Office)
