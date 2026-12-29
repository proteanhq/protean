from protean import Domain
from protean.fields import String

d = Domain()


class Order:
    name = String(max_length=10, referenced_as="nm")
