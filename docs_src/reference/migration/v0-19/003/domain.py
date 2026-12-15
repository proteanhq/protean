from protean import Aggregate, Domain
from protean.fields import Identifier, String

domain = Domain(name="Ordering")


class Order(Aggregate):
    customer_id: Identifier(required=True)
    status: String(max_length=20, default="DRAFT")


# --8<-- [start:merge]
def placed_order():
    template = {"customer_id": "c-1", "status": "DRAFT"}
    order = Order(**(template | {"status": "PLACED"}))
    return order


# --8<-- [end:merge]

domain.init()
