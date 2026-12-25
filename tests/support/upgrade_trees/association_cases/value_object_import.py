from protean import Domain

slot = "imported"
d = Domain()


@d.value_object
class Address:
    street: str


@d.aggregate
class Order:
    slot = "home"
