from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="Shop")


class Product(Aggregate):
    name: str | None = field(max_length=50, default=None)


class Ledger(Aggregate, event_sourced=True):
    title: str | None = field(max_length=50, default=None)
