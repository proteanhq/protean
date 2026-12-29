from protean import Domain
from protean.fields import Dict, List, String, ValueObject

d = Domain()


@d.value_object
class Address:
    city = String()


@d.value_object
class Tag:
    label = String(referenced_as="tag_label")


@d.value_object
class Price:
    amount = String(referenced_as="price_amount")


@d.aggregate
class Customer:
    home = ValueObject(Address, referenced_as="home_address")
    names = List(String)
    tags = List(ValueObject(Tag))
    marks = Dict(ValueObject(Tag))


@d.command(part_of=Customer)
class Rename:
    name = String(referenced_as="full_name")
    price = ValueObject(Price)
    aliases = List(String, referenced_as="all_aliases")


@d.event(part_of=Customer)
class Renamed:
    name = String(referenced_as="full_name")
