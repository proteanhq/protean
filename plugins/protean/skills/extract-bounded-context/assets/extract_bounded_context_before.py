"""Hold sales and fulfilment in one Domain whose clusters reference each other.

`check` also warns that neither aggregate has a command handler or invariants.
Those warnings are outside this example.
"""

from protean import Domain
from protean.fields import Reference, String

domain = Domain(__name__)


@domain.aggregate
class Order:
    customer_id = String(required=True, max_length=50)
    status = String(default="placed", max_length=20)
    shipment = Reference("Shipment")


@domain.aggregate
class Shipment:
    address = String(required=True, max_length=200)
    status = String(default="pending", max_length=20)
    order = Reference("Order")


if __name__ == "__main__":
    domain.init(traverse=False)
    # `protean check` on this module reports CIRCULAR_CLUSTER_DEPENDENCY.
