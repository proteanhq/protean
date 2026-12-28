from addresses import Address

from protean import Aggregate, Domain
from protean.fields import ValueObject

d = Domain()


class Customer(Aggregate):
    home = ValueObject(Address)
