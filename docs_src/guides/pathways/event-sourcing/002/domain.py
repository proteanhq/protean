# --8<-- [start:mixing]
from protean import Aggregate, Domain

domain = Domain(name="Shop")


class Product(Aggregate): ...


class Order(Aggregate, event_sourced=True): ...


# --8<-- [end:mixing]

domain.init()
