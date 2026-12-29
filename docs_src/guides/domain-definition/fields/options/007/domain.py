# --8<-- [start:full]
from enum import Enum

from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()


class BuildingStatus(Enum):
    WIP = "WIP"
    DONE = "DONE"


class Building(Aggregate):
    name: str | None = field(max_length=50, default=None)
    floors: int | None = None
    status: BuildingStatus | None = None


# --8<-- [end:full]

domain.init()
