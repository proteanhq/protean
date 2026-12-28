from protean import Aggregate
from protean.fields import Auto as A


class Order(Aggregate):
    number = A(increment=True)  # INCREMENT_REMOVED
    count: int = 0
    position = A(True)  # INCREMENT_REMOVED


class Invoice(Aggregate):
    key = A(identifier=True, increment=True)  # INCREMENT_REMOVED
