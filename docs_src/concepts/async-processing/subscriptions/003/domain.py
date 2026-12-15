from protean import Aggregate, Domain, EventHandler

domain = Domain(name="ecommerce")


# --8<-- [start:default_category]
class Order(Aggregate): ...  # Stream category: "ecommerce::order"


class OrderEventHandler(EventHandler, part_of=Order):
    # Automatically subscribes to the "ecommerce::order" stream category
    ...


# --8<-- [end:default_category]

domain.init()
