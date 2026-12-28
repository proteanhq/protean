# isort: skip_file
from protean import Domain
from protean.fields import Dict, List, String, ValueObject

d = Domain()


@d.value_object
class Address:
    city = String()
    lines = List(String, referenced_as="street_lines")


@d.aggregate
class Customer:
    tags = List(String, referenced_as="labels")
    meta = Dict(referenced_as="extra")
    offices = List(ValueObject(Address), referenced_as="branches")
    home = ValueObject(Address)
