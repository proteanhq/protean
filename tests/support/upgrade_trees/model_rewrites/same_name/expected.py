from protean import Aggregate, Domain, ValueObject

d = Domain()


class Address(ValueObject):
    city: str | None = None


class Customer(Aggregate):
    name: str | None = None
    home: Address | None = None
