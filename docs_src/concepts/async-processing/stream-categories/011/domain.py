from protean import Aggregate, CommandHandler, Domain, EventHandler

domain = Domain(name="ecommerce")


# --8<-- [start:cross_aggregate]
class Order(Aggregate): ...


class Inventory(Aggregate): ...


class OrderEventHandler(EventHandler, part_of=Order):
    """Issues ReduceStock to Inventory when an order ships."""


class InventoryCommandHandler(CommandHandler, part_of=Inventory):
    """Applies ReduceStock to Inventory and skips an order already applied."""


# --8<-- [end:cross_aggregate]

domain.init()
