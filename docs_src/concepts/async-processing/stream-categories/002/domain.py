from protean import Aggregate, Domain

domain = Domain(name="ecommerce")


# --8<-- [start:explicit]
class Order(Aggregate, stream_category="customer_orders"): ...


# Stream category: "ecommerce::customer_orders"
# --8<-- [end:explicit]

domain.init()
