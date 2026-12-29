from protean import Aggregate, Command, Domain

domain = Domain(name="ecommerce")


# --8<-- [start:order]
# Your aggregate definition
class Order(Aggregate): ...


# Internally becomes: "ecommerce::order"
# Where "ecommerce" is your domain name
# --8<-- [end:order]


# --8<-- [start:default_names]
class User(Aggregate): ...


# Stream category: "ecommerce::user"


class OrderItem(Aggregate): ...


# Stream category: "ecommerce::order_item"
# --8<-- [end:default_names]


# --8<-- [start:command]
class PlaceOrder(Command, part_of=Order):
    order_id: str
    # Routes to Order's command stream ("ecommerce::order:command")


# --8<-- [end:command]

domain.init()
