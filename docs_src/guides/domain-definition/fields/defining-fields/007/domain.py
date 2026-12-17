# --8<-- [start:full]
import uuid
from enum import Enum

from protean import Aggregate, Domain

domain = Domain()


class ShipmentStatus(Enum):
    PACKED = "packed"
    SHIPPED = "shipped"


class Priority(Enum):
    LOW = 1
    HIGH = 2


class Shipment(Aggregate):
    status: ShipmentStatus | None = None
    priority: Priority | None = None
    tracking_ref: uuid.UUID | None = None


# --8<-- [end:full]

domain.init()
