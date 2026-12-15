# --8<-- [start:full]
from protean import Aggregate, Domain
from protean.fields import Integer

domain = Domain()


class Building(Aggregate):
    doors: Integer(
        required=True, error_messages={"required": "Every building needs some!"}
    )


# --8<-- [end:full]

domain.init()
