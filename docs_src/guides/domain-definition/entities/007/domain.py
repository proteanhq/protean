from protean import Aggregate, Command, CommandHandler, Domain, Entity, ValueObject
from protean.fields import field

domain = Domain()


# --8<-- [start:order]
class Order(Aggregate):
    number: str | None = field(max_length=20, default=None)
    items: list["OrderItem"] = field(default_factory=list)


class OrderItem(Entity, part_of=Order):
    product_name: str | None = field(max_length=100, default=None)
    quantity: int | None = None


# --8<-- [end:order]


# --8<-- [start:place_order]
from protean import current_domain, handle


class OrderItemValueObject(ValueObject):
    id: str | None = None
    product_name: str | None = field(max_length=100, default=None)
    quantity: int | None = None


class PlaceOrder(Command, part_of=Order):
    number: str | None = field(max_length=20, default=None)
    items: list[OrderItemValueObject] = field(default_factory=list)


class PlaceOrderHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def handle_place_order(self, command: PlaceOrder):
        items = [OrderItem.from_value_object(item) for item in command.items]
        order = Order(number=command.number, items=items)
        current_domain.repository_for(Order).add(order)


# --8<-- [end:place_order]


# --8<-- [start:conversion]
class OrderItemData(ValueObject):
    id: str | None = None
    product_name: str | None = field(max_length=100, default=None)
    quantity: int | None = None


domain.init()

with domain.domain_context():
    data = OrderItemData(product_name="Widget", quantity=2)
    item = OrderItem.from_value_object(data)
    print(item.product_name, item.quantity)  # Widget 2
# --8<-- [end:conversion]
