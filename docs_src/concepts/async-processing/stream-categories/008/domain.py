from protean import Aggregate, Domain

domain = Domain(name="ecommerce")


# --8<-- [start:consistent]
# Consistent: all use snake_case
stream_category = "customer_order"
stream_category = "order_item"
stream_category = "order_shipment"

# Inconsistent: mixed styles
stream_category = "customerOrder"
stream_category = "order-item"
stream_category = "OrderShipment"
# --8<-- [end:consistent]


# --8<-- [start:grouping]
class Order(Aggregate, stream_category="order"): ...


class OrderItem(Aggregate, stream_category="order_item"): ...


class Shipment(Aggregate, stream_category="order_shipment"): ...


# --8<-- [end:grouping]


# --8<-- [start:override]
# Default would be "purchase_order"
class PurchaseOrder(Aggregate, stream_category="order"): ...


# --8<-- [end:override]

domain.init()
