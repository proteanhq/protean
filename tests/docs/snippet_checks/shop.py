from protean import Domain
from protean.fields import String

domain: Domain = globals()["domain"]


# --8<-- [start:model]
@domain.aggregate
class Order:
    name = String()
    # --8<-- [end:model]


# --8<-- [start:other]
VALUE = 2
# --8<-- [end:other]
