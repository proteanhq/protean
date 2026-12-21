from protean.fields import List, ValueObject


class Address:
    pass


class Order:
    addresses = List(content_type=ValueObject(Address))
