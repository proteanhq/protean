# --8<-- [start:full]
from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()


class Building(Aggregate):
    name: str = field(max_length=50, error_messages={"required": "Name the building"})
    floors: int = field(
        min_value=1,
        error_messages={"min_value": "A building has at least {min_value} floor"},
    )


# --8<-- [end:full]

domain.init()
