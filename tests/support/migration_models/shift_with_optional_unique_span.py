from protean import Aggregate, Domain, ValueObject
from protean.fields import field

domain = Domain(name="Rota")


class Span(ValueObject):
    low: int
    high: int


class Shift(Aggregate):
    hours: Span | None = field(default=None, unique=True)
