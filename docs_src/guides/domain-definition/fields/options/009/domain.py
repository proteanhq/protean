# --8<-- [start:full]
from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()


class Building(Aggregate):
    permit: list[str] = field(description="Licences and Approvals")


# --8<-- [end:full]

domain.init()
