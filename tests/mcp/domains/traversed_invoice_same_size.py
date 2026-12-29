from protean import Aggregate
from protean.fields import field

from .domain import domain


class Invoice(Aggregate):
    name: str | None = field(max_length=50, default=None)


domain.register(Invoice)
