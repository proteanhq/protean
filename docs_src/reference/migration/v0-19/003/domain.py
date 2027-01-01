# --8<-- [start:after]
from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Entity,
    ValueObject,
    atomic_change,
    handle,
)
from protean.fields import auto, field

domain = Domain(name="Shop")


class Order(Aggregate):
    id: str = auto(identifier=True)
    items: list["OrderItem"] = field(default_factory=list)

    def replace(self, sku: str, quantity: int) -> None:
        found = next(item for item in self.items if item.sku == sku)
        with atomic_change(self):
            self.items.remove(found)
            self.items.append(OrderItem(sku=sku, quantity=quantity))

    def large_items(self) -> list["OrderItem"]:
        return [item for item in self.items if item.quantity >= 10]


class OrderItem(Entity, part_of=Order):
    sku: str = field(max_length=20)
    quantity: int = 1


class OrderItemData(ValueObject):
    sku: str = field(max_length=20)
    quantity: int = 1


class PlaceOrder(Command, part_of=Order):
    items: list[OrderItemData]


class OrderHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder) -> str:
        items = [OrderItem.from_value_object(item) for item in command.items]
        order = Order(items=items)
        domain.repository_for(Order).add(order)
        return order.id


# --8<-- [end:after]

domain.init()
