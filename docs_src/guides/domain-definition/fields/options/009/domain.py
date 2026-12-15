# --8<-- [start:full]
from protean import Aggregate, Domain
from protean.fields import List, String

domain = Domain()


class Building(Aggregate):
    permit: List(
        content_type=String, description="Licences and Approvals", required=True
    )


# --8<-- [end:full]

domain.init()
