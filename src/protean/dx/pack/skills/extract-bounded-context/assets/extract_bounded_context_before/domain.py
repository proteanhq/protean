"""Hold sales and fulfilment in one Domain whose clusters reference each other.

`check` also warns that neither aggregate has a command handler or invariants.
Those warnings are outside this example.
"""

from protean import Aggregate, Domain
from protean.fields import Reference, String

domain = Domain()


class Order(Aggregate):
    customer_id = String(required=True, max_length=50)
    status = String(default="placed", max_length=20)
    shipment = Reference("Shipment")


class Shipment(Aggregate):
    address = String(required=True, max_length=200)
    status = String(default="pending", max_length=20)
    order = Reference("Order")


# `protean check` on this module reports CIRCULAR_CLUSTER_DEPENDENCY.
domain.init()
