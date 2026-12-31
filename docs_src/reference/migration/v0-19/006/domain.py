from protean import Aggregate, Domain, ValueObject

domain = Domain(name="Shop")


class Address(ValueObject):
    city: str | None = None


# --8<-- [start:nullable]
class Shop(Aggregate, fact_events=True):
    name: str
    address: Address | None


# --8<-- [end:nullable]

domain.init()
