from protean import Aggregate, Domain, ValueObject

domain = Domain(name="Customers")


# --8<-- [start:dict_of_value_objects]
from protean.fields import Dict, String
from protean.fields import ValueObject as ValueObjectField


class Address(ValueObject):
    street: String(max_length=100)
    city: String(max_length=25)


class Customer(Aggregate):
    name: String(max_length=50)
    addresses: Dict(value_type=ValueObjectField(Address))  # {"home": Address(...), ...}


# --8<-- [end:dict_of_value_objects]

domain.init()
