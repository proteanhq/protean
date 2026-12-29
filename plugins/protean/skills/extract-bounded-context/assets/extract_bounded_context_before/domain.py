"""Hold sales and fulfilment in one Domain whose clusters reference each other.

`check` also warns that neither aggregate has a command handler or invariants.
Those warnings are outside this example.
"""

from protean import Aggregate, Domain
from protean.fields import auto, field

domain = Domain()

type OrderId = str
type ShipmentId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    customer_id: str = field(max_length=50)
    status: str = field(max_length=20, default="placed")
    shipment_id: ShipmentId | None = None


class Shipment(Aggregate):
    shipment_id: ShipmentId = auto(identifier=True)
    order_id: OrderId
    address: str = field(max_length=200)
    status: str = field(max_length=20, default="pending")


# `protean check` on this module reports CIRCULAR_CLUSTER_DEPENDENCY.
domain.init()
