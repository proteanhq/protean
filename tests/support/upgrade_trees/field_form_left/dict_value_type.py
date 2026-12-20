from protean.fields import Dict, ValueObject


class Address:
    pass


class Order:
    address = Dict(value_type=ValueObject(Address))
