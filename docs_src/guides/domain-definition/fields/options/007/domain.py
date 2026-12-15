# --8<-- [start:full]
from enum import Enum

from protean import Aggregate, Domain
from protean.fields import Integer, String

domain = Domain()


class BuildingStatus(Enum):
    WIP = "WIP"
    DONE = "DONE"


class Building(Aggregate):
    name: String(max_length=50)
    floors: Integer()
    status: String(choices=BuildingStatus)


# --8<-- [end:full]

domain.init()
