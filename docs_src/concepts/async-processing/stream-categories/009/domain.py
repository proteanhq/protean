from protean import Aggregate, Domain, EventHandler

domain = Domain(name="ecommerce")


# --8<-- [start:single_handler]
class Order(Aggregate): ...


class OrderEventHandler(EventHandler, part_of=Order):
    # Subscribes to Order's stream category
    ...


# --8<-- [end:single_handler]

domain.init()
