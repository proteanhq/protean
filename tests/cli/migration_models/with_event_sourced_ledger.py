from protean import Aggregate, Domain
from protean.fields import String

domain = Domain(name="Shop")


class Product(Aggregate):
    name = String(max_length=50)


class Ledger(Aggregate, event_sourced=True):
    title = String(max_length=50)
