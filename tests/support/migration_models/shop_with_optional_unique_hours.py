from protean import Aggregate, Domain, ValueObject
from protean.fields import field

domain = Domain(name="Shop")


class Hours(ValueObject):
    mon: int
    tue: int


class Shop(Aggregate):
    opens: Hours | None = field(default=None, unique=True)
