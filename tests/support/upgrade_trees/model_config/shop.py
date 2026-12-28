from protean import Aggregate, Domain
from protean.fields import String

d = Domain()


class Customer(Aggregate):
    name = String(referenced_as="full_name")
