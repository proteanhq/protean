# --8<-- [start:aggregate]
from protean import Aggregate, Domain

domain = Domain(name="Ordering")


class Order(Aggregate, stream_category="customer_orders"): ...


# Internally becomes: "ordering::customer_orders"
# --8<-- [end:aggregate]

domain.init()
