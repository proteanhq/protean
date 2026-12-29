from protean import Aggregate, Command, CommandHandler, Domain, Entity
from protean.fields import HasMany, field

domain = Domain()


class Order(Aggregate):
    number: str | None = field(max_length=20, default=None)
    items = HasMany("OrderItem")


class OrderItem(Entity, part_of=Order):
    product_name: str | None = field(max_length=100, default=None)
    quantity: int | None = None


# --8<-- [start:place_order]
from protean import handle
from protean.fields import List, ValueObjectFromEntity


class PlaceOrder(Command, part_of=Order):
    number: str | None = field(max_length=20, default=None)
    items: List(content_type=ValueObjectFromEntity(OrderItem))


class PlaceOrderHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def handle_place_order(self, command: PlaceOrder):
        items = [OrderItem.from_value_object(item) for item in command.items]
        order = Order(number=command.number, items=items)
        domain.repository_for(Order).add(order)


# --8<-- [end:place_order]

domain.init()

# --8<-- [start:conversion]
from protean import value_object_from_entity

OrderItemData = value_object_from_entity(OrderItem)

with domain.domain_context():
    data = OrderItemData(product_name="Widget", quantity=2)
    item = OrderItem.from_value_object(data)
    print(item.product_name, item.quantity)  # Widget 2
# --8<-- [end:conversion]
